"""Connect chunked audio transcription directly to Markdown note generation."""

import json
import os
import queue
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from typing import Callable, Optional

try:
    from .audio_to_text import (
        RECORDING_CONFIG,
        TRANSCRIPTION_CONFIG,
        run_live_transcription,
        run_uploaded_transcription,
    )
    from .logging_config import LOGGER
    from .markdown_note_builder import (
        MODEL as NOTE_BUILDER_MODEL,
        append_markdown,
        create_client as create_markdown_client,
        generate_markdown_chunk,
        resolve_educational_images,
    )
except ImportError:
    from audio_to_text import (
        RECORDING_CONFIG,
        TRANSCRIPTION_CONFIG,
        run_live_transcription,
        run_uploaded_transcription,
    )
    from logging_config import LOGGER
    from markdown_note_builder import (
        MODEL as NOTE_BUILDER_MODEL,
        append_markdown,
        create_client as create_markdown_client,
        generate_markdown_chunk,
        resolve_educational_images,
    )


BACKEND_DIR = os.path.dirname(os.path.abspath(__file__))
PROJECT_ROOT = os.path.dirname(BACKEND_DIR)
CONTEXT_FILE = os.path.join(PROJECT_ROOT, "context.json")
RECENT_NOTES_CHARS = 4000


def build_context_json_file(context_document, output_path=CONTEXT_FILE):
    output_path = os.path.abspath(output_path)
    output_directory = os.path.dirname(output_path)
    os.makedirs(output_directory, exist_ok=True)
    file_descriptor, temporary_path = tempfile.mkstemp(
        prefix=".lecture-",
        suffix=".tmp",
        dir=output_directory,
    )
    try:
        with os.fdopen(file_descriptor, "w", encoding="utf-8") as context_file:
            json.dump(context_document, context_file, indent=2, ensure_ascii=False)
            context_file.write("\n")

        for attempt in range(5):
            try:
                os.replace(temporary_path, output_path)
                break
            except PermissionError:
                if attempt == 4:
                    raise
                time.sleep(0.1 * (2**attempt))
    finally:
        if os.path.exists(temporary_path):
            try:
                os.unlink(temporary_path)
            except PermissionError as error:
                LOGGER.warning(
                    "Could not remove temporary lecture context file %s (%s)",
                    temporary_path,
                    type(error).__name__,
                )


def _report_progress(on_progress, component, **details):
    if on_progress is not None:
        on_progress({"component": component, **details})


def _report_note_progress(on_progress, state, **details):
    _report_progress(
        on_progress,
        "note_building_agent",
        state=state,
        **details,
    )


def _save_chunk(context_document, context_lock, context_path):
    with context_lock:
        build_context_json_file(context_document, context_path)


def _update_chunk_record(
    context_document,
    context_lock,
    context_path,
    record,
    **updates,
):
    with context_lock:
        record.update(updates)
        build_context_json_file(context_document, context_path)


def _recent_note_context(notes_path, notes_lock, title):
    with notes_lock:
        with open(notes_path, "r", encoding="utf-8") as note_file:
            recent_notes = note_file.read()[-RECENT_NOTES_CHARS:]
    return {
        "lecture_title": title or "",
        "recent_notes": recent_notes,
    }


def markdown_worker(
    note_queue,
    notes_path,
    notes_lock,
    context_document,
    context_lock,
    context_path,
    title=None,
    on_progress=None,
    ready_event=None,
    session_id=None,
):
    client = create_markdown_client()
    _report_progress(
        on_progress,
        "service",
        service="note_building_agent",
        state="checking",
        message="Note Builder credentials are configured; availability is checked on its first request.",
    )
    _report_note_progress(
        on_progress,
        "ready",
        message="Note Builder is ready for transcript chunks.",
        notes_revision=0,
        queue_depth=note_queue.qsize(),
    )
    if ready_event is not None:
        ready_event.set()
    try:
        _markdown_worker_loop(
            note_queue,
            notes_path,
            notes_lock,
            context_document,
            context_lock,
            context_path,
            title,
            client,
            on_progress,
            session_id,
        )
    finally:
        client.close()


