
import json
import os
import uuid
from pathlib import Path

from dotenv import load_dotenv
from openai import OpenAI

from services.script_service import generate_script
from services.voice_service import generate_voice
from services.scene_service import generate_scenes
from services.image_service import generate_scene_image
from services.video_service import create_video
from services.audio_service import create_background_audio
from services.gemini_video_service import generate_scene_video_clip


# =====================================================
# CONFIGURATION
# =====================================================

BASE_DIR = Path(__file__).resolve().parent.parent

AUDIO_DIR = BASE_DIR / "content" / "audio"
MUSIC_DIR = BASE_DIR / "content" / "music"
IMAGE_DIR = BASE_DIR / "content" / "images"
OUTPUT_DIR = BASE_DIR / "content" / "output"

for folder in [AUDIO_DIR, MUSIC_DIR, IMAGE_DIR, OUTPUT_DIR]:
    folder.mkdir(parents=True, exist_ok=True)

load_dotenv(BASE_DIR / ".env")

api_key = os.getenv("OPENAI_API_KEY")

if not api_key:
    raise RuntimeError(
        "OPENAI_API_KEY is missing. Please check your .env file."
    )

client = OpenAI(api_key=api_key)


# =====================================================
# ALLOWED OPTIONS
# =====================================================

ALLOWED_DURATIONS = [10, 15, 25]

ALLOWED_VOICE_PRESETS = {
    "female_soft",
    "female_natural",
    "male_deep",
    "male_natural",
}


# =====================================================
# DESCRIPTION CLEANUP
# =====================================================

def clean_youtube_description(description: str) -> str:
    """Remove unwanted promotional and automatic-generation footers."""

    unwanted_phrases = [
        "Created automatically by BizAgents AI YouTube Creator.",
        "Created automatically by BizAgents AI YouTube Creator",
        "Generated automatically by BizAgents AI YouTube Creator.",
        "Generated automatically by BizAgents AI YouTube Creator",
        "Created with BizAgents AI.",
        "Created with BizAgents.",
    ]

    cleaned_description = str(description or "").strip()

    for phrase in unwanted_phrases:
        cleaned_description = cleaned_description.replace(phrase, "")

    return cleaned_description.strip()


# =====================================================
# YOUTUBE METADATA GENERATION
# =====================================================

def generate_youtube_metadata(
    topic: str,
    language: str,
    script: str,
):
    """Generate YouTube title, description, hashtags and tags."""

    print("\nGenerating YouTube SEO metadata...")

    prompt = f"""
You are an expert YouTube SEO strategist.

Create publishing metadata for this YouTube Short.

VIDEO TOPIC:
{topic}

VIDEO LANGUAGE:
{language}

VIDEO SCRIPT:
{script}

Return valid JSON with this exact structure:

{{
    "title": "Engaging YouTube title",
    "description": "SEO-friendly video description",
    "hashtags": [
        "#Shorts",
        "#RelevantHashtag",
        "#AnotherHashtag"
    ],
    "tags": [
        "keyword 1",
        "keyword 2",
        "keyword 3"
    ]
}}

Requirements:

1. Title:
   - Use the requested language.
   - Make it engaging and searchable.
   - Ideally below 70 characters.
   - Never exceed 100 characters.
   - Do not add unnecessary AI-related wording.

2. Description:
   - Write a compelling opening.
   - Explain what the viewer will learn.
   - Include a like, share and subscribe call to action.
   - Do not invent facts.
   - Do not include hashtags in the description.
   - Do not include any promotional footer.
   - Do not mention BizAgents.
   - Do not mention that the video was created automatically.
   - Do not mention AI tools or AI generation.

3. Hashtags:
   - Generate 3 to 5 relevant hashtags.
   - Include #Shorts.
   - No spaces inside hashtags.

4. Tags:
   - Generate 8 to 15 relevant YouTube search tags.
   - Avoid irrelevant or misleading keywords.

Return JSON only.
"""

    response = client.chat.completions.create(
        model="gpt-6-luna",
        messages=[
            {
                "role": "system",
                "content": (
                    "You are a professional YouTube SEO expert. "
                    "Return valid JSON only."
                ),
            },
            {
                "role": "user",
                "content": prompt,
            },
        ],
        response_format={"type": "json_object"},
    )

    raw_content = response.choices[0].message.content

    if not raw_content:
        raise RuntimeError(
            "YouTube metadata generation returned an empty response."
        )

    metadata = json.loads(raw_content)

    # Title
    title = str(metadata.get("title") or topic).strip()
    title = title[:100]

    # Description
    description = clean_youtube_description(
        metadata.get("description", "")
    )

    # Hashtags
    raw_hashtags = metadata.get("hashtags", [])
    hashtags = []

    if isinstance(raw_hashtags, list):
        for item in raw_hashtags:
            hashtag = str(item).strip().replace(" ", "")

            if not hashtag:
                continue

            if not hashtag.startswith("#"):
                hashtag = "#" + hashtag

            if hashtag.lower() not in [
                existing.lower() for existing in hashtags
            ]:
                hashtags.append(hashtag)

    if not any(tag.lower() == "#shorts" for tag in hashtags):
        hashtags.insert(0, "#Shorts")

    hashtags = hashtags[:5]

    # YouTube tags
    raw_tags = metadata.get("tags", [])
    tags = []

    if isinstance(raw_tags, list):
        for item in raw_tags:
            tag = str(item).strip()

            if tag and tag.lower() not in [
                existing.lower() for existing in tags
            ]:
                tags.append(tag)

    if topic and topic.lower() not in [
        existing.lower() for existing in tags
    ]:
        tags.insert(0, topic.strip())

    tags = tags[:15]

    result = {
        "title": title,
        "description": description,
        "hashtags": hashtags,
        "tags": tags,
    }

    print("\nYOUTUBE METADATA GENERATED")
    print("Title:", result["title"])
    print("Description:", result["description"])
    print("Hashtags:", result["hashtags"])
    print("Tags:", result["tags"])

    return result


