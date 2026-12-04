import json
import os
import re
from datetime import datetime
from decimal import Decimal

from app.core.app import db
from app.order.models import Order, PaymentTransaction

KENYAN_PHONE_RE = re.compile(r'^(?:\+?254|0)(7\d{8}|1\d{8})$')
TERMINAL_STATUSES = {'SUCCESSFUL', 'FAILED', 'CANCELLED', 'TIMED_OUT'}
DARAJA_FAILURE_MAP = {
    1032: 'CANCELLED',
    1037: 'TIMED_OUT',
}


def normalize_kenyan_phone(raw_phone: str) -> str:
    """Validate and normalize a Kenyan phone number to 254XXXXXXXXX format."""
    cleaned = re.sub(r'[\s\-()]', '', str(raw_phone or '').strip())
    match = KENYAN_PHONE_RE.match(cleaned)
    if not match:
        raise ValueError('Invalid Kenyan phone number. Expected 2547XXXXXXXX, 07XXXXXXXX, or 01XXXXXXXX.')
    return f'254{match.group(1)}'


def mask_phone(phone: str) -> str:
    """Mask middle digits of a phone number for safe display and logging."""
    s = str(phone or '')
    if len(s) <= 6:
        return '***'
    return f'{s[:4]}****{s[-4:]}'


def compute_order_amount(order: Order) -> Decimal:
    """Compute authoritative payable amount (KES) from server-side order data."""
    if order.items:
        total = sum(
            (Decimal(str(item.price or 0)) * int(item.quantity or 0))
            for item in order.items
        )
        if total > 0:
            return total.quantize(Decimal('0.01'))
    if order.order_total is not None and Decimal(str(order.order_total)) > 0:
        return Decimal(str(order.order_total)).quantize(Decimal('0.01'))
    raise ValueError('Order has no payable items or total amount.')


def serialize_transaction(tx: PaymentTransaction) -> dict:
    """Serialize PaymentTransaction with masked phone number."""
    return {
        'id': str(tx.id),
        'order_id': tx.order_id,
        'provider': tx.provider,
        'amount': float(tx.amount),
        'currency': tx.currency,
        'phone_number': mask_phone(tx.phone_number),
        'merchant_request_id': tx.merchant_request_id,
        'checkout_request_id': tx.checkout_request_id,
        'mpesa_receipt_number': tx.mpesa_receipt_number,
        'status': tx.status,
        'result_code': tx.result_code,
        'result_desc': tx.result_desc,
        'completed_at': tx.completed_at.isoformat() if tx.completed_at else None,
        'created_at': tx.created_at.isoformat() if tx.created_at else None,
    }


def _sanitize_callback(stk_callback: dict) -> str:
    """Strip sensitive/excessive fields before storing callback JSON for audit."""
    sanitized = {
        'MerchantRequestID': stk_callback.get('MerchantRequestID'),
        'CheckoutRequestID': stk_callback.get('CheckoutRequestID'),
        'ResultCode': stk_callback.get('ResultCode'),
        'ResultDesc': stk_callback.get('ResultDesc'),
    }
    items = (stk_callback.get('CallbackMetadata') or {}).get('Item') or []
    safe_items = []
    for item in items:
        name = item.get('Name')
        val = item.get('Value')
        if name == 'PhoneNumber' and val is not None:
            val = mask_phone(str(val))
        safe_items.append({'Name': name, 'Value': val})
    if safe_items:
        sanitized['CallbackMetadata'] = {'Item': safe_items}
    return json.dumps(sanitized)


