
import os
from pathlib import Path

from dotenv import load_dotenv
from openai import OpenAI

load_dotenv()

api_key = os.getenv("OPENAI_API_KEY")

if not api_key:
    raise RuntimeError(
        "OPENAI_API_KEY is missing. Check your .env file."
    )

client = OpenAI(api_key=api_key)


# Available narration voices
VOICE_PRESETS = {
    "female_soft": {
        "voice": "coral",
        "instructions": (
            "Speak in a soft, warm, gentle and emotional female-style "
            "narration. Use natural Hindi pronunciation, subtle emotion, "
            "calm pacing and clear words. Avoid sounding robotic."
        ),
    },

    "female_natural": {
        "voice": "shimmer",
        "instructions": (
            "Speak in a warm, natural and friendly female-style voice. "
            "Use clear pronunciation, expressive delivery and "
            "conversational pacing."
        ),
    },

    "male_deep": {
        "voice": "onyx",
        "instructions": (
            "Speak in a deep, calm and expressive male-style narration. "
            "Use clear pronunciation, measured pacing and natural emotion."
        ),
    },

    "male_natural": {
        "voice": "echo",
        "instructions": (
            "Speak in a natural, friendly male-style voice. "
            "Use clear pronunciation, conversational pacing and "
            "engaging storytelling expression."
        ),
    },
}


def generate_voice(
    text: str,
    output_path: str,
    voice_preset: str = "female_soft",
):

    if not text or not text.strip():
        raise ValueError("Voice generation text cannot be empty.")

    if voice_preset not in VOICE_PRESETS:
        raise ValueError(
            f"Invalid voice preset: {voice_preset}. "
            f"Available voices: {list(VOICE_PRESETS.keys())}"
        )

    preset = VOICE_PRESETS[voice_preset]

    Path(output_path).parent.mkdir(
        parents=True,
        exist_ok=True,
    )

    response = client.audio.speech.create(
        model="gpt-4o-mini-tts",
        voice=preset["voice"],
        input=text,
        instructions=preset["instructions"],
        response_format="mp3",
    )

    response.stream_to_file(output_path)

    return output_path