def _markdown_worker_loop(
    note_queue,
    notes_path,
    notes_lock,
    context_document,
    context_lock,
    context_path,
    title,
    client,
    on_progress,
    session_id,
):
    notes_revision = 0
    while True:
        record = note_queue.get()
        try:
            if record is None:
                _report_note_progress(
                    on_progress,
                    "stopped",
                    message="Note Builder stopped.",
                    queue_depth=note_queue.qsize(),
                )
                return

            chunk_id = record["chunk_id"]
            transcript = record.get("transcript", "")
            if not isinstance(transcript, str) or not transcript.strip():
                state = "no_change"
                message = f"Chunk {chunk_id} skipped: no speech was recognized."
                _update_chunk_record(
                    context_document,
                    context_lock,
                    context_path,
                    record,
                    status="empty_transcript",
                    note_status="skipped",
                )
            else:
                _update_chunk_record(
                    context_document,
                    context_lock,
                    context_path,
                    record,
                    status="processing",
                    note_status="processing",
                )
                _report_note_progress(
                    on_progress,
                    "processing",
                    chunk_id=chunk_id,
                    message=f"Note Builder is working from transcript chunk {chunk_id}.",
                    queue_depth=note_queue.qsize(),
                )
                _report_progress(
                    on_progress,
                    "stage",
                    stage="building_notes",
                    message=f"Building Markdown notes from transcript chunk {chunk_id}.",
                )
                try:
                    fragment = generate_markdown_chunk(
                        record,
                        _recent_note_context(notes_path, notes_lock, title),
                        client,
                    )
                    _report_progress(
                        on_progress,
                        "service",
                        service="note_building_agent",
                        state="online",
                        chunk_id=chunk_id,
                        message="Note Builder received a response from the AI service.",
                    )
                    if fragment is None:
                        state = "no_change"
                        message = f"Chunk {chunk_id} had no new note-worthy content."
                    else:
                        def report_image_status(image_state, image_message):
                            _report_progress(
                                on_progress,
                                "service",
                                service="pixabay",
                                state=image_state,
                                chunk_id=chunk_id,
                                message=image_message,
                            )
                            if image_state == "checking":
                                _report_progress(
                                    on_progress,
                                    "stage",
                                    stage="image_search",
                                    message=image_message,
                                )

                        fragment = resolve_educational_images(
                            fragment,
                            image_directory=os.path.join(
                                PROJECT_ROOT,
                                "recordings",
                                "lecture_assets",
                                session_id,
                            ),
                            image_url_prefix=(
                                f"/api/lectures/{session_id}/images"
                            ),
                            on_status=report_image_status,
                        )
                        _report_progress(
                            on_progress,
                            "stage",
                            stage="saving_notes",
                            message=f"Saving Markdown output for chunk {chunk_id}.",
                        )
                        append_markdown(notes_path, fragment, notes_lock)
                        notes_revision += 1
                        state = "updated"
                        message = f"Markdown notes updated from chunk {chunk_id}."
                except Exception as error:
                    state = "error"
                    message = (
                        f"Chunk {chunk_id}: Note Builder failed "
                        f"({type(error).__name__}): {error}; notes unchanged"
                    )
                    LOGGER.exception(
                        "Note Builder failed (chunk_id=%s)",
                        chunk_id,
                    )
                    _report_progress(
                        on_progress,
                        "service",
                        service="note_building_agent",
                        state="error",
                        chunk_id=chunk_id,
                        message=message,
                    )
                with context_lock:
                    record["status"] = (
                        "note_error"
                        if state == "error"
                        else "needs_review"
                        if record.get("transcription_quality", {}).get(
                            "review_recommended"
                        )
                        else "processed"
                    )
                    record["note_status"] = "error" if state == "error" else state
                    if state == "error":
                        record["error"] = message
                    else:
                        record.pop("error", None)
                    build_context_json_file(context_document, context_path)

            LOGGER.info(
                "Note processing completed for chunk_id=%s with state=%s",
                chunk_id,
                state,
            )
            _report_note_progress(
                on_progress,
                state,
                chunk_id=chunk_id,
                message=message,
                notes_revision=notes_revision,
                queue_depth=note_queue.qsize(),
            )
            if on_progress is not None and not note_queue.qsize():
                _report_progress(
                    on_progress,
                    "stage",
                    stage="listening",
                    message=(
                        f"Chunk {chunk_id} finished note processing. "
                        "Listening for the next audio chunk."
                    ),
                )
        finally:
            note_queue.task_done()


