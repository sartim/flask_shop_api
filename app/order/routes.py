from flask import Blueprint, jsonify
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
    from app.order.models import OrderItem
    from app.status.models import Status
    from app.user.models import User

    try:
        demo_user = User.query.filter_by(email='demo@mail.com').first()
        if not demo_user:
            return jsonify({'status': 'skipped', 'reason': 'demo user not found'}), 200

        status = Status.query.first()
        status_id = status.id if status else None

        # Clear existing order items & orders, then re-seed 7 days of sample orders
        OrderItem.query.delete()
        Order.query.delete()
        db.session.commit()

        now = datetime.utcnow()
        sample_counts = [3, 5, 2, 7, 4, 6, 8]
        for days_ago, count in enumerate(reversed(sample_counts)):
            order_time = now - timedelta(days=days_ago)
            for _ in range(count):
                order = Order(user_id=demo_user.id, status_id=status_id, deleted=False)
                order.created_at = order_time
                db.session.add(order)

        db.session.commit()
        return jsonify({'status': 'ok', 'seeded_orders': sum(sample_counts)})
    except Exception as e:
        db.session.rollback()
        return jsonify({'status': 'error', 'error': str(e)}), 500
