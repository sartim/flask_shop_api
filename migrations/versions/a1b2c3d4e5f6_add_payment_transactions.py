"""Add payment_transaction table and order.payment_status

Revision ID: a1b2c3d4e5f6
Revises: 7397d13e17f2
Create Date: 2026-12-04 22:00:00.000000
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = 'a1b2c3d4e5f6'
down_revision = '7397d13e17f2'
branch_labels = None
depends_on = None


def upgrade():
    op.add_column(
        'order',
        sa.Column('payment_status', sa.String(length=32), nullable=False, server_default='UNPAID'),
    )
    op.create_table(
        'payment_transaction',
        sa.Column('id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('created_at', sa.DateTime(), nullable=True),
        sa.Column('updated_at', sa.DateTime(), nullable=True),
        sa.Column('order_id', sa.Integer(), nullable=False),
        sa.Column('provider', sa.String(length=32), nullable=False),
        sa.Column('amount', sa.DECIMAL(precision=10, scale=2), nullable=False),
        sa.Column('currency', sa.String(length=8), nullable=False),
        sa.Column('phone_number', sa.String(length=32), nullable=False),
        sa.Column('merchant_request_id', sa.String(length=128), nullable=True),
        sa.Column('checkout_request_id', sa.String(length=128), nullable=True),
        sa.Column('mpesa_receipt_number', sa.String(length=64), nullable=True),
        sa.Column('status', sa.String(length=32), nullable=False),
        sa.Column('result_code', sa.Integer(), nullable=True),
        sa.Column('result_desc', sa.String(length=255), nullable=True),
        sa.Column('callback_payload', sa.Text(), nullable=True),
        sa.Column('completed_at', sa.DateTime(), nullable=True),
        sa.ForeignKeyConstraint(['order_id'], ['order.id']),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('checkout_request_id'),
        sa.UniqueConstraint('merchant_request_id'),
        sa.UniqueConstraint('mpesa_receipt_number'),
    )
    op.create_index(op.f('ix_payment_transaction_order_id'), 'payment_transaction', ['order_id'], unique=False)


def downgrade():
    op.drop_index(op.f('ix_payment_transaction_order_id'), table_name='payment_transaction')
    op.drop_table('payment_transaction')
    op.drop_column('order', 'payment_status')