def run_pipeline(
    stop_event: Optional[threading.Event] = None,
    session_id: Optional[str] = None,
    notes_path: Optional[str] = None,
    notes_lock=None,
    on_status: Optional[Callable[[str], None]] = None,
    on_progress: Optional[Callable[[dict], None]] = None,
    title: Optional[str] = None,
    uploaded_audio_path: Optional[str] = None,
    pause_event: Optional[threading.Event] = None,
):
    if stop_event is None:
        stop_event = threading.Event()
    session_id = session_id or datetime.now().strftime("%Y%m%d_%H%M%S_%f")
    if notes_path is None:
        notes_path = os.path.join(
            PROJECT_ROOT,
            "notes",
            f"lecture_{session_id}.md",
        )
    os.makedirs(os.path.dirname(os.path.abspath(notes_path)), exist_ok=True)
    if not os.path.isfile(notes_path):
        with open(notes_path, "w", encoding="utf-8", newline="\n") as note_file:
            note_file.write("# Lecture Notes\n")
    if notes_lock is None:
        notes_lock = threading.RLock()

    context_path = os.path.join(
        PROJECT_ROOT,
        "lectures",
        f"lecture_{session_id}.json",
    )
    context_document = {
        "schema_version": 3,
        "title": title or "",
        "source_type": "upload" if uploaded_audio_path else "live",
        "session_started_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "recording_config": RECORDING_CONFIG,
        "transcription_config": TRANSCRIPTION_CONFIG,
        "note_generation_config": {"model": NOTE_BUILDER_MODEL},
        "status_legend": {
            "queued": "Transcript chunk is saved and waiting for the Note Builder.",
            "processing": "The Note Builder is generating notes from the transcript.",
            "processed": "The Note Builder finished processing the transcript.",
            "needs_review": "Transcription quality flags recommend a human review.",
            "note_error": "The Note Builder failed; the transcript is preserved.",
            "empty_transcript": "No transcript text was recognized.",
        },
        "note_status_legend": {
            "queued": "Waiting for Note Builder processing.",
            "processing": "The Note Builder is processing this transcript.",
            "updated": "New Markdown notes were added.",
            "no_change": "No new note-worthy information was returned.",
            "skipped": "No transcript text was recognized.",
            "error": "The Note Builder failed; the transcript is preserved.",
        },
        "chunks": [],
    }
    context_lock = threading.RLock()
    _save_chunk(context_document, context_lock, context_path)

    _report_progress(
        on_progress,
        "stage",
        stage="loading_services",
        message="Preparing transcription and the direct Note Builder pipeline.",
    )
    for service, state, message in (
        (
            "faster_whisper",
            "starting",
            "Loading the Faster-Whisper base model on CPU.",
        ),
        (
            "note_building_agent",
            "starting",
            "Starting the Markdown Note Builder.",
        ),
    ):
        _report_progress(
            on_progress,
            "service",
            service=service,
            state=state,
            message=message,
        )
    if uploaded_audio_path:
        _report_progress(
            on_progress,
            "service",
            service="audio_decoder",
            state="starting",
            message="Preparing the local decoder for the uploaded recording.",
        )
    else:
        _report_progress(
            on_progress,
            "service",
            service="microphone",
            state="starting",
            message="Waiting for the microphone input stream to open.",
        )

    note_queue = queue.Queue(maxsize=8)
    with ThreadPoolExecutor(max_workers=1) as executor:
        note_builder_ready = threading.Event()
        note_worker_future = executor.submit(
            markdown_worker,
            note_queue,
            notes_path,
            notes_lock,
            context_document,
            context_lock,
            context_path,
            title,
            on_progress,
            note_builder_ready,
            session_id=session_id,
        )
        while not note_builder_ready.wait(0.1):
            if note_worker_future.done():
                note_worker_future.result()

        def submit_chunk(chunk):
            if note_worker_future.done():
                note_worker_future.result()
                raise RuntimeError("Note Builder stopped unexpectedly.")
            record = dict(chunk)
            has_transcript = isinstance(record.get("transcript"), str) and bool(
                record["transcript"].strip()
            )
            record["status"] = "queued" if has_transcript else "empty_transcript"
            record["note_status"] = "queued" if has_transcript else "skipped"
            with context_lock:
                context_document["chunks"].append(record)
                build_context_json_file(context_document, context_path)
            _report_note_progress(
                on_progress,
                "queued",
                chunk_id=record.get("chunk_id"),
                message=(
                    f"Transcript chunk {record.get('chunk_id')} queued for "
                    "direct Note Builder processing."
                ),
                queue_depth=note_queue.qsize() + 1,
            )
            note_queue.put(record)

        def audio_capture_started():
            if on_status is not None:
                on_status("listening")
            _report_progress(
                on_progress,
                "service",
                service="microphone",
                state="online",
                message="Microphone input stream is open and capturing audio.",
            )
            _report_progress(
                on_progress,
                "stage",
                stage="listening",
                message=(
                    "Listening for speech. The first transcript and notes appear "
                    "after an audio chunk is captured and transcribed."
                ),
            )

        try:
            if uploaded_audio_path:
                if on_status is not None:
                    on_status("processing")
                _report_progress(
                    on_progress,
                    "stage",
                    stage="loading_transcription_model",
                    message="Loading Faster-Whisper before decoding the uploaded audio.",
                )
                run_uploaded_transcription(
                    uploaded_audio_path,
                    session_id,
                    on_transcript=submit_chunk,
                    stop_event=stop_event,
                    pause_event=pause_event,
                    on_progress=on_progress,
                )
            else:
                run_live_transcription(
                    on_transcript=submit_chunk,
                    stop_event=stop_event,
                    on_started=audio_capture_started,
                    session_id=session_id,
                    pause_event=pause_event,
                    on_progress=on_progress,
                )
        finally:
            if not note_worker_future.done():
                note_queue.put(None)
            note_worker_future.result()

    with context_lock:
        context_document["status"] = "completed"
        build_context_json_file(context_document, context_path)


def main():
    run_pipeline()


if __name__ == "__main__":
    main()
