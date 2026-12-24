from flask import Blueprint, jsonify, request
from flask_cors import cross_origin
from flask_jwt_extended import jwt_required
from sqlalchemy import func

from app.core.app import db
from app.order.models import Order, PaymentTransaction
from app.order.mpesa_service import (
    initiate_stk_push,
    process_stk_callback,
    serialize_transaction,
)
from app.order.api import (
    OrderApi, OrderTotalSumTodayApi, OrderCountApi, OrderItemApi
)
from app.core.helpers.register_helper import (
    register_api, register_basic_api, register_complex_api)

order_api = Blueprint('order_api', __name__)

register_api(
    order_api, OrderApi,
    'order_api',
    '/orders',
    pk='_id'
)
register_basic_api(
    order_api, OrderTotalSumTodayApi,
    'order_total_sum_today_api',
    '/orders/total-sum'
)
register_complex_api(
    order_api, OrderCountApi,
    'order_count_api',
    '/orders',
    '/count'
)
register_complex_api(
    order_api, OrderItemApi,
    'order_item_api',
    '/orders',
    '/items'
)


@order_api.route('/order/daily/count/', methods=['GET'])
@cross_origin()
def order_daily_count():
    """Return daily order counts for the dashboard chart."""
    rows = (
        db.session.query(
            func.date(Order.created_at).label('date'),
            func.count(Order.id).label('value'),
        )
        .group_by(func.date(Order.created_at))
        .order_by(func.date(Order.created_at))
        .all()
    )
    return jsonify([
        {'date': str(row.date), 'value': int(row.value)}
        for row in rows
        if row.date is not None
    ])


@order_api.route('/api/v1/demo/seed', methods=['POST'])
@cross_origin()
@jwt_required()
def demo_seed():
    """Idempotently seed demo users, products, and orders without deleting existing data."""
    from datetime import datetime, timedelta
    from app.category.models import Category
    from app.product.models import Product
    from app.status.models import Status
    from app.user.models import User

    try:
        demo_user = User.query.filter_by(email='demo@mail.com').first()
        if not demo_user:
            return jsonify({'status': 'skipped', 'reason': 'demo user not found'}), 200

        status = Status.query.first()
        status_id = status.id if status else None

        seeded_users = 0
        for fname, lname, uemail in [
            ('Alice', 'Demo', 'alice@demo.com'),
            ('Bob', 'Demo', 'bob@demo.com'),
            ('Carol', 'Demo', 'carol@demo.com'),
        ]:
            if not User.query.filter_by(email=uemail).first():
                db.session.add(User(first_name=fname, last_name=lname, email=uemail, password='demo_pass', is_active=True, deleted=False))
                seeded_users += 1

        category = Category.query.first()
        category_id = category.id if category else None
        seeded_products = 0
        for pname, pbrand, pprice, pitems in [
            ('MacBook Pro 16"', 'Apple', 2499.0, 15),
            ('iPhone 15 Pro', 'Apple', 1199.0, 30),
            ('Apple Watch Ultra', 'Apple', 799.0, 20),
            ('Sony WH-1000XM5', 'Sony', 399.0, 25),
            ('Dell XPS 15', 'Dell', 1899.0, 10),
        ]:
            if not Product.query.filter_by(name=pname).first():
                db.session.add(Product(name=pname, brand=pbrand, items=pitems, price=pprice, category_id=category_id, deleted=False))
                seeded_products += 1

        seeded_orders = 0
        if Order.query.count() == 0:
            now = datetime.utcnow()
            for days_ago, count in [(0, 4), (1, 3), (3, 5)]:
                order_time = now - timedelta(days=days_ago)
                for _ in range(count):
                    order = Order(user_id=demo_user.id, status_id=status_id, deleted=False)
                    order.created_at = order_time
                    order.order_total = 1500.00
                    db.session.add(order)
                    seeded_orders += 1

        db.session.commit()
        return jsonify({
            'status': 'ok',
            'seeded_orders': seeded_orders,
            'seeded_users': seeded_users,
            'seeded_products': seeded_products,
        })
    except Exception as e:
        db.session.rollback()
        return jsonify({'status': 'error', 'error': str(e)}), 500


