"""Run with python -m unittest discover -s tests after installing requirements.txt."""

import os
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier
from unittest.mock import patch

from fastapi import HTTPException


class FreeVideoTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        path = Path(directory.name) / "admin.db"
        with patch.dict(os.environ, GYNEE_ADMIN_DB_PATH=str(path)):
            from backend import main
            from services import admin_service, scheduler_service
        self.api = main
        self.admin = admin_service
        self.scheduler = scheduler_service
        storage = patch.object(admin_service, "DB_PATH", path)
        storage.start()
        self.addCleanup(storage.stop)
        admin_service.init_database()
        self.user = {"uid": "one", "email": "first@example.org"}
        self.other = {"uid": "two", "email": "second@example.org"}
        for user in (self.user, self.other):
            admin_service.record_user_seen(user)
        self.request = main.CreateShortRequest(topic="A test")
        self.job = dict(owner_uid="one", topic="Scheduled", duration=15, language="English")

    def test_account_identity_and_upgrade(self):
        self.assertTrue(self.api.register_account_session(self.user)["free_video_available"])
        with patch.object(self.api, "create_short", side_effect=lambda **kw: {"video_url": "/content/video.mp4"}) as make:
            self.assertTrue(self.api.create_youtube_short(self.request, self.user)["free_video_used"])
            self.admin.record_user_seen(dict(uid="one", email="new@example.org"))
            self.admin.init_database()
            self.assertFalse(self.api.register_account_session(self.user)["free_video_available"])
            with self.assertRaises(HTTPException) as rejected:
                self.api.create_youtube_short(self.request, self.user)
            self.assertEqual(rejected.exception.status_code, 402)
            self.assertTrue(self.api.create_youtube_short(self.request, self.other)["free_video_used"])
            self.assertEqual(make.call_count, 2)
            self.admin.record_captured_payment(
                {"id": "pay_test", "amount": 19900, "currency": "INR"}, "", "one")
            self.assertFalse(self.api.create_youtube_short(self.request, self.user)["free_video_used"])
            users = {u["uid"]: u for u in self.admin.dashboard_data()["users"]}
            self.assertEqual(users["one"]["plan_shorts_used"], 1)
            self.assertEqual(users["one"]["total_shorts"], 2)
            with self.admin._connect() as db:
                db.execute("UPDATE gynee_users SET plan_expires_at='2020' WHERE uid='one'")
            with self.assertRaises(self.admin.SubscriptionRequired):
                self.admin.reserve_short_slot("one")

    def test_simultaneous_claims(self):
        start = Barrier(2)

        def claim():
            start.wait()
            try:
                return self.admin.reserve_short_slot("one")
            except ValueError:
                return None

        with ThreadPoolExecutor(max_workers=2) as pool:
            slots = list(pool.map(lambda _: claim(), range(2)))
        self.assertEqual(sum(bool(slot) for slot in slots), 1)

    def test_failure_and_scheduled_generation_share_allowance(self):
        with patch.object(self.api, "create_short", return_value={}):
            with self.assertRaises(HTTPException):
                self.api.create_youtube_short(self.request, self.user)
        with patch.object(self.scheduler, "create_short", side_effect=RuntimeError("render failed")):
            with self.assertRaises(RuntimeError):
                self.scheduler._generate_job_video(self.job)
        with patch.object(self.scheduler, "create_short", return_value={"video_url": "/content/a.mp4"}) as make:
            self.scheduler._generate_job_video(self.job)
            with self.assertRaises(self.admin.SubscriptionRequired):
                self.scheduler._generate_job_video(self.job)
            make.assert_called_once()
        with self.assertRaises(HTTPException) as rejected:
            self.api.prepare_short(self.api.PrepareShortRequest(topic="Next"), self.user)
        self.assertEqual(rejected.exception.status_code, 402)

    def test_paid_limit_and_disabled_accounts(self):
        self.admin.set_user_disabled("two", True)
        with self.assertRaises(ValueError):
            self.admin.reserve_short_slot("two")
        self.admin.record_captured_payment(
            {"id": "pay_plan", "amount": 19900, "currency": "INR"}, "", "one")
        with self.admin._connect() as db:
            db.execute("UPDATE gynee_users SET plan_monthly_limit=1 WHERE uid='one'")
        with patch.object(self.api, "create_short", return_value={"video_url": "/content/a.mp4"}):
            self.assertFalse(self.api.create_youtube_short(self.request, self.user)["free_video_used"])
        with self.assertRaisesRegex(ValueError, "billing period"):
            self.admin.reserve_short_slot("one")
