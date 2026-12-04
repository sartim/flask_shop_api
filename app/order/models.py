from app.core.base_model import BaseModel
from app.core.app import db
from app.status.models import Status
from sqlalchemy.dialects.postgresql import UUID


class Order(BaseModel):
    __tablename__ = 'order'

    user_id = db.Column(UUID(as_uuid=True), db.ForeignKey('user.id'))
    status_id = db.Column(UUID(as_uuid=True), db.ForeignKey('status.id'))
    order_total = db.Column(
        db.DECIMAL(precision=10, scale=2),
        nullable=True
    )

    user = db.relationship('User', lazy=True)
    status = db.relationship(Status, lazy=True)
    items = db.relationship('OrderItem',
                            cascade="save-update, merge, delete",
                            lazy=True)
    deleted = db.Column(db.Boolean, default=False)
    payment_status = db.Column(db.String(32), default='UNPAID', nullable=False)

    def __init__(self, id=None, user_id=None, status_id=None, deleted=None, payment_status='UNPAID'):
        self.id = id
        self.user_id = user_id
        self.status_id = status_id
        self.deleted = deleted
        self.payment_status = payment_status

    def __repr__(self):
        return "<%r (%r)" % (self.__class__.__name__, self.id)


class OrderItem(db.Model):
    __tablename__ = 'order_item'

    order_id = db.Column(
        db.Integer, db.ForeignKey('order.id'), primary_key=True)
    product_id = db.Column(
        UUID(as_uuid=True), db.ForeignKey('product.id'), primary_key=True)
    price = db.Column(db.DECIMAL(precision=10, scale=2))
    quantity = db.Column(db.Integer)
    created_at = db.Column(db.DateTime,
                           default=db.func.current_timestamp())
    updated_at = db.Column(
        db.DateTime, default=db.func.current_timestamp(),
        onupdate=db.func.current_timestamp()
    )

    order = db.relationship('Order', lazy=True, overlaps="items")
    product = db.relationship('Product', lazy=True)

    def __init__(self, order_id, product_id, price, quantity):
        self.order_id = order_id
        self.product_id = product_id
        self.price = price
        self.quantity = quantity

    def __repr__(self):
        return "%s(%s, %s)" % (
            self.__class__.__name__, self.order_id, self.product_id)


class PaymentTransaction(BaseModel):
    """Tracks M-PESA STK Push payment attempts and reconciliation state."""
    __tablename__ = 'payment_transaction'

    order_id = db.Column(
        db.Integer, db.ForeignKey('order.id'), nullable=False, index=True)
    provider = db.Column(db.String(32), default='MPESA', nullable=False)
    amount = db.Column(db.DECIMAL(precision=10, scale=2), nullable=False)
    currency = db.Column(db.String(8), default='KES', nullable=False)
    phone_number = db.Column(db.String(32), nullable=False)
    merchant_request_id = db.Column(db.String(128), unique=True, nullable=True)
    checkout_request_id = db.Column(db.String(128), unique=True, nullable=True)
    mpesa_receipt_number = db.Column(db.String(64), unique=True, nullable=True)
    status = db.Column(db.String(32), default='PENDING', nullable=False)
    result_code = db.Column(db.Integer, nullable=True)
    result_desc = db.Column(db.String(255), nullable=True)
    callback_payload = db.Column(db.Text, nullable=True)
    completed_at = db.Column(db.DateTime, nullable=True)

    order = db.relationship('Order', lazy=True)