@order_api.route('/api/v1/demo/cleanup', methods=['POST'])
@cross_origin()
def demo_cleanup():
    """Safely clear non-baseline demo records (only allowed when ENV=DEMO with valid secret)."""
    import hmac
    import os
    from datetime import datetime, timedelta
    from app.user.models import User

    if os.environ.get('ENV') != 'DEMO':
        return jsonify({'status': 'error', 'error': 'Demo cleanup is only enabled when ENV=DEMO'}), 403

    expected_secret = os.environ.get('DEMO_CLEANUP_SECRET', '')
    provided_secret = request.headers.get('X-Demo-Cleanup-Secret', '')
    if not expected_secret or not hmac.compare_digest(provided_secret, expected_secret):
        return jsonify({'status': 'error', 'error': 'Unauthorized'}), 403

    keep_emails = {
        'demo@mail.com', 'admin@mail.com',
        'alice@demo.com', 'bob@demo.com', 'carol@demo.com',
        'test1@mail.com', 'test2@mail.com', 'test3@mail.com',
    }
    cutoff_hours = int(os.environ.get('DEMO_CLEANUP_MAX_AGE_HOURS', '24'))
    cutoff = datetime.utcnow() - timedelta(hours=cutoff_hours)

    try:
        removed_users = (
            User.query
            .filter(~User.email.in_(keep_emails), User.created_at < cutoff)
            .delete(synchronize_session=False)
        )
        db.session.commit()
        return jsonify({
            'status': 'ok',
            'removed_users': removed_users,
            'cutoff_utc': cutoff.isoformat(),
        }), 200
    except Exception as exc:
        db.session.rollback()
        return jsonify({'status': 'error', 'error': str(exc)}), 500


@order_api.route('/api/v1/payments/mpesa/stk-push', methods=['POST'])
@cross_origin()
@jwt_required()
def mpesa_stk_push():
    """Initiate an M-Pesa STK Push payment prompt using mpesa-sdk."""
    data = request.get_json(silent=True) or {}
    order_id = data.get('order_id')
    if order_id is None:
        return jsonify({'status': 'error', 'error': 'order_id is required'}), 400
    try:
        order_id = int(order_id)
    except (TypeError, ValueError):
        return jsonify({'status': 'error', 'error': 'order_id must be an integer'}), 400

    body, status_code = initiate_stk_push(
        order_id=order_id,
        raw_phone=data.get('phone', ''),
        client_amount=data.get('amount'),
    )
    return jsonify(body), status_code


@order_api.route('/api/v1/payments/mpesa/callback', methods=['POST'])
@cross_origin()
def mpesa_callback():
    """Receive and reconcile M-Pesa STK Push callback."""
    payload = request.get_json(silent=True) or {}
    body, status_code = process_stk_callback(payload)
    return jsonify(body), status_code


@order_api.route('/api/v1/orders/<int:order_id>/payments', methods=['GET'])
@cross_origin()
@jwt_required()
def order_payments(order_id):
    """Retrieve payment status and transaction history for an order."""
    order = Order.query.filter_by(id=order_id).first()
    if not order or order.deleted:
        return jsonify({'status': 'error', 'error': 'Order not found'}), 404

    txs = (
        PaymentTransaction.query
        .filter_by(order_id=order_id)
        .order_by(PaymentTransaction.created_at.desc())
        .all()
    )
    return jsonify({
        'status': 'ok',
        'order_id': order.id,
        'payment_status': order.payment_status,
        'transactions': [serialize_transaction(tx) for tx in txs],
    }), 200


@order_api.route('/api/v1/payments', methods=['GET'])
@cross_origin()
@jwt_required()
def list_payments():
    """Return global paginated M-PESA payment ledger, optionally filtered by status."""
    status_filter = request.args.get('status', '').strip().upper()
    query = PaymentTransaction.query
    if status_filter:
        query = query.filter_by(status=status_filter)

    txs = query.order_by(PaymentTransaction.created_at.desc()).limit(100).all()
    return jsonify({
        'status': 'ok',
        'count': len(txs),
        'results': [serialize_transaction(tx) for tx in txs],
    }), 200
