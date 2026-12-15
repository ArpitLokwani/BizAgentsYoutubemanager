"""Run with python -m unittest discover -s tests. Rendering requires FFmpeg and ffprobe."""

import json
import shutil
import signal
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from services.video_service import create_video


class VideoServiceTests(unittest.TestCase):
    def test_interrupted_process_reports_signal(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "sample"
            path.touch()
            with patch("services.video_service.get_ffmpeg_executable", return_value="ffmpeg"), \
                    patch("services.video_service.subprocess.run") as run:
                run.return_value = subprocess.CompletedProcess([], -signal.SIGKILL, stderr="")
                with self.assertRaisesRegex(RuntimeError, "SIGKILL"):
                    create_video(str(path), str(path) + ".mp4", [str(path)], 10)

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "Needs FFmpeg and ffprobe")
    def test_six_stills_and_short_audio(self):
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            audio = str(folder / "audio.mp3")
            output = str(folder / "short.mp4")
            subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i",
                            "sine=frequency=440:sample_rate=24000:duration=24.72", audio], check=True)
            images = []
            for color in ("red", "green", "blue", "yellow", "purple", "orange"):
                image = str(folder / f"{color}.png")
                subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i",
                                f"color={color}:size=1024x1536", "-frames:v", "1", image], check=True)
                images.append(image)
            create_video(audio, output, images, 25)
            probe = subprocess.check_output(["ffprobe", "-v", "error", "-show_streams", "-of", "json", output])
            streams = {s["codec_type"]: s for s in json.loads(probe)["streams"]}
            video = streams["video"]
            self.assertEqual((video["width"], video["height"], int(video["nb_frames"])), (1080, 1920, 750))
            for kind in ("video", "audio"):
                self.assertAlmostEqual(float(streams[kind]["duration"]), 25, delta=0.03)
