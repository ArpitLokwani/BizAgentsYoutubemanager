"""Integration tests require a local Firestore emulator. See docs/firestore-admin.md."""

import os
import unittest
import uuid
from unittest.mock import patch

from services import admin_service as admin


@unittest.skipUnless(os.getenv("FIRESTORE_EMULATOR_HOST", "").startswith("127.0.0.1:"),
                     "Requires local Firestore emulator")
class AdminStorageTests(unittest.TestCase):
    def setUp(self):
        env = patch.dict(os.environ, FIREBASE_PROJECT_ID="demo-" + uuid.uuid4().hex[:18])
        env.start()
        self.addCleanup(env.stop)
        admin._client.cache_clear()
        self.addCleanup(admin._client.cache_clear)

    def test_billing_and_restart(self):
        user = dict(uid="customer", email="A@example.org", name="A")
        admin.record_user_seen(user)
        self.assertEqual(admin.account_plan_label("customer"), "Free")
        admin.create_payment_intent("customer", user["email"], "starter")
        payment = dict(id="pay_1", amount=49900, currency="INR", email=user["email"])
        self.assertTrue(admin.user_can_claim_payment("customer", "pay_1", 49900))
        self.assertEqual(admin.record_captured_payment(payment, "")["status"], "captured")
        admin._client.cache_clear()
        admin.record_user_seen(user)
        self.assertEqual(admin.account_plan_label("customer"), "Starter")
        admin._user("customer").update({"plan_monthly_limit": 1})
        slot = admin.reserve_short_slot("customer")
        with self.assertRaises(ValueError):
            admin.reserve_short_slot("customer")
        admin.release_short_slot(slot)
        slot = admin.reserve_short_slot("customer")
        admin.record_short_for_user("customer", {}, "video", 15, "image", slot)
        self.assertTrue(admin.record_captured_payment(payment, "")["duplicate"])
        with self.assertRaises(ValueError):
            admin.reserve_short_slot("customer")
        self.assertTrue(admin.set_user_disabled("customer", True))
        self.assertTrue(admin.user_is_disabled("customer"))
        for _ in range(2):
            admin.record_page_view("visitor", "/studio")
        report = admin.dashboard_data()
        self.assertEqual(report["stats"], dict(visitors=1, page_views=2, users=1, shorts=1))
        self.assertEqual(report["users"][0]["plan_shorts_used"], 1)
        self.assertEqual(len(report["payments"]), 1)
        self.assertEqual(len(report["activity"]), 2)

    def test_empty_start_and_repeat_startup(self):
        admin.verify_admin_storage()
        self.assertEqual(admin.dashboard_data()["stats"], dict(visitors=0, page_views=0, users=0, shorts=0))
        user = dict(uid="returning", email="returning@example.org")
        admin.record_user_seen(user)
        self.assertEqual(admin.account_plan_label(user["uid"]), "Free")
        admin.set_user_disabled(user["uid"], True)
        admin._client.cache_clear()
        admin.verify_admin_storage()
        self.assertTrue(admin.user_is_disabled(user["uid"]))
        self.assertEqual(admin.dashboard_data()["stats"]["users"], 1)
