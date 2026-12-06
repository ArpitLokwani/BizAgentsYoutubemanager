import sqlite3
import threading
import time
import uuid
from datetime import datetime, timedelta
from pathlib import Path

from backend.agent import create_short

from services.youtube_service import (
    is_youtube_connected,
    upload_video,
)


# ============================================================
# CONFIG
# ============================================================

BASE_DIR = Path(__file__).resolve().parent.parent

DATA_DIR = BASE_DIR / "data"
DATA_DIR.mkdir(parents=True, exist_ok=True)

CONTENT_DIR = BASE_DIR / "content"

DB_FILE = DATA_DIR / "scheduler.db"


# ============================================================
# SCHEDULER STATE
# ============================================================

_scheduler_thread = None
_scheduler_running = False

_scheduler_lock = threading.Lock()


# ============================================================
# DATABASE
# ============================================================

def get_connection():
    connection = sqlite3.connect(
        str(DB_FILE),
        check_same_thread=False,
    )

    connection.row_factory = sqlite3.Row

    return connection


def init_database():

    connection = get_connection()

    cursor = connection.cursor()

    cursor.execute(
        """
        CREATE TABLE IF NOT EXISTS scheduled_jobs (
            id TEXT PRIMARY KEY,

            topic TEXT NOT NULL,

            language TEXT NOT NULL,

            duration INTEGER NOT NULL,

            schedule_type TEXT NOT NULL,

            scheduled_at TEXT NOT NULL,

            status TEXT NOT NULL DEFAULT 'SCHEDULED',

            video_url TEXT,

            youtube_video_id TEXT,

            youtube_url TEXT,

            error TEXT,

            created_at TEXT NOT NULL,

            updated_at TEXT NOT NULL
        )
        """
    )

    connection.commit()
    connection.close()

    print(
        f"Scheduler database ready: {DB_FILE}"
    )


# ============================================================
# CREATE JOB
# ============================================================

