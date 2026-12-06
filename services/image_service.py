import os
from pathlib import Path

from dotenv import load_dotenv
from openai import OpenAI

load_dotenv()

api_key = os.getenv("OPENAI_API_KEY")

if not api_key:
    raise RuntimeError("OPENAI_API_KEY is missing")

client = OpenAI(api_key=api_key)


def generate_scene_image(
    scene_prompt: str,
    output_path: str,
):
    """
    Generate a vertical image for a YouTube Short scene.
    """

    output_file = Path(output_path)
    output_file.parent.mkdir(parents=True, exist_ok=True)

    prompt = f"""
Create a cinematic vertical image for a YouTube Shorts video.

Scene:
{scene_prompt}

Style:
- cinematic
- realistic
- visually engaging
- high detail
- dramatic lighting
- documentary style
- suitable for a professional YouTube Short
- vertical composition
- no text
- no captions
- no logos
- no watermark
"""

    print(f"\nGenerating image:")
    print(scene_prompt)

    response = client.images.generate(
        model="gpt-image-2",
        prompt=prompt,
        size="1024x1536",
    )

    image_base64 = response.data[0].b64_json

    import base64

    image_bytes = base64.b64decode(image_base64)

    with open(output_file, "wb") as f:
        f.write(image_bytes)

    print(f"Image saved: {output_file}")

    return str(output_file)