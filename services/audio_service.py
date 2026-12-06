
import subprocess
from pathlib import Path

from services.ffmpeg_utils import get_ffmpeg_executable


# =====================================================
# AUDIO CONFIGURATION
# =====================================================

BACKGROUND_MUSIC_FILE = "emotional/emotional.mp3"


# =====================================================
# MIX VOICE + BACKGROUND MUSIC
# =====================================================

def create_background_audio(
    voice_path: str,
    output_path: str,
    music_dir: str,
    music_volume: float = 0.20,
):

    voice_file = Path(voice_path)
    music_file = Path(music_dir) / BACKGROUND_MUSIC_FILE
    output_file = Path(output_path)

    # ---------------------------------------------
    # Validate input files
    # ---------------------------------------------

    if not voice_file.exists():
        raise FileNotFoundError(
            f"Voice audio not found: {voice_file}"
        )

    if not music_file.exists():
        raise FileNotFoundError(
            f"Background music not found: {music_file}"
        )

    output_file.parent.mkdir(parents=True, exist_ok=True)

    # Keep volume between 0 and 1
    music_volume = max(
        0.0,
        min(float(music_volume), 1.0)
    )

    # ---------------------------------------------
    # Audio mixing
    # ---------------------------------------------

    print("\nMixing narration and background music...")
    print("Background track:", BACKGROUND_MUSIC_FILE)
    print("Narration volume: 100%")
    print(
        f"Background music volume: {music_volume * 100:.0f}%"
    )

    command = [
        get_ffmpeg_executable(),
        "-y",

        # Original narration
        "-i", str(voice_file),

        # Loop background music until narration ends
        "-stream_loop", "-1",
        "-i", str(music_file),

        # Mix both audio tracks
        "-filter_complex",
        (
            "[0:a]volume=1.0[voice];"
            f"[1:a]volume={music_volume}[music];"
            "[voice][music]"
            "amix=inputs=2:duration=first:"
            "dropout_transition=2:normalize=0[audio]"
        ),

        "-map", "[audio]",
        "-c:a", "libmp3lame",
        "-q:a", "2",

        str(output_file),
    ]

    # ---------------------------------------------
    # Execute FFmpeg
    # ---------------------------------------------

    try:
        subprocess.run(
            command,
            check=True,
            capture_output=True,
            text=True,
        )

    except subprocess.CalledProcessError as error:

        print("\nFFmpeg audio mixing failed:")
        print(error.stderr)

        raise RuntimeError(
            "Could not mix background music with narration."
        ) from error

    # ---------------------------------------------
    # Validate output
    # ---------------------------------------------

    if not output_file.exists():
        raise RuntimeError(
            "Mixed audio file was not created."
        )

    print("\nBackground music mixed successfully!")
    print("Music:", BACKGROUND_MUSIC_FILE)
    print("Output:", output_file)

    return str(output_file)