def create_scheduled_job(
    topic: str,
    language: str,
    duration: int,
    schedule_type: str,
    scheduled_at: str,
):

    init_database()

    job_id = uuid.uuid4().hex[:8]

    now = datetime.now().isoformat(
        timespec="seconds"
    )

    connection = get_connection()

    cursor = connection.cursor()

    cursor.execute(
        """
        INSERT INTO scheduled_jobs (
            id,
            topic,
            language,
            duration,
            schedule_type,
            scheduled_at,
            status,
            video_url,
            youtube_video_id,
            youtube_url,
            error,
            created_at,
            updated_at
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            job_id,
            topic,
            language,
            duration,
            schedule_type,
            scheduled_at,
            "SCHEDULED",
            None,
            None,
            None,
            None,
            now,
            now,
        ),
    )

    connection.commit()

    connection.close()

    return get_job(job_id)


# ============================================================
# GET JOB
# ============================================================

def get_job(job_id: str):

    init_database()

    connection = get_connection()

    cursor = connection.cursor()

    cursor.execute(
        """
        SELECT *
        FROM scheduled_jobs
        WHERE id = ?
        """,
        (job_id,),
    )

    row = cursor.fetchone()

    connection.close()

    if not row:
        return None

    return dict(row)


# ============================================================
# GET ALL JOBS
# ============================================================

def get_jobs():

    init_database()

    connection = get_connection()

    cursor = connection.cursor()

    cursor.execute(
        """
        SELECT *
        FROM scheduled_jobs
        ORDER BY scheduled_at ASC
        """
    )

    rows = cursor.fetchall()

    connection.close()

    return [
        dict(row)
        for row in rows
    ]


# ============================================================
# DELETE JOB
# ============================================================

def delete_job(job_id: str):

    init_database()

    connection = get_connection()

    cursor = connection.cursor()

    cursor.execute(
        """
        DELETE FROM scheduled_jobs
        WHERE id = ?
        """,
        (job_id,),
    )

    deleted = cursor.rowcount > 0

    connection.commit()

    connection.close()

    return deleted


# ============================================================
# UPDATE JOB
# ============================================================

def update_job(
    job_id: str,
    **fields,
):

    if not fields:
        return

    fields["updated_at"] = datetime.now().isoformat(
        timespec="seconds"
    )

    set_clause = ", ".join(
        f"{key} = ?"
        for key in fields.keys()
    )

    values = list(fields.values())

    values.append(job_id)

    connection = get_connection()

    cursor = connection.cursor()

    cursor.execute(
        f"""
        UPDATE scheduled_jobs
        SET {set_clause}
        WHERE id = ?
        """,
        values,
    )

    connection.commit()

    connection.close()


# ============================================================
# PROCESS JOB
# ============================================================

def process_job(job_id: str):

    job = get_job(job_id)

    if not job:

        print(
            f"[Scheduler] Job {job_id} not found."
        )

        return

    current_status = job["status"]

    if current_status not in (
        "SCHEDULED",
        "FAILED",
    ):

        print(
            f"[Scheduler] Job {job_id} already processing."
        )

        return

    print("================================================")
    print(
        f"[Scheduler] Processing job: {job_id}"
    )
    print(
        f"[Scheduler] Topic: {job['topic']}"
    )
    print("================================================")

    # --------------------------------------------------------
    # GENERATING
    # --------------------------------------------------------

    update_job(
        job_id,
        status="GENERATING",
        error=None,
    )

    try:

        print(
            f"[Scheduler] Generating short for: "
            f"{job['topic']}"
        )

        result = create_short(
            topic=job["topic"],
            language=job["language"],
            duration=job["duration"],
        )

        video_url = result.get(
            "video_url"
        )

        if not video_url:

            raise RuntimeError(
                "Short generation completed but no video_url was returned."
            )

        print(
            f"[Scheduler] Video generated: "
            f"{video_url}"
        )

        # ----------------------------------------------------
        # CHECK YOUTUBE
        # ----------------------------------------------------

        if not is_youtube_connected():

            raise RuntimeError(
                "YouTube is not connected. "
                "Connect YouTube before the scheduled time."
            )

        # ----------------------------------------------------
        # CONVERT VIDEO URL TO FILE
        # ----------------------------------------------------

        if not video_url.startswith(
            "/content/"
        ):

            raise RuntimeError(
                f"Invalid generated video URL: {video_url}"
            )

        relative_path = video_url.replace(
            "/content/",
            "",
            1,
        )

        video_path = (
            CONTENT_DIR / relative_path
        )

        # ----------------------------------------------------
        # SECURITY CHECK
        # ----------------------------------------------------

        try:

            video_path.resolve().relative_to(
                CONTENT_DIR.resolve()
            )

        except ValueError:

            raise RuntimeError(
                "Generated video path is outside content directory."
            )

        # ----------------------------------------------------
        # CHECK VIDEO
        # ----------------------------------------------------

        if not video_path.exists():

            raise RuntimeError(
                f"Generated video file does not exist: "
                f"{video_path}"
            )

        # ----------------------------------------------------
        # PUBLISHING
        # ----------------------------------------------------

        update_job(
            job_id,
            status="PUBLISHING",
            video_url=video_url,
        )

        print(
            "[Scheduler] Uploading to YouTube..."
        )

        title = job["topic"].strip()

        if not title.lower().endswith(
            "#shorts"
        ):

            title = f"{title} #Shorts"

        description = (
            f"{job['topic']}\n\n"
            ""
        )

        # ----------------------------------------------------
        # ALWAYS PUBLIC
        # ----------------------------------------------------

        upload_result = upload_video(
            video_path=str(
                video_path
            ),
            title=title,
            description=description,
            privacy_status="public",
            tags=[
                "Shorts",
                "YouTube Shorts",
                "BizAgents",
            ],
        )

        youtube_video_id = upload_result.get(
            "video_id"
        )

        youtube_url = upload_result.get(
            "youtube_url"
        )

        # ----------------------------------------------------
        # SUCCESS
        # ----------------------------------------------------

        update_job(
            job_id,
            status="PUBLISHED",
            video_url=video_url,
            youtube_video_id=youtube_video_id,
            youtube_url=youtube_url,
            error=None,
        )

        print("================================================")
        print(
            f"[Scheduler] Job {job_id} published successfully."
        )
        print(
            f"[Scheduler] YouTube URL: {youtube_url}"
        )
        print("================================================")

    except Exception as e:

        error_message = (
            f"{type(e).__name__}: {str(e)}"
        )

        print("================================================")
        print(
            f"[Scheduler] Job {job_id} FAILED"
        )
        print(
            f"[Scheduler] Error: {error_message}"
        )
        print("================================================")

        update_job(
            job_id,
            status="FAILED",
            error=error_message,
        )


# ============================================================
# FIND DUE JOBS
# ============================================================

def get_due_jobs():

    init_database()

    connection = get_connection()

    cursor = connection.cursor()

    now = datetime.now().isoformat(
        timespec="seconds"
    )

    cursor.execute(
        """
        SELECT *
        FROM scheduled_jobs
        WHERE status = 'SCHEDULED'
        AND scheduled_at <= ?
        ORDER BY scheduled_at ASC
        """,
        (now,),
    )

    rows = cursor.fetchall()

    connection.close()

    return [
        dict(row)
        for row in rows
    ]


# ============================================================
# SCHEDULER LOOP
# ============================================================

def scheduler_loop():

    global _scheduler_running

    print(
        "[Scheduler] Scheduler loop started."
    )

    while _scheduler_running:

        try:

            due_jobs = get_due_jobs()

            for job in due_jobs:

                job_id = job["id"]

                # ------------------------------------------------
                # Claim the job atomically.
                #
                # This prevents the same job from being picked
                # multiple times by scheduler cycles.
                # ------------------------------------------------

                connection = get_connection()

                cursor = connection.cursor()

                cursor.execute(
                    """
                    UPDATE scheduled_jobs
                    SET
                        status = 'GENERATING',
                        updated_at = ?
                    WHERE
                        id = ?
                        AND status = 'SCHEDULED'
                    """,
                    (
                        datetime.now().isoformat(
                            timespec="seconds"
                        ),
                        job_id,
                    ),
                )

                claimed = (
                    cursor.rowcount == 1
                )

                connection.commit()

                connection.close()

                if not claimed:

                    continue

                # ------------------------------------------------
                # Worker thread
                # ------------------------------------------------

                worker = threading.Thread(
                    target=process_claimed_job,
                    args=(job_id,),
                    daemon=True,
                )

                worker.start()

        except Exception as e:

            print(
                "[Scheduler] Loop error:"
            )

            print(
                repr(e)
            )

        # --------------------------------------------------------
        # Check every 5 seconds
        # --------------------------------------------------------

        time.sleep(5)

    print(
        "[Scheduler] Scheduler loop stopped."
    )


# ============================================================
# PROCESS CLAIMED JOB
# ============================================================

def process_claimed_job(job_id: str):

    job = get_job(job_id)

    if not job:
        return

    # --------------------------------------------------------
    # The scheduler already claimed the job by setting
    # status = GENERATING.
    #
    # process_job() normally accepts SCHEDULED/FAILED, so
    # directly execute the generation/publishing logic here.
    # --------------------------------------------------------

    try:

        print("================================================")
        print(
            f"[Scheduler] Processing claimed job: {job_id}"
        )
        print("================================================")

        # ----------------------------------------------------
        # GENERATE
        # ----------------------------------------------------

        print(
            f"[Scheduler] Generating: {job['topic']}"
        )

        result = create_short(
            topic=job["topic"],
            language=job["language"],
            duration=job["duration"],
        )

        video_url = result.get(
            "video_url"
        )

        if not video_url:

            raise RuntimeError(
                "Short generation completed but no video_url was returned."
            )

        # ----------------------------------------------------
        # YOUTUBE CONNECTION
        # ----------------------------------------------------

        if not is_youtube_connected():

            raise RuntimeError(
                "YouTube is not connected."
            )

        # ----------------------------------------------------
        # VIDEO PATH
        # ----------------------------------------------------

        if not video_url.startswith(
            "/content/"
        ):

            raise RuntimeError(
                f"Invalid video URL: {video_url}"
            )

        relative_path = video_url.replace(
            "/content/",
            "",
            1,
        )

        video_path = (
            CONTENT_DIR / relative_path
        )

        try:

            video_path.resolve().relative_to(
                CONTENT_DIR.resolve()
            )

        except ValueError:

            raise RuntimeError(
                "Invalid video path."
            )

        if not video_path.exists():

            raise RuntimeError(
                f"Video file not found: {video_path}"
            )

        # ----------------------------------------------------
        # PUBLISH
        # ----------------------------------------------------

        update_job(
            job_id,
            status="PUBLISHING",
            video_url=video_url,
        )

        print(
            "[Scheduler] Publishing publicly to YouTube..."
        )

        title = job["topic"].strip()

        if not title.lower().endswith(
            "#shorts"
        ):

            title = f"{title} #Shorts"

        description = (
            f"{job['topic']}\n\n"
            ""
        )

        upload_result = upload_video(
            video_path=str(
                video_path
            ),
            title=title,
            description=description,
            privacy_status="public",
            tags=[
                "Shorts",
                "YouTube Shorts",
                "BizAgents",
            ],
        )

        youtube_video_id = upload_result.get(
            "video_id"
        )

        youtube_url = upload_result.get(
            "youtube_url"
        )

        # ----------------------------------------------------
        # SUCCESS
        # ----------------------------------------------------

        update_job(
            job_id,
            status="PUBLISHED",
            video_url=video_url,
            youtube_video_id=youtube_video_id,
            youtube_url=youtube_url,
            error=None,
        )

        print("================================================")
        print(
            f"[Scheduler] SUCCESS: {job_id}"
        )
        print(
            f"[Scheduler] Published: {youtube_url}"
        )
        print("================================================")

    except Exception as e:

        error_message = (
            f"{type(e).__name__}: {str(e)}"
        )

        print("================================================")
        print(
            f"[Scheduler] FAILED: {job_id}"
        )
        print(
            f"[Scheduler] Error: {error_message}"
        )
        print("================================================")

        update_job(
            job_id,
            status="FAILED",
            error=error_message,
        )


# ============================================================
# START SCHEDULER
# ============================================================

def start_scheduler():

    global _scheduler_thread
    global _scheduler_running

    with _scheduler_lock:

        if _scheduler_running:

            print(
                "[Scheduler] Already running."
            )

            return

        init_database()

        _scheduler_running = True

        _scheduler_thread = threading.Thread(
            target=scheduler_loop,
            daemon=True,
        )

        _scheduler_thread.start()

        print(
            "[Scheduler] Started successfully."
        )


# ============================================================
# STOP SCHEDULER
# ============================================================

def stop_scheduler():

    global _scheduler_running
    global _scheduler_thread

    with _scheduler_lock:

        if not _scheduler_running:

            return

        _scheduler_running = False

        if _scheduler_thread:

            _scheduler_thread.join(
                timeout=2
            )

        _scheduler_thread = None

        print(
            "[Scheduler] Stopped."
        )


# ============================================================
# INITIALIZE DATABASE
# ============================================================

init_database()