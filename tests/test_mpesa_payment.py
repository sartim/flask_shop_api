import unittest
from unittest.mock import patch, MagicMock

from app.core.app import app, db
from app.order.models import Order, PaymentTransaction
from app.order.mpesa_service import (
    normalize_kenyan_phone,
    mask_phone,
    initiate_stk_push,
    process_stk_callback,
)
from app.user.models import User


class TestMpesaPaymentLifecycle(unittest.TestCase):
    def setUp(self):
        app.config['TESTING'] = True
        self.app_ctx = app.app_context()
        self.app_ctx.push()
        self.client = app.test_client()

    def tearDown(self):
        db.session.rollback()
        self.app_ctx.pop()

    def test_phone_validation_and_masking(self):
        self.assertEqual(normalize_kenyan_phone('0712345678'), '254712345678')
        self.assertEqual(normalize_kenyan_phone('+254712345678'), '254712345678')
        self.assertEqual(normalize_kenyan_phone('254112345678'), '254112345678')
        with self.assertRaises(ValueError):
            normalize_kenyan_phone('12345')
        self.assertEqual(mask_phone('254712345678'), '2547****5678')

    def test_unauthorized_stk_push(self):
        res = self.client.post('/api/v1/payments/mpesa/stk-push', json={'order_id': 1, 'phone': '0712345678'})
        self.assertEqual(res.status_code, 401)

    def test_unauthorized_demo_seed(self):
        res = self.client.post('/api/v1/demo/seed')
        self.assertEqual(res.status_code, 401)

    def test_malformed_callback_rejected(self):
        res = self.client.post('/api/v1/payments/mpesa/callback', json={'invalid': True})
        self.assertEqual(res.status_code, 400)

    def test_unknown_transaction_callback(self):
        payload = {
            'Body': {
                'stkCallback': {
                    'MerchantRequestID': 'unknown-mr',
                    'CheckoutRequestID': 'unknown-cr',
                    'ResultCode': 0,
                    'ResultDesc': 'Success',
                }
            }
        }
        res = self.client.post('/api/v1/payments/mpesa/callback', json=payload)
        self.assertEqual(res.status_code, 404)


if __name__ == '__main__':
    unittest.main()
