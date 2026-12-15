"""Run python -m unittest discover -s tests with project dependencies installed."""

import os
import tempfile
import unittest
from contextlib import ExitStack
from email import policy
from email.parser import BytesParser
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient


VIDEO = b"\x00\x00\x00\x18ftypisom" + b"sample" * 200000


class MediaLifecycleTests(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        self.stack = stack
        directory = Path(stack.enter_context(tempfile.TemporaryDirectory()))
        path = directory / "admin.db"
        with patch.dict(os.environ, GYNEE_ADMIN_DB_PATH=str(path), OPENAI_API_KEY="test"):
            from backend import agent, main
            from services import admin_service, scheduler_service
        self.agent, self.main, self.scheduler = agent, main, scheduler_service
        stack.enter_context(patch.object(admin_service, "DB_PATH", path))
        admin_service.init_database()
        user = {"uid": "test"}
        admin_service.record_user_seen(user)
        stack.enter_context(patch.dict(main.app.dependency_overrides, {main.require_firebase_user: lambda: user}))
        self.client = TestClient(main.app)
        stack.callback(self.client.close)
        self.folders = set()

        def write(output_path, **kwargs):
            path = Path(output_path)
            self.folders.add(path.parent)
            path.write_bytes(VIDEO if path.suffix == ".mp4" else b"scratch")
            return str(path)

        for name in ("generate_voice", "create_background_audio", "generate_scene_image",
                     "generate_scene_video_clip", "create_video"):
            stack.enter_context(patch.object(agent, name, side_effect=write))
        stack.enter_context(patch.object(agent, "generate_scenes", return_value=[
            {"scene_number": 1, "visual_prompt": "Test"}
        ]))
        self.options = dict(topic="Test", script_override="Test", metadata_override={
            "title": "Test", "description": "Example", "hashtags": [], "tags": []
        })

    def test_direct_delivery_removes_files_and_preserves_download(self):
        old = self.client.post("/api/create-short", json=self.options)
        self.assertEqual(old.status_code, 406)
        response = self.client.post("/api/create-short", json=self.options, headers={"Accept": "multipart/form-data"})
        self.assertEqual(response.status_code, 200)
        self.assertIn("no-store", response.headers["cache-control"])
        self.assertTrue(self.folders)
        self.assertTrue(all(not folder.exists() for folder in self.folders))
        header = f"Content-Type: {response.headers['content-type']}\r\n\r\n".encode()
        message = BytesParser(policy=policy.default).parsebytes(header + response.content)
        metadata, video = message.iter_parts()
        self.assertNotIn(b"video_path", metadata.get_payload(decode=True))
        self.assertEqual(video.get_payload(decode=True), VIDEO)
        self.assertEqual(self.client.get("/content/output/12345678.mp4").status_code, 404)

    def test_partial_render_failure_and_motion_cleanup(self):
        with patch.object(self.agent, "create_video", side_effect=RuntimeError("render failed")):
            with self.assertRaisesRegex(RuntimeError, "render failed"):
                self.agent.create_short(**self.options)
        self.assertTrue(self.folders)
        self.assertTrue(all(not folder.exists() for folder in self.folders))
        with patch.dict(os.environ, GEMINI_API_KEY="test"):
            result = self.agent.create_short(**self.options, visual_mode="gemini_video")
        self.assertEqual(result["video_bytes"], VIDEO)
        self.assertTrue(all(not folder.exists() for folder in self.folders))

    def test_publish_releases_spooled_upload(self):
        with patch.object(self.main, "get_youtube_owner", return_value="test"), \
                patch.object(self.main, "is_youtube_connected", return_value=True), \
                patch.object(self.main, "upload_video", return_value={"url": "https://example.org"}) as upload:
            response = self.client.post("/api/youtube/upload", data={"title": "Title", "tags": ["a", "b"]},
                                        files={"video": ("short.mp4", VIDEO, "video/mp4")})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(upload.call_args.kwargs["tags"], ["a", "b"])
        self.assertTrue(upload.call_args.kwargs["video_file"].closed)

    def test_scheduled_upload_releases_stream_even_on_error(self):
        for failure in (False, True):
            with patch.object(self.scheduler, "_generate_job_video", return_value=VIDEO), \
                    patch.object(self.scheduler, "is_youtube_connected", return_value=True), \
                    patch.object(self.scheduler, "update_job"), \
                    patch.object(self.scheduler, "upload_video", return_value={"url": "https://example.org"}) as upload, \
                    patch.object(self.scheduler, "_mark_job_failed") as failed:
                if failure:
                    upload.side_effect = RuntimeError("upload failed")
                self.scheduler._publish_job({"id": "job", "topic": "Test"})
                self.assertTrue(upload.call_args.kwargs["video_file"].closed)
                self.assertEqual(failed.called, failure)
