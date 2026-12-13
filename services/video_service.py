
import subprocess
from pathlib import Path

from services.ffmpeg_utils import get_ffmpeg_executable


ALLOWED_DURATIONS = {10, 15, 25}


def create_video(
    audio_path: str,
    output_path: str,
    image_paths: list[str] | None = None,
    duration: int = 15,
    video_paths: list[str] | None = None,
    video_durations: list[int] | None = None,
):
    """
    Create a vertical YouTube Short with an exact duration.

    Supported durations: 10, 15 and 25 seconds.
    Images receive a slow zoom animation and are distributed evenly.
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

    image_paths = image_paths or []
    video_paths = video_paths or []
    video_durations = video_durations or []
    if bool(image_paths) == bool(video_paths):
        raise RuntimeError("Provide either scene images or generated video clips.")
    if video_paths and video_durations and len(video_paths) != len(video_durations):
        raise RuntimeError("Each generated video clip needs a matching duration.")
    if video_durations and sum(video_durations) != duration:
        raise RuntimeError("Generated clip durations must add up to the final duration.")

    if not Path(audio_path).exists():
        raise RuntimeError(
            f"Audio file not found: {audio_path}"
        )

    media_paths = video_paths or image_paths
    for media_path in media_paths:
        if not Path(media_path).exists():
            raise RuntimeError(f"Scene media not found: {media_path}")

    scene_duration = duration / len(media_paths)

    command = [get_ffmpeg_executable(), "-y"]

    # --------------------------------------------------
    # SCENE INPUTS
    # --------------------------------------------------

    for media_path in media_paths:
        if video_paths:
            command.extend(["-i", media_path])
        else:
            command.extend([
                "-loop", "1",
                "-framerate", "1",
                "-t", str(scene_duration),
                "-i", media_path,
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

    for index in range(len(media_paths)):
        clip_duration = (
            video_durations[index]
            if video_paths and video_durations
            else scene_duration
        )
        if video_paths:
            scene_filter = (
                f"[{index}:v]"
                "scale=1080:1920:"
                "force_original_aspect_ratio=increase,"
                "crop=1080:1920,"
                "fps=30,"
                "setsar=1,"
                f"trim=duration={clip_duration},"
                "setpts=PTS-STARTPTS"
            )
        else:
            frame_count = int(scene_duration * 30)
            scene_filter = (
                f"[{index}:v]"
                "scale=1080:1920:"
                "force_original_aspect_ratio=increase,"
                "crop=1080:1920,"
                f"zoompan=z='min(zoom+0.0005,1.08)':"
                "x='iw/2-(iw/zoom/2)':"
                "y='ih/2-(ih/zoom/2)':"
                f"d={frame_count}:s=1080x1920:fps=30,"
                "setsar=1,"
                f"trim=duration={clip_duration},"
                "setpts=PTS-STARTPTS"
            )

        filter_parts.append(f"{scene_filter}[v{index}]")

    concat_inputs = "".join(
        f"[v{index}]"
        for index in range(len(media_paths))
    )

    filter_parts.append(
        f"{concat_inputs}"
        f"concat=n={len(media_paths)}:v=1:a=0,"
        f"trim=duration={duration},"
        "setpts=PTS-STARTPTS"
        "[vout]"
    )

    # Normalize audio to the exact requested duration.
    audio_index = len(media_paths)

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
    print("Scenes:", len(media_paths))
    print("Scene duration:", scene_duration)
    if video_durations:
        print("Generated clip durations:", video_durations)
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