def initiate_stk_push(order_id: int, raw_phone: str, client_amount=None):
    """Validate order, enforce idempotency, persist PENDING tx, and call mpesa-sdk."""
    from mpesa_sdk import MpesaClient

    order = Order.query.filter_by(id=order_id).first()
    if not order or order.deleted:
        return {'status': 'error', 'error': 'Order not found'}, 404

    if order.payment_status == 'PAID':
        return {'status': 'error', 'error': 'Order is already paid'}, 409

    if order.status and str(order.status.name).upper() == 'CANCELLED':
        return {'status': 'error', 'error': 'Cancelled orders cannot be paid'}, 400

    try:
        phone = normalize_kenyan_phone(raw_phone)
        expected_amount = compute_order_amount(order)
    except ValueError as exc:
        return {'status': 'error', 'error': str(exc)}, 400

    if client_amount is not None:
        try:
            if Decimal(str(client_amount)).quantize(Decimal('0.01')) != expected_amount:
                return {'status': 'error', 'error': 'Submitted amount does not match server order total'}, 400
        except Exception:
            return {'status': 'error', 'error': 'Invalid amount format'}, 400

    existing_pending = (
        PaymentTransaction.query
        .filter_by(order_id=order.id, status='PENDING')
        .order_by(PaymentTransaction.created_at.desc())
        .first()
    )
    if existing_pending:
        return {
            'status': 'ok',
            'duplicate': True,
            'transaction': serialize_transaction(existing_pending),
        }, 200

    consumer_key = os.environ.get('MPESA_CONSUMER_KEY', '')
    consumer_secret = os.environ.get('MPESA_CONSUMER_SECRET', '')
    shortcode = os.environ.get('MPESA_SHORTCODE', '174379')
    passkey = os.environ.get('MPESA_PASSKEY', '')
    callback_url = os.environ.get(
        'MPESA_CALLBACK_URL',
        'https://flask-shop-api.vercel.app/api/v1/payments/mpesa/callback',
    )

    if not consumer_key or not consumer_secret or not passkey:
        return {
            'status': 'error',
            'error': 'M-Pesa credentials are not configured on the server.',
        }, 503

    tx = PaymentTransaction(
        order_id=order.id,
        provider='MPESA',
        amount=expected_amount,
        currency='KES',
        phone_number=phone,
        status='PENDING',
    )
    db.session.add(tx)
    db.session.flush()

    try:
        client = MpesaClient(
            consumer_key=consumer_key,
            consumer_secret=consumer_secret,
            environment=os.environ.get('MPESA_ENV', 'sandbox'),
        )
        res = client.stk_push(
            business_short_code=shortcode,
            passkey=passkey,
            amount=int(expected_amount),
            phone_number=phone,
            callback_url=callback_url,
            account_reference=f'Order-{order.id}',
            transaction_desc=f'Payment for Order #{order.id}',
        )
        tx.merchant_request_id = res.get('MerchantRequestID')
        tx.checkout_request_id = res.get('CheckoutRequestID')
        tx.result_desc = res.get('ResponseDescription') or res.get('CustomerMessage')
        db.session.commit()
        return {'status': 'ok', 'transaction': serialize_transaction(tx), 'data': res}, 200
    except Exception as exc:
        tx.status = 'FAILED'
        tx.result_desc = str(exc)[:255]
        db.session.commit()
        return {'status': 'error', 'error': str(exc), 'transaction': serialize_transaction(tx)}, 502


def process_stk_callback(payload: dict):
    """Reconcile Daraja STK Push callback atomically and idempotently."""
    stk_callback = (payload or {}).get('Body', {}).get('stkCallback')
    if not isinstance(stk_callback, dict):
        return {'status': 'error', 'error': 'Malformed Daraja callback payload'}, 400

    checkout_id = stk_callback.get('CheckoutRequestID')
    merchant_id = stk_callback.get('MerchantRequestID')
    result_code = stk_callback.get('ResultCode')
    result_desc = stk_callback.get('ResultDesc')

    if not checkout_id and not merchant_id:
        return {'status': 'error', 'error': 'Missing CheckoutRequestID and MerchantRequestID'}, 400

    tx = None
    if checkout_id:
        tx = PaymentTransaction.query.filter_by(checkout_request_id=checkout_id).first()
    if not tx and merchant_id:
        tx = PaymentTransaction.query.filter_by(merchant_request_id=merchant_id).first()
    if not tx:
        return {'status': 'error', 'error': 'Transaction not found'}, 404

    if tx.status in TERMINAL_STATUSES:
        return {'ResultCode': 0, 'ResultDesc': 'Already processed', 'status': tx.status}, 200

    tx.result_code = result_code
    tx.result_desc = str(result_desc or '')[:255]
    tx.callback_payload = _sanitize_callback(stk_callback)
    tx.completed_at = datetime.utcnow()

    if result_code == 0:
        items = (stk_callback.get('CallbackMetadata') or {}).get('Item') or []
        meta = {item.get('Name'): item.get('Value') for item in items if item.get('Name')}
        cb_amount = meta.get('Amount')
        if cb_amount is not None:
            if abs(Decimal(str(cb_amount)) - Decimal(str(tx.amount))) > Decimal('0.01'):
                tx.status = 'FAILED'
                tx.result_desc = f'Amount mismatch: expected {tx.amount}, got {cb_amount}'
                db.session.commit()
                return {'status': 'error', 'error': tx.result_desc}, 400

        tx.mpesa_receipt_number = meta.get('MpesaReceiptNumber')
        tx.status = 'SUCCESSFUL'
        order = Order.query.filter_by(id=tx.order_id).first()
        if order:
            order.payment_status = 'PAID'
    else:
        tx.status = DARAJA_FAILURE_MAP.get(result_code, 'FAILED')

    db.session.commit()
    return {'ResultCode': 0, 'ResultDesc': 'Accepted', 'transaction': serialize_transaction(tx)}, 200
