import json
import os

from dotenv import load_dotenv
from openai import OpenAI

load_dotenv()

api_key = os.getenv("OPENAI_API_KEY")

if not api_key:
    raise RuntimeError("OPENAI_API_KEY is missing")

client = OpenAI(api_key=api_key)


def generate_scenes(
    topic: str,
    script: str,
    number_of_scenes: int = 6,
):
    prompt = f"""
You are a professional YouTube Shorts scene planner.

Topic:
{topic}

Narration:
{script}

Create exactly {number_of_scenes} visual scenes.

Each scene should visually represent the narration.

Return ONLY valid JSON in this format:

{{
    "scenes": [
        {{
            "scene_number": 1,
            "narration": "...",
            "visual_prompt": "..."
        }}
    ]
}}

Rules:
- Every scene must have a strong visual
- Keep scenes suitable for vertical YouTube Shorts
- Visual prompts should be detailed
- Do not include text inside images
- Do not include logos
- Do not include watermarks
- Keep historical scenes historically appropriate
"""

    response = client.responses.create(
        model="gpt-6-luna",
        input=prompt,
    )

    text = response.output_text.strip()

    # Remove accidental markdown fences
    if text.startswith("```"):
        text = text.replace("```json", "")
        text = text.replace("```", "")
        text = text.strip()

    data = json.loads(text)

    return data["scenes"]
