"""Run with python -m unittest discover -s tests after installing requirements.txt."""

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch


class PlanPriceTests(unittest.TestCase):
    def test_checkout_capture_and_restart(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "admin.db"
            with patch.dict(os.environ, GYNEE_ADMIN_DB_PATH=str(path),
                            RAZORPAY_KEY_ID="test", RAZORPAY_KEY_SECRET="test"):
                from services import admin_service as admin, razorpay_service as checkout
                with patch.object(admin, "DB_PATH", path), patch.object(checkout, "urlopen") as send:
                    send.return_value.__enter__.return_value.read.return_value = b'{"short_url":"https://example.org"}'
                    admin.init_database()
                    catalog = admin.supported_plan_catalog()
                    for plan, amount, limit in (("basic", 19900, 15), ("starter", 49900, 30), ("professional", 99900, 60)):
                        with self.subTest(plan=plan):
                            self.assertEqual(catalog[plan], {"price_inr": amount // 100, "shorts_per_month": limit})
                            admin.record_user_seen({"uid": plan})
                            intent = admin.create_payment_intent(plan, "", plan)
                            checkout.create_razorpay_payment_link(plan, plan)
                            payload = json.loads(send.call_args.args[0].data)
                            self.assertEqual(payload["amount"], amount)
                            with admin._connect() as db:
                                row = db.execute("SELECT amount FROM gynee_payment_intents WHERE intent_id=?",
                                                 (intent,)).fetchone()
                                self.assertEqual(row["amount"], amount)
                            payment = {"id": "pay_" + plan, "amount": amount, "currency": "INR"}
                            result = admin.record_captured_payment(payment, "", user_uid=plan)
                            self.assertEqual(result["status"], "captured")
                            admin.init_database()
                            self.assertEqual(admin.account_plan_label(plan), plan.title())
                            self.assertTrue(admin.record_captured_payment(payment, "", user_uid=plan)["duplicate"])
                    self.assertEqual(len(admin.dashboard_data()["payments"]), 3)
                    admin.record_user_seen({"uid": "new"})
                    for plan, amount in (("basic", 100), ("starter", 200)):
                        underpaid = {"id": "pay_low_" + plan, "amount": amount, "currency": "INR"}
                        result = admin.record_captured_payment(underpaid, "", user_uid="new", plan_hint=plan)
                        self.assertEqual(result["status"], "amount_mismatch")
                        self.assertEqual(admin.account_plan_label("new"), "Free")
