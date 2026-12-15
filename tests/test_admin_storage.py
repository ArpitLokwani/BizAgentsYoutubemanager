"""Run python -m unittest discover -s tests -p test_admin_storage.py."""

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


class AdminStorageTests(unittest.TestCase):
    def test_railway_restart_without_firebase_credentials(self):
        with tempfile.TemporaryDirectory() as folder:
            env = dict(os.environ, RAILWAY_PROJECT_ID="test", RAILWAY_VOLUME_MOUNT_PATH=folder,
                       GYNEE_ADMIN_DB_PATH="", FIREBASE_SERVICE_ACCOUNT_JSON='{"web":{}}')

            def run(code):
                result = subprocess.run(
                    [sys.executable, "-c", "from services import admin_service as admin\n" + code],
                    cwd=Path(__file__).resolve().parents[1], env=env, capture_output=True, text=True,
                )
                self.assertEqual(result.returncode, 0, result.stderr)
                return result.stdout.strip()

            self.assertEqual(run("""
admin.record_user_seen({"uid": "test", "email": "test@example.org"})
print(admin.account_plan_label("test"))
admin.record_captured_payment({"id": "pay_test", "amount": 49900, "currency": "INR"}, "", "test")
admin.set_user_disabled("test", True)
"""), "Free")
            self.assertTrue((Path(folder) / "gynee_admin.db").is_file())
            self.assertEqual(run("""
print(admin.account_plan_label("test"), admin.user_is_disabled("test"),
      len(admin.dashboard_data()["payments"]))
"""), "Starter True 1")
            env["GYNEE_ADMIN_DB_PATH"] = str(Path(folder) / "custom.db")
            self.assertEqual(run('print(admin.dashboard_data()["stats"]["users"])'), "0")
