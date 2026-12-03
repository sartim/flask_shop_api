from flask import Blueprint, jsonify, request
from flask_cors import cross_origin
from sqlalchemy import func

from app.core.app import db
from app.order.models import Order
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


@order_api.route('/api/v1/demo/reset', methods=['GET', 'POST'])
@cross_origin()
def demo_reset():
    """Reset demo orders to a clean 7-day sample dataset (called daily by Vercel Cron)."""
    from datetime import datetime, timedelta
    from app.category.models import Category
    from app.order.models import OrderItem
    from app.product.models import Product
    from app.status.models import Status
    from app.user.models import User

    try:
        demo_user = User.query.filter_by(email='demo@mail.com').first()
        if not demo_user:
            return jsonify({'status': 'skipped', 'reason': 'demo user not found'}), 200

        status = Status.query.first()
        status_id = status.id if status else None

        # Clear existing order items & orders, then re-seed orders across time
        OrderItem.query.delete()
        Order.query.delete()
        db.session.commit()

        now = datetime.utcnow()
        # (days_ago, count) covering today, yesterday, this month, last month, this year, last year
        time_buckets = [
            (0, 8), (1, 6), (2, 4), (3, 7), (4, 2), (5, 5), (6, 3),
            (32, 4), (35, 3),   # last month
            (90, 5), (180, 4),  # earlier this year
            (370, 6), (400, 4), # last year
        ]
        seeded_orders = 0
        for days_ago, count in time_buckets:
            order_time = now - timedelta(days=days_ago)
            for _ in range(count):
                order = Order(user_id=demo_user.id, status_id=status_id, deleted=False)
                order.created_at = order_time
                db.session.add(order)
                seeded_orders += 1

        # Ensure sample demo users exist
        sample_users = [
            ('Alice', 'Demo', 'alice@demo.com'),
            ('Bob', 'Demo', 'bob@demo.com'),
            ('Carol', 'Demo', 'carol@demo.com'),
        ]
        seeded_users = 0
        for fname, lname, uemail in sample_users:
            if not User.query.filter_by(email=uemail).first():
                u = User(first_name=fname, last_name=lname, email=uemail, password='demo_pass', is_active=True, deleted=False)
                db.session.add(u)
                seeded_users += 1

        # Ensure sample demo products exist
        category = Category.query.first()
        category_id = category.id if category else None
        sample_products = [
            ('MacBook Pro 16"', 'Apple', 2499.0, 15),
            ('iPhone 15 Pro', 'Apple', 1199.0, 30),
            ('Apple Watch Ultra', 'Apple', 799.0, 20),
            ('Sony WH-1000XM5', 'Sony', 399.0, 25),
            ('Dell XPS 15', 'Dell', 1899.0, 10),
        ]
        seeded_products = 0
        products = []
        for pname, pbrand, pprice, pitems in sample_products:
            prod = Product.query.filter_by(name=pname).first()
            if not prod:
                prod = Product(name=pname, brand=pbrand, items=pitems, price=pprice, category_id=category_id, deleted=False)
                db.session.add(prod)
                seeded_products += 1
            products.append(prod)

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


@order_api.route('/api/v1/payments/mpesa/stk-push', methods=['POST'])
@cross_origin()
def mpesa_stk_push():
    """Initiate an M-Pesa STK Push payment prompt using mpesa-sdk."""
    import os
    try:
        from mpesa_sdk import MpesaClient
    except ImportError as exc:
        return jsonify({'status': 'error', 'error': f'mpesa-sdk not installed: {exc}'}), 500

    data = request.get_json(silent=True) or {}
    phone = str(data.get('phone', '')).strip()
    amount = data.get('amount', 1)
    order_id = data.get('order_id', 'ORDER')

    if not phone:
        return jsonify({'status': 'error', 'error': 'phone is required (e.g. 2547XXXXXXXX)'}), 400

    consumer_key = os.environ.get('MPESA_CONSUMER_KEY', '')
    consumer_secret = os.environ.get('MPESA_CONSUMER_SECRET', '')
    shortcode = os.environ.get('MPESA_SHORTCODE', '174379')
    passkey = os.environ.get('MPESA_PASSKEY', '')
    callback_url = os.environ.get(
        'MPESA_CALLBACK_URL',
        'https://flask-shop-api.vercel.app/api/v1/payments/mpesa/callback',
    )

    if not consumer_key or not consumer_secret or not passkey:
        return jsonify({
            'status': 'error',
            'error': 'M-Pesa credentials (MPESA_CONSUMER_KEY, MPESA_CONSUMER_SECRET, MPESA_PASSKEY) are not configured on the server.',
        }), 503

    try:
        client = MpesaClient(
            consumer_key=consumer_key,
            consumer_secret=consumer_secret,
            environment=os.environ.get('MPESA_ENV', 'sandbox'),
        )
        res = client.stk_push(
            business_short_code=shortcode,
            passkey=passkey,
            amount=int(amount),
            phone_number=phone,
            callback_url=callback_url,
            account_reference=f'Order-{order_id}',
            transaction_desc=f'Payment for Order #{order_id}',
        )
        return jsonify({'status': 'ok', 'data': res})
    except Exception as e:
        return jsonify({'status': 'error', 'error': str(e)}), 500


@order_api.route('/api/v1/payments/mpesa/callback', methods=['POST'])
@cross_origin()
def mpesa_callback():
    """Receive M-Pesa STK Push callback."""
    payload = request.get_json(silent=True) or {}
    return jsonify({'ResultCode': 0, 'ResultDesc': 'Accepted', 'received': bool(payload)})