# =====================================================
# CREATE YOUTUBE SHORT
# =====================================================

def create_short(
    topic: str,
    language: str = "Hindi",
    duration: int = 15,
    voice_preset: str = "female_soft",
    source_context: str = "",
    script_override: str = "",
    metadata_override: dict | None = None,
    visual_mode: str = "images",
):

    # Validate duration
    if duration not in ALLOWED_DURATIONS:
        raise ValueError(
            "Duration must be 10, 15 or 25 seconds."
        )

    # Validate voice
    if voice_preset not in ALLOWED_VOICE_PRESETS:
        raise ValueError(
            f"Invalid voice preset: {voice_preset}. "
            f"Allowed values: {sorted(ALLOWED_VOICE_PRESETS)}"
        )

    if visual_mode not in {"images", "gemini_video"}:
        raise ValueError("Visual mode must be images or gemini_video.")
    if visual_mode == "gemini_video" and not os.getenv("GEMINI_API_KEY"):
        raise ValueError(
            "Gemini video generation is selected. Add GEMINI_API_KEY to .env."
        )

    job_id = uuid.uuid4().hex[:8]

    # Define every output path before using it
    voice_path = AUDIO_DIR / f"{job_id}.mp3"
    mixed_audio_path = AUDIO_DIR / f"{job_id}_mixed.mp3"
    video_path = OUTPUT_DIR / f"{job_id}.mp4"

    print("\n================================")
    print("BIZAGENTS YOUTUBE AGENT")
    print("Job:", job_id)
    print("Topic:", topic)
    print("Language:", language)
    print("Duration:", duration, "seconds")
    print("Voice:", voice_preset)
    print("================================")

    # ---------------------------------------------
    # 1. Generate script
    # ---------------------------------------------

    print("\n[1/7] Generating script...")

    script = script_override.strip() or generate_script(
        topic=topic,
        language=language,
        duration=duration,
        source_context=source_context,
    )

    if not script:
        raise RuntimeError("Script generation returned empty content.")

    print("\nSCRIPT:")
    print(script)

    # ---------------------------------------------
    # 2. Generate YouTube metadata
    # ---------------------------------------------

    print("\n[2/7] Generating YouTube metadata...")

    metadata = metadata_override or generate_youtube_metadata(
        topic=topic,
        language=language,
        script=script,
    )

    # ---------------------------------------------
    # 3. Generate voice narration
    # ---------------------------------------------

    print("\n[3/7] Generating voice narration...")

    generate_voice(
        text=script,
        output_path=str(voice_path),
        voice_preset=voice_preset,
    )

    if not voice_path.exists() or voice_path.stat().st_size == 0:
        raise RuntimeError(
            f"Voice generation failed: {voice_path}"
        )

    print("Voice generated:", voice_path)

    # ---------------------------------------------
    # 4. Add background music
    # ---------------------------------------------

    print("\n[4/7] Adding background music...")

    final_audio_path = create_background_audio(
        voice_path=str(voice_path),
        output_path=str(mixed_audio_path),
        music_dir=str(MUSIC_DIR),
        music_volume=0.20,
    )

    final_audio_path = Path(final_audio_path or voice_path)

    if not final_audio_path.exists():
        raise RuntimeError(
            f"Final audio file not found: {final_audio_path}"
        )

    print("Final audio:", final_audio_path)

    # ---------------------------------------------
    # 5. Generate scenes based on duration
    # ---------------------------------------------

    print("\n[5/7] Planning scenes...")

    scene_counts = (
        {10: 2, 15: 3, 25: 5}
        if visual_mode == "gemini_video"
        else {10: 3, 15: 4, 25: 6}
    )

    number_of_scenes = scene_counts[duration]

    scenes = generate_scenes(
        topic=topic,
        script=script,
        number_of_scenes=number_of_scenes,
    )

    if not scenes:
        raise RuntimeError("Scene generation returned no scenes.")

    print("\nSCENES:")

    for scene in scenes:
        print(
            f"\nScene {scene['scene_number']}: "
            f"{scene['visual_prompt']}"
        )

    # ---------------------------------------------
    # 6. Generate scene images or AI motion clips
    # ---------------------------------------------

    image_paths = []
    video_paths = []
    video_durations = []

    if visual_mode == "gemini_video":
        print("\n[6/7] Generating Gemini video clips...")
        for scene in scenes:
            clip_path = OUTPUT_DIR / f"{job_id}_scene_{scene['scene_number']}.mp4"
            generate_scene_video_clip(
                scene_prompt=scene["visual_prompt"],
                output_path=str(clip_path),
            )
            video_paths.append(str(clip_path))
            video_durations.append(5)
    else:
        print("\n[6/7] Generating scene images...")
        for scene in scenes:
            image_path = IMAGE_DIR / f"{job_id}_scene_{scene['scene_number']}.png"
            generate_scene_image(
                scene_prompt=scene["visual_prompt"],
                output_path=str(image_path),
            )
            if not image_path.exists() or image_path.stat().st_size == 0:
                raise RuntimeError(f"Scene image generation failed: {image_path}")
            image_paths.append(str(image_path))

    # ---------------------------------------------
    # 7. Create final video
    # ---------------------------------------------

    print("\n[7/7] Creating final video...")

    create_video(
        audio_path=str(final_audio_path),
        output_path=str(video_path),
        image_paths=image_paths,
        duration=duration,
        video_paths=video_paths,
        video_durations=video_durations,
    )

    if not video_path.exists() or video_path.stat().st_size == 0:
        raise RuntimeError(
            f"Video generation failed. File not found: {video_path}"
        )

    for clip_path in video_paths:
        Path(clip_path).unlink(missing_ok=True)

    print("\n================================")
    print("SHORT CREATED SUCCESSFULLY")
    print("================================")

    return {
        "job_id": job_id,
        "topic": topic,
        "language": language,
        "duration": duration,
        "voice_preset": voice_preset,
        "visual_mode": visual_mode,
        "script": script,
        "scenes": scenes,

        "video_url": f"/content/output/{job_id}.mp4",
        "video_path": str(video_path),

        "audio_url": f"/content/audio/{job_id}.mp3",

        "mixed_audio_url": (
            f"/content/audio/{job_id}_mixed.mp3"
            if final_audio_path == mixed_audio_path
            else f"/content/audio/{job_id}.mp3"
        ),

        "title": metadata["title"],
        "description": metadata["description"],
        "hashtags": metadata["hashtags"],
        "tags": metadata["tags"],
        "metadata": metadata,
    }
