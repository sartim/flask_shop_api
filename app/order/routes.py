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
