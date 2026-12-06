
import subprocess
from pathlib import Path

from services.ffmpeg_utils import get_ffmpeg_executable


ALLOWED_DURATIONS = {10, 15, 25}


def create_video(
    audio_path: str,
    output_path: str,
    image_paths: list[str],
    duration: int = 15,
):
    """
    Create a vertical YouTube Short with an exact duration.

    Supported durations: 10, 15 and 25 seconds.
    Images are distributed evenly across the video.
    Audio is trimmed or padded to match the requested duration.
    """

    if duration not in ALLOWED_DURATIONS:
        raise ValueError(
            "Duration must be 10, 15 or 25 seconds."
        )

    Path(output_path).parent.mkdir(
        parents=True,
        exist_ok=True,
    )

    if not image_paths:
        raise RuntimeError("No scene images were provided")

    if not Path(audio_path).exists():
        raise RuntimeError(
            f"Audio file not found: {audio_path}"
        )

    for image_path in image_paths:
        if not Path(image_path).exists():
            raise RuntimeError(
                f"Scene image not found: {image_path}"
            )

    scene_duration = duration / len(image_paths)

    command = [get_ffmpeg_executable(), "-y"]

    # --------------------------------------------------
    # IMAGE INPUTS
    # --------------------------------------------------

    for image_path in image_paths:
        command.extend([
            "-loop", "1",
            "-framerate", "30",
            "-t", str(scene_duration),
            "-i", image_path,
        ])

    # --------------------------------------------------
    # AUDIO INPUT
    # --------------------------------------------------

    command.extend([
        "-i",
        audio_path,
    ])

    # --------------------------------------------------
    # VIDEO FILTERS
    # --------------------------------------------------

    filter_parts = []

    for index in range(len(image_paths)):
        filter_parts.append(
            f"[{index}:v]"
            "scale=1080:1920:"
            "force_original_aspect_ratio=increase,"
            "crop=1080:1920,"
            "fps=30,"
            "setsar=1,"
            f"trim=duration={scene_duration},"
            "setpts=PTS-STARTPTS"
            f"[v{index}]"
        )

    concat_inputs = "".join(
        f"[v{index}]"
        for index in range(len(image_paths))
    )

    filter_parts.append(
        f"{concat_inputs}"
        f"concat=n={len(image_paths)}:v=1:a=0,"
        f"trim=duration={duration},"
        "setpts=PTS-STARTPTS"
        "[vout]"
    )

    # Normalize audio to the exact requested duration.
    audio_index = len(image_paths)

    filter_parts.append(
        f"[{audio_index}:a]"
        "aresample=44100,"
        f"atrim=duration={duration},"
        "asetpts=PTS-STARTPTS,"
        f"apad=whole_dur={duration},"
        f"atrim=duration={duration}"
        "[aout]"
    )

    filter_complex = ";".join(filter_parts)

    # --------------------------------------------------
    # FINAL FFMPEG COMMAND
    # --------------------------------------------------

    command.extend([
        "-filter_complex",
        filter_complex,

        "-map", "[vout]",
        "-map", "[aout]",

        "-t", str(duration),

        "-c:v", "libx264",
        "-preset", "veryfast",
        "-crf", "23",
        "-pix_fmt", "yuv420p",
        "-r", "30",

        "-c:a", "aac",
        "-b:a", "192k",

        "-ar", "44100",

        "-movflags", "+faststart",

        output_path,
    ])

    print("\n========== FFMPEG ==========")
    print("Duration:", duration, "seconds")
    print("Scenes:", len(image_paths))
    print("Scene duration:", scene_duration)
    print(" ".join(command))
    print("============================")

    result = subprocess.run(
        command,
        capture_output=True,
        text=True,
    )

    if result.returncode != 0:
        raise RuntimeError(
            "FFmpeg failed:\n" + result.stderr
        )

    output_file = Path(output_path)

    if not output_file.exists():
        raise RuntimeError(
            f"Video was not created: {output_path}"
        )

    if output_file.stat().st_size < 10000:
        raise RuntimeError(
            f"Video file is suspiciously small: {output_path}"
        )

    print("\nVIDEO CREATED SUCCESSFULLY")
    print("Output:", output_path)
    print("Expected duration:", duration, "seconds")

    return output_path
