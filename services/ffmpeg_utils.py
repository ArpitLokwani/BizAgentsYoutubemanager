import shutil


def get_ffmpeg_executable() -> str:
    """Use system FFmpeg when installed, otherwise use the packaged binary."""
    executable = shutil.which("ffmpeg")
    if executable:
        return executable

    try:
        import imageio_ffmpeg

        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception as error:
        raise RuntimeError(
            "FFmpeg is unavailable. Install the system ffmpeg package or "
            "the imageio-ffmpeg Python dependency."
        ) from error
