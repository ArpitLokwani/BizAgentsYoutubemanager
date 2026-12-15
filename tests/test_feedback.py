"""Run python -m unittest discover -s tests -p test_feedback.py."""

import io
import json
import os
import tempfile
import unittest
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient


class FeedbackTests(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        database = Path(stack.enter_context(tempfile.TemporaryDirectory())) / "admin.db"
        stack.enter_context(patch.dict(os.environ, GYNEE_ADMIN_DB_PATH=str(database),
                                      OPENAI_API_KEY="test", RESEND_API_KEY="test"))
        from backend import main
        from services import admin_service
        stack.enter_context(patch.object(admin_service, "DB_PATH", database))
        admin_service.init_database()
        self.user = {"uid": "user1", "email": "tester@example.org", "email_verified": True}
        self.auth = main.require_firebase_user
        self.app = main.app
        stack.enter_context(patch.dict(main.app.dependency_overrides, {self.auth: lambda: self.user}))
        self.client = TestClient(main.app)
        stack.callback(self.client.close)
        self.send = stack.enter_context(patch("services.feedback_service.urlopen"))
        self.send.return_value = io.BytesIO(b'{"id":"accepted"}')

    def test_recipient_and_verified_reply_address(self):
        data = {"improvements": "Faster exports", "likes": "Simple UI", "comments": "हिंदी",
                "to": "other@example.org", "reply_to": "other@example.org"}
        response = self.client.post("/api/feedback", json=data)
        self.assertEqual(response.status_code, 200)
        request = self.send.call_args.args[0]
        payload = json.loads(request.data)
        self.assertEqual(payload["to"], ["info@gyneeai.com"])
        self.assertEqual(payload["reply_to"], self.user["email"])
        for field in ("improvements", "likes", "comments"):
            self.assertIn(data[field], payload["text"])
        self.assertEqual(self.client.post("/api/feedback", json=data).status_code, 429)
        self.send.assert_called_once()

    def test_validation_and_single_answer(self):
        for data, status in [({}, 400), ({"likes": "   "}, 400), ({"comments": "X" * 1001}, 422)]:
            self.assertEqual(self.client.post("/api/feedback", json=data).status_code, status)
        self.send.assert_not_called()
        self.user["email_verified"] = False
        self.assertEqual(self.client.post("/api/feedback", json={"likes": "Great"}).status_code, 200)
        self.assertNotIn("reply_to", json.loads(self.send.call_args.args[0].data))

    def test_missing_credentials_and_provider_failure(self):
        with patch.dict(os.environ, RESEND_API_KEY=""):
            self.assertEqual(self.client.post("/api/feedback", json={"likes": "A"}).status_code, 503)
        self.send.assert_not_called()
        self.user["uid"] = "user2"
        self.send.side_effect = TimeoutError("provider unavailable")
        response = self.client.post("/api/feedback", json={"comments": "B"})
        self.assertEqual(response.status_code, 503)
        self.assertNotIn("provider unavailable", response.text)

    def test_signed_out(self):
        del self.app.dependency_overrides[self.auth]
        self.assertEqual(self.client.post("/api/feedback", json={"likes": "A"}).status_code, 401)
        self.send.assert_not_called()
