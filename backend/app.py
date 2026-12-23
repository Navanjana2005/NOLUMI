"""Local Flask API for live lecture recording and Markdown notes."""

import copy
import importlib.util
import json
import os
import re
import shutil
import sys
import threading
from datetime import datetime
from werkzeug.utils import secure_filename

from flask import Flask, jsonify, request, send_from_directory

try:
    from .document_store import (
        DocumentConflictError,
        DocumentNotFoundError,
        DocumentStore,
        DocumentStoreError,
        DocumentValidationError,
    )
    from .image_search_agent import ImageSearchError, search_images
    from .logging_config import LOGGER
    from .markdown_note_builder import answer_lecture_question
except ImportError:
    from document_store import (
        DocumentConflictError,
        DocumentNotFoundError,
        DocumentStore,
        DocumentStoreError,
        DocumentValidationError,
    )
    from image_search_agent import ImageSearchError, search_images
    from logging_config import LOGGER
    from markdown_note_builder import answer_lecture_question


BACKEND_DIR = os.path.dirname(os.path.abspath(__file__))
PROJECT_ROOT = os.path.dirname(BACKEND_DIR)
LECTURES_DIR = os.path.join(PROJECT_ROOT, "lectures")
LECTURE_NOTES_DIR = os.path.join(PROJECT_ROOT, "notes")
DOCUMENTS_DIR = os.path.join(PROJECT_ROOT, "documents")
RECORDINGS_DIR = os.path.join(PROJECT_ROOT, "recordings")
UPLOADS_DIR = os.path.join(RECORDINGS_DIR, "uploads")
SETTINGS_FILE = os.path.join(PROJECT_ROOT, "settings.json")
FRONTEND_DIR = os.path.join(PROJECT_ROOT, "frontend")
DIST_DIR = os.path.join(FRONTEND_DIR, "dist")
NOTE_FILENAME_PATTERN = re.compile(r"^lecture_[A-Za-z0-9_-]+\.md$")
SESSION_ID_PATTERN = re.compile(r"^[A-Za-z0-9_-]+$")
CHUNK_AUDIO_FILENAME_PATTERN = re.compile(
    r"^chunk_\d+_[A-Za-z0-9_-]+(?:_partial)?\.wav$"
)
ALLOWED_AUDIO_EXTENSIONS = {
    ".aac",
    ".flac",
    ".m4a",
    ".mp3",
    ".ogg",
    ".wav",
    ".webm",
}
LECTURE_PIPELINE_PATH = os.path.join(
    BACKEND_DIR,
    "lecture_pipeline.py",
)

app = Flask(__name__, static_folder=None)
LOGGER.info("NOLUMI backend initialized; rotating diagnostics are enabled.")
app.config["MAX_CONTENT_LENGTH"] = 512 * 1024 * 1024
DOCUMENT_STORE = DocumentStore(DOCUMENTS_DIR)
_pipeline_lock = threading.Lock()
_notes_file_lock = threading.RLock()
_settings_lock = threading.RLock()
_pipeline_state = {
    "status": "idle",
    "session_id": None,
    "title": None,
    "notes_file": None,
    "notes_revision": 0,
    "error": None,
    "stage": {
        "id": "idle",
        "message": "Ready to start a lecture.",
        "updated_at": None,
    },
    "services": {},
    "issues": [],
    "note_agent": {
        "state": "offline",
        "current_chunk_id": None,
        "last_chunk_id": None,
        "last_output": "Not started.",
        "recent_outputs": [],
        "queue_depth": 0,
        "completed_chunks": 0,
        "updated_chunks": 0,
    },
}
_pipeline_stop_event = None
_pipeline_pause_event = None
_pipeline_resume_status = None
_pipeline_thread = None


def _initial_services(source_type="live"):
    return {
        "microphone": {
            "state": "starting" if source_type == "live" else "not_required",
            "message": "Waiting for the audio input stream to open."
            if source_type == "live"
            else "Not used for uploaded audio.",
        },
        "audio_decoder": {
            "state": "not_required" if source_type == "live" else "starting",
            "message": "Not used for live microphone capture."
            if source_type == "live"
            else "Waiting for the uploaded audio decoder.",
        },
        "faster_whisper": {
            "state": "starting",
            "message": "Loading the local transcription model.",
        },
        "note_building_agent": {
            "state": "starting",
            "message": "Starting the Markdown Note Builder.",
        },
        "pixabay": {
            "state": "idle",
            "message": "Used only when a generated note requests an educational image.",
        },
    }


def _initial_stage(source_type="live"):
    return {
        "id": "starting",
        "message": (
            "Starting microphone, transcription, and AI services."
            if source_type == "live"
            else "Starting audio decoding, transcription, and AI services."
        ),
        "updated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
    }


def _error(message: str, status: int, code: str):
    return jsonify({"error": {"code": code, "message": message}}), status


def _load_lecture_pipeline():
    module_name = "backend._lecture_pipeline"
    loaded_module = sys.modules.get(module_name)
    if loaded_module is not None:
        return loaded_module

    spec = importlib.util.spec_from_file_location(
        module_name,
        LECTURE_PIPELINE_PATH,
    )
    if spec is None or spec.loader is None:
        raise RuntimeError("Could not load the Understanding Engine.")
    module = importlib.util.module_from_spec(spec)
    sys.modules[module_name] = module
    try:
        spec.loader.exec_module(module)
    except Exception:
        sys.modules.pop(module_name, None)
        raise
    return module


def _set_pipeline_status(status, error=None):
    with _pipeline_lock:
        if status == "listening" and _pipeline_state["status"] == "stopping":
            return
        if (
            status in {"listening", "processing"}
            and _pipeline_pause_event is not None
            and _pipeline_pause_event.is_set()
        ):
            status = "paused"
        _pipeline_state["status"] = status
        _pipeline_state["error"] = error
        if status == "error":
            message = error or "The lecture pipeline stopped unexpectedly."
            _pipeline_state["stage"] = {
                "id": "error",
                "message": message,
                "updated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
            }
            for service in _pipeline_state["services"].values():
                if service.get("state") in {"starting", "checking"}:
                    service.update({"state": "error", "message": message})
            _pipeline_state["issues"].append(
                {
                    "component": "pipeline",
                    "message": message[:1000],
                    "timestamp": datetime.now().astimezone().isoformat(timespec="seconds"),
                }
            )
            _pipeline_state["issues"] = _pipeline_state["issues"][-10:]
        if status == "error":
            _pipeline_state["note_agent"].update(
                {
                    "state": "error",
                    "current_chunk_id": None,
                    "last_output": error or "The pipeline stopped unexpectedly.",
                }
            )
        elif status == "listening":
            _pipeline_state["stage"] = {
                "id": "listening",
                "message": (
                    "Listening for speech. The first transcript appears after an "
                    "audio chunk is captured and transcribed."
                ),
                "updated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
            }
        elif status == "stopped":
            if _pipeline_state["note_agent"]["state"] != "error":
                _pipeline_state["note_agent"]["state"] = "stopped"
            _pipeline_state["stage"] = {
                "id": "stopped",
                "message": "Session ended. All queued transcript chunks have finished processing.",
                "updated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
            }


def _update_pipeline_progress(event):
    if not isinstance(event, dict):
        return
    with _pipeline_lock:
        component = event.get("component")
        message = event.get("message", "")
        if component == "stage":
            _pipeline_state["stage"] = {
                "id": event.get("stage", "processing"),
                "message": message,
                "updated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
            }
            LOGGER.info(
                "Pipeline stage changed: %s (%s)",
                _pipeline_state["stage"]["id"],
                message,
            )
            return
        if component == "service":
            service_name = event.get("service")
            if service_name not in _pipeline_state["services"]:
                return
            service = _pipeline_state["services"][service_name]
            service.update(
                {
                    "state": event.get("state", "unknown"),
                    "message": message,
                    "updated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
                }
            )
            if event.get("state") == "error":
                issue = {
                    "component": service_name,
                    "message": (message or "Service failed without an error message.")[:1000],
                    "timestamp": datetime.now().astimezone().isoformat(timespec="seconds"),
                }
                if type(event.get("chunk_id")) is int:
                    issue["chunk_id"] = event["chunk_id"]
                _pipeline_state["issues"].append(issue)
                _pipeline_state["issues"] = _pipeline_state["issues"][-10:]
            return
        if component != "note_building_agent":
            return

        agent = _pipeline_state["note_agent"]
        state = event.get("state")
        if type(event.get("queue_depth")) is int:
            agent["queue_depth"] = max(0, event["queue_depth"])
        if type(event.get("notes_revision")) is int:
            _pipeline_state["notes_revision"] = event["notes_revision"]
        if state == "ready":
            agent["state"] = "ready"
            agent["last_output"] = message or "Markdown Note Builder is ready."
        elif state == "processing":
            agent["state"] = state
            agent["current_chunk_id"] = event.get("chunk_id")
            agent["last_output"] = message or "Preparing Markdown notes."
        elif state == "queued":
            if agent["state"] != "processing":
                agent["state"] = "queued"
            agent["last_output"] = message or "Waiting for the next Markdown note update."
        elif state == "stopped":
            agent["state"] = state
            agent["current_chunk_id"] = None
        else:
            agent["completed_chunks"] += 1
            agent["current_chunk_id"] = None
            agent["last_chunk_id"] = event.get("chunk_id")
            agent["last_output"] = message or "Chunk processed."
            agent["recent_outputs"].append(
                {
                    "chunk_id": event.get("chunk_id"),
                    "state": state,
                    "message": agent["last_output"],
                }
            )
            agent["recent_outputs"] = agent["recent_outputs"][-10:]
            if state == "updated":
                agent["updated_chunks"] += 1
            agent["state"] = "queued" if agent["queue_depth"] else state
            if state == "error":
                issue = {
                    "component": "note_building_agent",
                    "message": agent["last_output"][:1000],
                    "timestamp": datetime.now().astimezone().isoformat(timespec="seconds"),
                }
                if type(event.get("chunk_id")) is int:
                    issue["chunk_id"] = event["chunk_id"]
                _pipeline_state["issues"].append(issue)
                _pipeline_state["issues"] = _pipeline_state["issues"][-10:]


def _run_lecture_pipeline(
    session_id,
    notes_path,
    stop_event,
    on_status,
    on_progress,
    title=None,
    uploaded_audio_path=None,
    pause_event=None,
):
    pipeline = _load_lecture_pipeline()
    pipeline.run_pipeline(
        stop_event=stop_event,
        session_id=session_id,
        notes_path=notes_path,
        notes_lock=_notes_file_lock,
        on_status=on_status,
        on_progress=on_progress,
        title=title,
        uploaded_audio_path=uploaded_audio_path,
        pause_event=pause_event,
    )


def _persist_pipeline_error(session_id, error_message):
    context_path = _lecture_context_path(session_id)
    if context_path is None:
        return
    try:
        with open(context_path, "r", encoding="utf-8") as context_file:
            context = json.load(context_file)
    except FileNotFoundError:
        LOGGER.warning(
            "Could not persist pipeline error because lecture context is missing "
            "(session_id=%s)",
            session_id,
        )
        return
    except (OSError, json.JSONDecodeError):
        LOGGER.exception(
            "Could not read lecture context to persist pipeline error "
            "(session_id=%s)",
            session_id,
        )
        return
    if not isinstance(context, dict):
        LOGGER.error(
            "Could not persist pipeline error because lecture context is invalid "
            "(session_id=%s)",
            session_id,
        )
        return

    context["status"] = "error"
    context["error"] = error_message[:1000]
    temporary_path = f"{context_path}.{threading.get_ident()}.error.tmp"
    try:
        with open(temporary_path, "w", encoding="utf-8", newline="\n") as context_file:
            json.dump(context, context_file, ensure_ascii=False)
            context_file.write("\n")
        os.replace(temporary_path, context_path)
    except OSError:
        LOGGER.exception(
            "Could not persist pipeline error to lecture context "
            "(session_id=%s)",
            session_id,
        )
    finally:
        if os.path.exists(temporary_path):
            try:
                os.remove(temporary_path)
            except OSError:
                LOGGER.exception(
                    "Could not remove temporary lecture context file "
                    "(session_id=%s)",
                    session_id,
                )


def _pipeline_worker(
    session_id,
    notes_path,
    stop_event,
    title=None,
    uploaded_audio_path=None,
    pause_event=None,
):
    try:
        pipeline_args = (
            session_id,
            notes_path,
            stop_event,
            lambda status: _set_pipeline_status(status),
            _update_pipeline_progress,
        )
        if uploaded_audio_path:
            _run_lecture_pipeline(
                *pipeline_args,
                title=title,
                uploaded_audio_path=uploaded_audio_path,
                pause_event=pause_event,
            )
        elif title:
            _run_lecture_pipeline(
                *pipeline_args,
                title=title,
                pause_event=pause_event,
            )
        else:
            _run_lecture_pipeline(*pipeline_args, pause_event=pause_event)
    except Exception as error:
        LOGGER.exception("Lecture pipeline failed (session_id=%s)", session_id)
        error_message = f"{type(error).__name__}: {error}"
        _persist_pipeline_error(session_id, error_message)
        _set_pipeline_status("error", error_message)
    else:
        _set_pipeline_status("stopped")


def _latest_notes_filename(requested_filename=None):
    if requested_filename is not None:
        if (
            isinstance(requested_filename, str)
            and NOTE_FILENAME_PATTERN.fullmatch(requested_filename)
            and os.path.isfile(os.path.join(LECTURE_NOTES_DIR, requested_filename))
        ):
            return requested_filename
        return None
    with _pipeline_lock:
        active_filename = _pipeline_state["notes_file"]
    if (
        isinstance(active_filename, str)
        and NOTE_FILENAME_PATTERN.fullmatch(active_filename)
        and os.path.isfile(os.path.join(LECTURE_NOTES_DIR, active_filename))
    ):
        return active_filename
    if not os.path.isdir(LECTURE_NOTES_DIR):
        return None
    files = [
        filename
        for filename in os.listdir(LECTURE_NOTES_DIR)
        if NOTE_FILENAME_PATTERN.fullmatch(filename)
    ]
    if not files:
        return None
    return max(
        files,
        key=lambda filename: os.path.getmtime(
            os.path.join(LECTURE_NOTES_DIR, filename)
        ),
    )


def _read_notes_file(filename):
    if not isinstance(filename, str) or not NOTE_FILENAME_PATTERN.fullmatch(filename):
        return None
    path = os.path.join(LECTURE_NOTES_DIR, filename)
    try:
        with _notes_file_lock:
            with open(path, "r", encoding="utf-8") as notes_file:
                markdown = notes_file.read()
    except FileNotFoundError:
        return None
    return markdown


def _lecture_context_path(session_id):
    if not isinstance(session_id, str) or not SESSION_ID_PATTERN.fullmatch(session_id):
        return None
    return os.path.join(LECTURES_DIR, f"lecture_{session_id}.json")


def _lecture_audio_path(audio_file):
    if not isinstance(audio_file, str) or not audio_file:
        return None
    recordings_root = os.path.realpath(RECORDINGS_DIR)
    candidate = audio_file
    if not os.path.isabs(candidate):
        candidate = os.path.join(PROJECT_ROOT, candidate)
    candidate = os.path.realpath(candidate)
    try:
        common_path = os.path.commonpath((recordings_root, candidate))
    except ValueError:
        return None
    if (
        os.path.normcase(common_path) != os.path.normcase(recordings_root)
        or not CHUNK_AUDIO_FILENAME_PATTERN.fullmatch(os.path.basename(candidate))
    ):
        return None
    return candidate


def _read_lecture_context(session_id):
    path = _lecture_context_path(session_id)
    if path is None:
        return None
    try:
        with open(path, "r", encoding="utf-8") as context_file:
            context = json.load(context_file)
    except FileNotFoundError:
        return None
    except json.JSONDecodeError:
        return None
    return context if isinstance(context, dict) else None


def _context_summary(context, filename):
    chunks = context.get("chunks", [])
    if not isinstance(chunks, list):
        chunks = []
    title = context.get("title")
    if not isinstance(title, str):
        title = ""
    session_id = filename[len("lecture_") : -len(".json")]
    notes_filename = f"lecture_{session_id}.md"
    if not isinstance(title, str) or not title.strip():
        markdown = _read_notes_file(notes_filename) or ""
        note_heading = re.search(
            r"(?m)^#{2,4}\s+(.+?)\s*#*\s*$",
            markdown,
        )
        if note_heading:
            title = note_heading.group(1).strip()
    segment_ends = [
        segment.get("end", 0)
        for chunk in chunks
        if isinstance(chunk, dict)
        for segment in chunk.get("transcript_segments", [])
        if isinstance(segment, dict) and isinstance(segment.get("end"), (int, float))
    ]
    statuses = [
        chunk.get("status")
        for chunk in chunks
        if isinstance(chunk, dict) and isinstance(chunk.get("status"), str)
    ]
    pipeline_status = context.get("status")
    with _pipeline_lock:
        if _pipeline_state["session_id"] == session_id:
            live_status = _pipeline_state["status"]
        else:
            live_status = None
    active_statuses = {
        "starting",
        "processing",
        "listening",
        "paused",
        "stopping",
        "error",
    }
    if live_status in active_statuses:
        pipeline_status = live_status
    elif pipeline_status not in active_statuses:
        if not chunks:
            pipeline_status = "no_audio"
        elif statuses and all(status == "empty_transcript" for status in statuses):
            pipeline_status = "no_speech"
        elif any(
            status in {
                "processing",
                "queued",
                "api_error",
                "processing_error",
                "invalid_response",
                "note_error",
                "needs_review",
            }
            for status in statuses
        ):
            pipeline_status = "review"
        else:
            pipeline_status = "completed"
    started_at = context.get("session_started_at")
    if not isinstance(started_at, str):
        started_at = ""
    return {
        "session_id": session_id,
        "title": title.strip() if title else f"Lecture {session_id}",
        "created_at": started_at,
        "duration_seconds": round(max(segment_ends, default=0)),
        "chunk_count": len(chunks),
        "status": pipeline_status,
        "error": (
            context.get("error")
            if isinstance(context.get("error"), str)
            else None
        ),
        "notes_filename": notes_filename if os.path.isfile(
            os.path.join(LECTURE_NOTES_DIR, notes_filename)
        ) else None,
        "transcript_available": any(
            isinstance(chunk, dict)
            and isinstance(chunk.get("transcript"), str)
            and bool(chunk["transcript"].strip())
            for chunk in chunks
        ),
        "source_type": context.get("source_type", "live"),
    }


def _lecture_records():
    records = []
    if os.path.isdir(LECTURES_DIR):
        for filename in os.listdir(LECTURES_DIR):
            if not filename.startswith("lecture_") or not filename.endswith(".json"):
                continue
            context = _read_lecture_context(filename[len("lecture_") : -len(".json")])
            if context is not None:
                records.append(_context_summary(context, filename))
    known_notes = {record["notes_filename"] for record in records}
    if os.path.isdir(LECTURE_NOTES_DIR):
        for filename in os.listdir(LECTURE_NOTES_DIR):
            if not NOTE_FILENAME_PATTERN.fullmatch(filename) or filename in known_notes:
                continue
            try:
                markdown = _read_notes_file(filename) or ""
            except OSError:
                continue
            title_match = re.search(r"(?m)^#\s+(.+?)\s*$", markdown)
            session_id = filename[len("lecture_") : -len(".md")]
            records.append(
                {
                    "session_id": session_id,
                    "title": title_match.group(1) if title_match else f"Notes {session_id}",
                    "created_at": datetime.fromtimestamp(
                        os.path.getmtime(os.path.join(LECTURE_NOTES_DIR, filename))
                    ).astimezone().isoformat(timespec="seconds"),
                    "duration_seconds": 0,
                    "chunk_count": 0,
                    "status": "manual",
                    "notes_filename": filename,
                    "transcript_available": False,
                    "source_type": "manual",
                }
            )
    return sorted(records, key=lambda record: record["created_at"], reverse=True)


def _load_settings():
    defaults = {
        "theme": "light",
        "reduced_motion": False,
        "protect_edits": True,
    }
    try:
        with open(SETTINGS_FILE, "r", encoding="utf-8") as settings_file:
            loaded = json.load(settings_file)
    except FileNotFoundError:
        return defaults
    except json.JSONDecodeError:
        app.logger.error("Settings file contains invalid JSON: %s", SETTINGS_FILE)
        return defaults
    if isinstance(loaded, dict):
        if loaded.get("theme") in {"light", "dark"}:
            defaults["theme"] = loaded["theme"]
        for key in ("reduced_motion", "protect_edits"):
            if isinstance(loaded.get(key), bool):
                defaults[key] = loaded[key]
    return defaults


@app.get("/")
def index():
    root = DIST_DIR if os.path.isfile(os.path.join(DIST_DIR, "index.html")) else FRONTEND_DIR
    return send_from_directory(root, "index.html")


@app.get("/<path:frontend_path>")
def frontend_route(frontend_path):
    if frontend_path.startswith("api/") or frontend_path.startswith("assets/"):
        return _error("Resource was not found.", 404, "not_found")
    root = DIST_DIR if os.path.isfile(os.path.join(DIST_DIR, "index.html")) else FRONTEND_DIR
    return send_from_directory(root, "index.html")


@app.get("/assets/<path:filename>")
def frontend_asset(filename: str):
    assets = os.path.join(DIST_DIR, "assets")
    if not os.path.isdir(assets):
        return _error("Frontend assets have not been built.", 404, "frontend_not_built")
    return send_from_directory(assets, filename)


@app.get("/api/lecture/status")
def get_lecture_status():
    with _pipeline_lock:
        return jsonify(copy.deepcopy(_pipeline_state))


@app.get("/api/lectures")
def list_lectures():
    return jsonify({"lectures": _lecture_records()})


@app.get("/api/lectures/<session_id>")
def get_lecture(session_id):
    context = _read_lecture_context(session_id)
    if context is None:
        with _pipeline_lock:
            is_active = _pipeline_state["session_id"] == session_id and _pipeline_state["status"] in {
                "starting",
                "listening",
                "processing",
                "paused",
                "stopping",
            }
            active_title = _pipeline_state["title"]
        if not is_active:
            return _error("Lecture was not found or its context is invalid.", 404, "lecture_not_found")
        context = {
            "title": active_title or "",
            "session_started_at": "",
            "chunks": [],
        }
    filename = f"lecture_{session_id}.json"
    return jsonify(
        {
            "lecture": _context_summary(context, filename),
            "context": context,
        }
    )


@app.delete("/api/lectures/<session_id>")
def delete_lecture(session_id):
    global _pipeline_pause_event, _pipeline_resume_status, _pipeline_stop_event

    if not SESSION_ID_PATTERN.fullmatch(session_id):
        return _error("Invalid lecture identifier.", 400, "invalid_session_id")

    with _pipeline_lock:
        if (
            _pipeline_state["session_id"] == session_id
            and _pipeline_state["status"]
            in {"starting", "listening", "processing", "paused", "stopping"}
        ):
            return _error(
                "Stop the active lecture before deleting it.",
                409,
                "lecture_active",
            )

        context_path = _lecture_context_path(session_id)
        notes_path = os.path.join(
            LECTURE_NOTES_DIR,
            f"lecture_{session_id}.md",
        )
        transcript_path = os.path.join(
            RECORDINGS_DIR,
            f"transcript_{session_id}.txt",
        )
        image_assets_path = os.path.join(
            RECORDINGS_DIR,
            "lecture_assets",
            session_id,
        )
        try:
            linked_document = DOCUMENT_STORE.get_by_lecture(session_id)
        except DocumentStoreError as error:
            return _document_error(error)
        context = _read_lecture_context(session_id) or {}
        files_to_delete = {
            context_path,
            notes_path,
            transcript_path,
            image_assets_path,
        }
        files_to_delete.discard(None)

        context_chunks = context.get("chunks", [])
        if not isinstance(context_chunks, list):
            context_chunks = []
        for chunk in context_chunks:
            if isinstance(chunk, dict):
                audio_path = _lecture_audio_path(chunk.get("audio_file"))
                if audio_path:
                    files_to_delete.add(audio_path)

        if os.path.isdir(RECORDINGS_DIR):
            for filename in os.listdir(RECORDINGS_DIR):
                if re.fullmatch(
                    rf"chunk_\d+_{re.escape(session_id)}(?:_partial)?\.wav",
                    filename,
                ):
                    files_to_delete.add(os.path.join(RECORDINGS_DIR, filename))
        if os.path.isdir(UPLOADS_DIR):
            for filename in os.listdir(UPLOADS_DIR):
                stem, extension = os.path.splitext(filename)
                if stem == session_id and extension.lower() in ALLOWED_AUDIO_EXTENSIONS:
                    files_to_delete.add(os.path.join(UPLOADS_DIR, filename))

        if (
            not any(os.path.lexists(path) for path in files_to_delete)
            and linked_document is None
        ):
            return _error("Lecture was not found.", 404, "lecture_not_found")

        failures = []
        with _notes_file_lock:
            for path in files_to_delete:
                try:
                    if os.path.isfile(path) or os.path.islink(path):
                        os.remove(path)
                    elif path == image_assets_path and os.path.isdir(path):
                        shutil.rmtree(path)
                except OSError as error:
                    failures.append(error)
                    LOGGER.exception(
                        "Could not delete lecture file (session_id=%s)",
                        session_id,
                    )

        if failures:
            return _error(
                f"Could not delete all lecture files: {failures[0]}",
                500,
                "lecture_delete_failed",
            )
        if linked_document is not None:
            try:
                DOCUMENT_STORE.delete_document(linked_document["document_id"])
            except DocumentStoreError as error:
                return _document_error(error)

        if _pipeline_state["session_id"] == session_id:
            _pipeline_state.update(
                {
                    "status": "idle",
                    "session_id": None,
                    "title": None,
                    "notes_file": None,
                    "notes_revision": 0,
                    "error": None,
                    "stage": {
                        "id": "idle",
                        "message": "Ready to start a lecture.",
                        "updated_at": datetime.now().astimezone().isoformat(
                            timespec="seconds"
                        ),
                    },
                    "services": {},
                    "issues": [],
                    "note_agent": {
                        "state": "offline",
                        "current_chunk_id": None,
                        "last_chunk_id": None,
                        "last_output": "Not started.",
                        "recent_outputs": [],
                        "queue_depth": 0,
                        "completed_chunks": 0,
                        "updated_chunks": 0,
                    },
                }
            )
            _pipeline_stop_event = None
            _pipeline_pause_event = None
            _pipeline_resume_status = None

        LOGGER.info("Lecture deleted (session_id=%s)", session_id)
    return jsonify({"session_id": session_id, "deleted": True})


@app.get("/api/lectures/<session_id>/transcript")
def get_lecture_transcript(session_id):
    context = _read_lecture_context(session_id)
    if context is None:
        with _pipeline_lock:
            is_active = _pipeline_state["session_id"] == session_id and _pipeline_state["status"] in {
                "starting",
                "listening",
                "processing",
                "paused",
                "stopping",
            }
        if not is_active:
            return _error("Lecture was not found or its context is invalid.", 404, "lecture_not_found")
        context = {"chunks": []}
    chunks = context.get("chunks", [])
    if not isinstance(chunks, list):
        chunks = []
    return jsonify(
        {
            "session_id": session_id,
            "chunks": [
                {
                    "chunk_id": chunk.get("chunk_id"),
                    "timestamp": chunk.get("timestamp", ""),
                    "transcript": chunk.get("transcript", ""),
                    "status": chunk.get("status", "processing"),
                    "note_status": chunk.get("note_status"),
                    "error": chunk.get("error"),
                    "quality": chunk.get("transcription_quality", {}),
                }
                for chunk in chunks
                if isinstance(chunk, dict)
            ],
        }
    )


@app.get("/api/lectures/<session_id>/images/<filename>")
def get_lecture_image(session_id, filename):
    if not SESSION_ID_PATTERN.fullmatch(session_id):
        return _error("Invalid lecture identifier.", 400, "invalid_session_id")
    if not re.fullmatch(r"[a-f0-9]{24}\.(?:jpg|png|webp)", filename):
        return _error("Invalid image filename.", 400, "invalid_image_filename")
    image_directory = os.path.join(
        RECORDINGS_DIR,
        "lecture_assets",
        session_id,
    )
    return send_from_directory(
        image_directory,
        filename,
        mimetype={
            ".jpg": "image/jpeg",
            ".png": "image/png",
            ".webp": "image/webp",
        }[os.path.splitext(filename)[1]],
        conditional=True,
    )


@app.post("/api/lecture/start")
def start_lecture():
    global _pipeline_stop_event, _pipeline_pause_event, _pipeline_resume_status, _pipeline_thread

    payload = request.get_json(silent=True) or {}
    title = payload.get("title", "")
    if not isinstance(title, str) or len(title) > 160:
        return _error("Lecture title must be a string of at most 160 characters.", 400, "invalid_title")
    title = title.strip()
    with _pipeline_lock:
        if _pipeline_state["status"] in {"starting", "listening", "processing", "paused", "stopping"}:
            return _error(
                "A lecture pipeline is already running.",
                409,
                "pipeline_running",
            )

        session_id = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
        filename = f"lecture_{session_id}.md"
        notes_path = os.path.join(LECTURE_NOTES_DIR, filename)
        try:
            os.makedirs(LECTURE_NOTES_DIR, exist_ok=True)
            with _notes_file_lock:
                with open(
                    notes_path,
                    "x",
                    encoding="utf-8",
                    newline="\n",
                ) as notes_file:
                    notes_file.write(
                        "# Lecture Notes\n\n"
                        f"Started: {datetime.now().astimezone().isoformat(timespec='seconds')}\n"
                    )
        except OSError as error:
            return _error(
                f"Could not create the lecture Markdown file: {error}",
                500,
                "notes_file_error",
            )

        stop_event = threading.Event()
        pause_event = threading.Event()
        _pipeline_stop_event = stop_event
        _pipeline_pause_event = pause_event
        _pipeline_resume_status = None
        _pipeline_state.update(
            {
                "status": "starting",
                "session_id": session_id,
                "title": title or None,
                "notes_file": filename,
                "notes_revision": 0,
                "error": None,
                "stage": _initial_stage("live"),
                "services": _initial_services("live"),
                "issues": [],
                "note_agent": {
                    "state": "starting",
                    "current_chunk_id": None,
                    "last_chunk_id": None,
                    "last_output": "Starting the Markdown Note Builder.",
                    "recent_outputs": [],
                    "queue_depth": 0,
                    "completed_chunks": 0,
                    "updated_chunks": 0,
                },
            }
        )
        _pipeline_thread = threading.Thread(
            target=_pipeline_worker,
            args=(session_id, notes_path, stop_event, title or None, None, pause_event),
            name="noteai-lecture-pipeline",
            daemon=True,
        )
        _pipeline_thread.start()
        return jsonify(copy.deepcopy(_pipeline_state)), 202


@app.post("/api/lecture/upload")
def upload_lecture():
    global _pipeline_stop_event, _pipeline_pause_event, _pipeline_resume_status, _pipeline_thread

    uploaded_file = request.files.get("audio")
    if uploaded_file is None or not uploaded_file.filename:
        return _error("Choose an audio file to upload.", 400, "audio_required")
    safe_name = secure_filename(uploaded_file.filename)
    extension = os.path.splitext(safe_name)[1].lower()
    if not safe_name or extension not in ALLOWED_AUDIO_EXTENSIONS:
        return _error(
            "Supported audio formats are WAV, MP3, M4A, AAC, FLAC, OGG, and WebM.",
            415,
            "unsupported_audio",
        )
    title = request.form.get("title", "").strip()
    if len(title) > 160:
        return _error("Lecture title must be at most 160 characters.", 400, "invalid_title")

    with _pipeline_lock:
        if _pipeline_state["status"] in {"starting", "listening", "processing", "paused", "stopping"}:
            return _error("A lecture pipeline is already running.", 409, "pipeline_running")

        session_id = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
        filename = f"lecture_{session_id}.md"
        notes_path = os.path.join(LECTURE_NOTES_DIR, filename)
        upload_path = None
        try:
            os.makedirs(LECTURE_NOTES_DIR, exist_ok=True)
            os.makedirs(UPLOADS_DIR, exist_ok=True)
            upload_path = os.path.join(UPLOADS_DIR, f"{session_id}{extension}")
            uploaded_file.save(upload_path)
            if os.path.getsize(upload_path) == 0:
                os.remove(upload_path)
                return _error("The uploaded audio file is empty.", 400, "empty_audio")
            with _notes_file_lock:
                with open(notes_path, "x", encoding="utf-8", newline="\n") as notes_file:
                    notes_file.write(
                        "# Lecture Notes\n\n"
                        f"Started: {datetime.now().astimezone().isoformat(timespec='seconds')}\n"
                    )
        except OSError as error:
            if upload_path and os.path.isfile(upload_path):
                os.remove(upload_path)
            return _error(f"Could not save the lecture upload: {error}", 500, "upload_save_error")

        stop_event = threading.Event()
        pause_event = threading.Event()
        _pipeline_stop_event = stop_event
        _pipeline_pause_event = pause_event
        _pipeline_resume_status = None
        _pipeline_state.update(
            {
                "status": "starting",
                "session_id": session_id,
                "title": title or safe_name,
                "notes_file": filename,
                "notes_revision": 0,
                "error": None,
                "stage": _initial_stage("upload"),
                "services": _initial_services("upload"),
                "issues": [],
                "note_agent": {
                    "state": "starting",
                    "current_chunk_id": None,
                    "last_chunk_id": None,
                    "last_output": "Starting transcription for the uploaded lecture.",
                    "recent_outputs": [],
                    "queue_depth": 0,
                    "completed_chunks": 0,
                    "updated_chunks": 0,
                },
            }
        )
        _pipeline_thread = threading.Thread(
            target=_pipeline_worker,
            args=(session_id, notes_path, stop_event, title or safe_name, upload_path, pause_event),
            name="noteai-lecture-upload-pipeline",
            daemon=True,
        )
        _pipeline_thread.start()
        return jsonify(copy.deepcopy(_pipeline_state)), 202


@app.post("/api/lecture/stop")
def stop_lecture():
    global _pipeline_resume_status
    with _pipeline_lock:
        if (
            _pipeline_state["status"] not in {"starting", "listening", "processing", "paused"}
            or _pipeline_stop_event is None
        ):
            return _error(
                "No lecture pipeline is running.",
                409,
                "pipeline_not_running",
            )
        _pipeline_state["status"] = "stopping"
        _pipeline_state["stage"] = {
            "id": "stopping",
            "message": "Finishing the current audio chunk and all queued transcript and note work.",
            "updated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        }
        _pipeline_stop_event.set()
        if _pipeline_pause_event is not None:
            _pipeline_pause_event.clear()
        _pipeline_resume_status = None
        return jsonify(copy.deepcopy(_pipeline_state)), 202


@app.post("/api/lecture/pause")
def toggle_lecture_pause():
    global _pipeline_resume_status
    with _pipeline_lock:
        if _pipeline_pause_event is None or _pipeline_stop_event is None:
            return _error("No lecture pipeline is running.", 409, "pipeline_not_running")
        status = _pipeline_state["status"]
        if status == "paused":
            _pipeline_pause_event.clear()
            _pipeline_state["status"] = _pipeline_resume_status or "listening"
            _pipeline_resume_status = None
        elif status in {"listening", "processing"}:
            _pipeline_resume_status = status
            _pipeline_pause_event.set()
            _pipeline_state["status"] = "paused"
        else:
            return _error("The lecture pipeline cannot be paused in its current state.", 409, "pipeline_not_pauseable")
        return jsonify(copy.deepcopy(_pipeline_state)), 202


@app.get("/api/lecture/notes")
def get_lecture_notes():
    requested_filename = request.args.get("filename")
    filename = _latest_notes_filename(requested_filename)
    if requested_filename is not None and filename is None:
        return _error("Lecture Markdown file was not found.", 404, "notes_not_found")
    if filename is None:
        return jsonify({"filename": None, "markdown": "", "revision": 0})

    try:
        markdown = _read_notes_file(filename)
    except OSError as error:
        return _error(
            f"Could not read the lecture Markdown file: {error}",
            500,
            "notes_read_error",
        )
    if markdown is None:
        return _error("Lecture Markdown file is unavailable.", 404, "notes_not_found")
    with _pipeline_lock:
        revision = (
            _pipeline_state["notes_revision"]
            if _pipeline_state["notes_file"] == filename
            else 0
        )
    return jsonify(
        {
            "filename": filename,
            "markdown": markdown,
            "revision": revision,
        }
    )


def _document_error(error):
    if isinstance(error, DocumentNotFoundError):
        return _error(str(error), 404, "document_not_found")
    if isinstance(error, DocumentConflictError):
        return _error(str(error), 409, "document_conflict")
    if isinstance(error, DocumentValidationError):
        return _error(str(error), 400, "invalid_document")
    LOGGER.exception("Document storage request failed")
    return _error(str(error), 500, "document_storage_error")


def _editor_document_text(node):
    if not isinstance(node, dict):
        return ""
    node_type = node.get("type")
    if node_type == "text":
        return node.get("text", "")
    attributes = node.get("attrs") or {}
    if node_type in {"inlineMath", "blockMath"}:
        latex = attributes.get("latex", "")
        return f"${latex}$" if node_type == "inlineMath" else f"\n$$\n{latex}\n$$\n"
    if node_type == "image":
        return attributes.get("alt", "")
    children = [
        _editor_document_text(child)
        for child in node.get("content", [])
        if isinstance(child, dict)
    ]
    if node_type == "heading":
        level = max(1, min(int(attributes.get("level", 1)), 6))
        return f"\n{'#' * level} {' '.join(children)}\n"
    if node_type == "codeBlock":
        language = attributes.get("language") or ""
        return f"\n```{language}\n{''.join(children)}\n```\n"
    if node_type in {"tableCell", "tableHeader"}:
        return "".join(children)
    if node_type == "tableRow":
        return " | ".join(children) + "\n"
    if node_type == "listItem":
        return f"- {''.join(children)}"
    if node_type == "taskItem":
        checked = "[x]" if attributes.get("checked") else "[ ]"
        return f"- {checked} {''.join(children)}"
    if node_type in {"doc", "table", "bulletList", "orderedList", "taskList"}:
        return "\n".join(children)
    if node_type == "hardBreak":
        return "\n"
    if node_type == "horizontalRule":
        return "\n---\n"
    return "".join(children)


def _public_document(document):
    return {
        key: value
        for key, value in document.items()
        if key not in {"operation_history", "revision_suggestions", "versions"}
    }


@app.get("/api/documents")
def list_documents():
    try:
        return jsonify({"documents": DOCUMENT_STORE.list_documents()})
    except DocumentStoreError as error:
        return _document_error(error)


@app.post("/api/documents")
def create_document():
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        return _error("Document payload must be a JSON object.", 400, "invalid_document")
    editor_doc = payload.get(
        "editor_doc",
        {"type": "doc", "content": [{"type": "paragraph"}]},
    )
    try:
        document, created = DOCUMENT_STORE.create_document(
            payload.get("title", "Untitled document"),
            editor_doc,
            payload.get("lecture_id"),
            payload.get("source_markdown_revision"),
            payload.get("source_markdown_offset"),
        )
    except DocumentStoreError as error:
        return _document_error(error)
    return jsonify({"document": _public_document(document)}), 201 if created else 200


@app.get("/api/lectures/<session_id>/document")
def get_lecture_document(session_id):
    if not SESSION_ID_PATTERN.fullmatch(session_id):
        return _error("Invalid lecture identifier.", 400, "invalid_session_id")
    try:
        document = DOCUMENT_STORE.get_by_lecture(session_id)
    except DocumentStoreError as error:
        return _document_error(error)
    if document is None:
        return _error("Lecture document was not found.", 404, "document_not_found")
    return jsonify({"document": _public_document(document)})


@app.post("/api/lectures/<session_id>/document")
def create_lecture_document(session_id):
    if not SESSION_ID_PATTERN.fullmatch(session_id):
        return _error("Invalid lecture identifier.", 400, "invalid_session_id")
    if _read_lecture_context(session_id) is None:
        return _error("Lecture was not found.", 404, "lecture_not_found")
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        return _error("Document payload must be a JSON object.", 400, "invalid_document")
    context = _read_lecture_context(session_id) or {}
    title = payload.get("title", context.get("title") or "Lecture notes")
    try:
        document, created = DOCUMENT_STORE.create_document(
            title,
            payload.get("editor_doc"),
            session_id,
            payload.get("source_markdown_revision"),
            payload.get("source_markdown_offset"),
        )
    except DocumentStoreError as error:
        return _document_error(error)
    return jsonify({"document": _public_document(document)}), 201 if created else 200


@app.post("/api/documents/<document_id>/append-ai")
def append_ai_document_content(document_id):
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        return _error("AI document update must be a JSON object.", 400, "invalid_document")
    try:
        document = DOCUMENT_STORE.append_ai_nodes(
            document_id,
            payload.get("expected_revision"),
            payload.get("source_markdown_revision"),
            payload.get("source_markdown_offset"),
            payload.get("new_source_markdown_revision"),
            payload.get("new_markdown_offset"),
            payload.get("nodes"),
        )
    except DocumentStoreError as error:
        return _document_error(error)
    return jsonify({"document": _public_document(document)})


@app.get("/api/documents/<document_id>/versions")
def list_document_versions(document_id):
    try:
        return jsonify(
            {
                "versions": DOCUMENT_STORE.list_versions(document_id),
            }
        )
    except DocumentStoreError as error:
        return _document_error(error)


@app.post("/api/documents/<document_id>/versions")
def create_document_version(document_id):
    payload = request.get_json(silent=True)
    expected_revision = payload.get("expected_revision") if isinstance(payload, dict) else None
    try:
        document = DOCUMENT_STORE.create_version(document_id, expected_revision)
    except DocumentStoreError as error:
        return _document_error(error)
    return jsonify({"document": _public_document(document)})


@app.post("/api/documents/<document_id>/versions/<int:version>/restore")
def restore_document_version(document_id, version):
    payload = request.get_json(silent=True)
    expected_revision = payload.get("expected_revision") if isinstance(payload, dict) else None
    try:
        document = DOCUMENT_STORE.restore_version(
            document_id,
            version,
            expected_revision,
        )
    except DocumentStoreError as error:
        return _document_error(error)
    return jsonify({"document": _public_document(document)})


@app.get("/api/documents/<document_id>")
def get_document(document_id):
    try:
        return jsonify(
            {"document": _public_document(DOCUMENT_STORE.get_document(document_id))}
        )
    except DocumentStoreError as error:
        return _document_error(error)


@app.put("/api/documents/<document_id>")
def update_document(document_id):
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        return _error("Document payload must be a JSON object.", 400, "invalid_document")
    try:
        document = DOCUMENT_STORE.save_document(
            document_id,
            payload.get("expected_revision"),
            payload.get("title"),
            payload.get("editor_doc"),
        )
    except DocumentStoreError as error:
        return _document_error(error)
    return jsonify({"document": _public_document(document)})


@app.delete("/api/documents/<document_id>")
def delete_document(document_id):
    try:
        DOCUMENT_STORE.delete_document(document_id)
    except DocumentStoreError as error:
        return _document_error(error)
    return jsonify({"document_id": document_id, "deleted": True})


@app.get("/api/lecture/notes/download")
def download_lecture_notes():
    filename = _latest_notes_filename(request.args.get("filename"))
    if filename is None:
        return _error("No lecture Markdown file is available.", 404, "notes_not_found")
    return send_from_directory(
        LECTURE_NOTES_DIR,
        filename,
        as_attachment=True,
    )


@app.put("/api/lecture/notes/<filename>")
def update_lecture_notes(filename):
    if not NOTE_FILENAME_PATTERN.fullmatch(filename):
        return _error("Invalid lecture notes filename.", 400, "invalid_notes_filename")
    path = os.path.join(LECTURE_NOTES_DIR, filename)
    if not os.path.isfile(path):
        return _error("Lecture Markdown file was not found.", 404, "notes_not_found")
    payload = request.get_json(silent=True)
    markdown = payload.get("markdown") if isinstance(payload, dict) else None
    if not isinstance(markdown, str) or len(markdown) > 2_000_000:
        return _error("Markdown must be a string no larger than 2 MB.", 400, "invalid_markdown")
    try:
        with _notes_file_lock:
            temporary_path = f"{path}.{threading.get_ident()}.tmp"
            try:
                with open(temporary_path, "w", encoding="utf-8", newline="\n") as notes_file:
                    notes_file.write(markdown)
                os.replace(temporary_path, path)
            finally:
                if os.path.exists(temporary_path):
                    os.remove(temporary_path)
    except OSError as error:
        return _error(f"Could not save the lecture Markdown file: {error}", 500, "notes_write_error")
    with _pipeline_lock:
        if _pipeline_state["notes_file"] == filename:
            _pipeline_state["notes_revision"] += 1
            revision = _pipeline_state["notes_revision"]
        else:
            revision = 0
    return jsonify({"filename": filename, "markdown": markdown, "revision": revision})


@app.post("/api/notes")
def create_manual_note():
    payload = request.get_json(silent=True) or {}
    title = payload.get("title", "")
    if not isinstance(title, str) or len(title) > 160:
        return _error("Note title must be a string of at most 160 characters.", 400, "invalid_title")
    title = title.strip() or "Untitled notes"
    session_id = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
    filename = f"lecture_{session_id}.md"
    context_path = os.path.join(LECTURES_DIR, f"lecture_{session_id}.json")
    try:
        os.makedirs(LECTURE_NOTES_DIR, exist_ok=True)
        os.makedirs(LECTURES_DIR, exist_ok=True)
        with _notes_file_lock:
            with open(os.path.join(LECTURE_NOTES_DIR, filename), "x", encoding="utf-8") as notes_file:
                notes_file.write(f"# {title}\n\n")
        with open(context_path, "x", encoding="utf-8") as context_file:
            json.dump(
                {
                    "schema_version": 2,
                    "title": title,
                    "source_type": "manual",
                    "session_started_at": datetime.now().astimezone().isoformat(timespec="seconds"),
                    "chunks": [],
                },
                context_file,
                ensure_ascii=False,
            )
            context_file.write("\n")
    except OSError as error:
        return _error(f"Could not create the note: {error}", 500, "note_create_error")
    return jsonify({"session_id": session_id, "filename": filename, "title": title}), 201


@app.post("/api/lectures/<session_id>/ask")
def ask_about_lecture(session_id):
    if not SESSION_ID_PATTERN.fullmatch(session_id):
        return _error("Invalid lecture identifier.", 400, "invalid_session_id")
    payload = request.get_json(silent=True)
    question = payload.get("question") if isinstance(payload, dict) else None
    if not isinstance(question, str) or not question.strip() or len(question) > 1000:
        return _error("Question must be a non-empty string of at most 1000 characters.", 400, "invalid_question")
    conversation = payload.get("conversation", [])
    if not isinstance(conversation, list) or len(conversation) > 10:
        return _error("Conversation history must contain at most 10 messages.", 400, "invalid_conversation")
    history = []
    for message in conversation:
        if (
            not isinstance(message, dict)
            or message.get("role") not in {"user", "assistant"}
            or not isinstance(message.get("content"), str)
            or not message["content"].strip()
            or len(message["content"]) > 2000
        ):
            return _error(
                "Each history message needs a user/assistant role and up to 2000 characters.",
                400,
                "invalid_conversation",
            )
        history.append(
            {"role": message["role"], "content": message["content"]}
        )
    context = _read_lecture_context(session_id)
    if context is None:
        return _error("Lecture was not found or its context is invalid.", 404, "lecture_not_found")
    try:
        document = DOCUMENT_STORE.get_by_lecture(session_id)
        if document is not None:
            notes = _editor_document_text(document["editor_doc"])
        else:
            filename = f"lecture_{session_id}.md"
            notes = _read_notes_file(filename) or ""
    except DocumentStoreError as error:
        return _document_error(error)
    try:
        answer = answer_lecture_question(
            question.strip(),
            context.get("title", ""),
            notes,
            context.get("chunks", []),
            history,
        )
    except Exception as error:
        app.logger.exception("NOLUMI lecture question failed")
        return _error(f"Could not answer the lecture question: {error}", 502, "lecture_question_failed")
    return jsonify({"session_id": session_id, "question": question.strip(), "answer": answer})


@app.get("/api/search")
def search_lecture_data():
    query = request.args.get("q", "").strip()
    if len(query) > 200:
        return _error("Search query must be at most 200 characters.", 400, "invalid_query")
    if not query:
        return jsonify({"query": query, "results": []})
    needle = query.casefold()
    scope = request.args.get("scope", "all")
    if scope not in {"all", "notes", "transcripts", "concepts"}:
        return _error("Search scope is invalid.", 400, "invalid_scope")
    results = []
    for lecture in _lecture_records():
        session_id = lecture["session_id"]
        context = _read_lecture_context(session_id) or {}
        title = lecture["title"]
        title_matches = isinstance(title, str) and needle in title.casefold()
        markdown = ""
        if scope in {"all", "notes", "concepts"} and lecture.get("notes_filename"):
            markdown = _read_notes_file(lecture["notes_filename"]) or ""
        note_matched = False
        if scope in {"all", "notes"} and markdown:
            position = markdown.casefold().find(needle)
            if position >= 0:
                note_matched = True
                start = max(0, position - 100)
                results.append(
                    {
                        "kind": "note",
                        "session_id": session_id,
                        "title": lecture["title"],
                        "filename": lecture["notes_filename"],
                        "snippet": markdown[start : position + len(query) + 140].replace("\n", " "),
                    }
                )
        if scope in {"all", "notes"} and title_matches and not note_matched:
            results.append(
                {
                    "kind": "note",
                    "session_id": session_id,
                    "title": title,
                    "filename": lecture.get("notes_filename"),
                    "snippet": f"Lecture title: {title}",
                }
            )
        for chunk in context.get("chunks", []):
            if not isinstance(chunk, dict):
                continue
            transcript = chunk.get("transcript", "")
            if scope in {"all", "transcripts"} and isinstance(transcript, str):
                position = transcript.casefold().find(needle)
                if position >= 0:
                    start = max(0, position - 100)
                    results.append(
                        {
                            "kind": "transcript",
                            "session_id": session_id,
                            "title": lecture["title"],
                            "chunk_id": chunk.get("chunk_id"),
                            "timestamp": chunk.get("timestamp", ""),
                            "snippet": transcript[start : position + len(query) + 140],
                        }
                    )
        if scope in {"all", "concepts"} and markdown:
            for line_number, line in enumerate(markdown.splitlines(), start=1):
                heading = re.match(r"^#{2,6}\s+(.+?)\s*#*\s*$", line)
                if heading and needle in heading.group(1).casefold():
                    results.append(
                        {
                            "kind": "concept",
                            "session_id": session_id,
                            "title": lecture["title"],
                            "line": line_number,
                            "snippet": heading.group(1),
                        }
                    )
    return jsonify({"query": query, "results": results[:100]})


@app.route("/api/settings", methods=["GET", "PUT"])
def manage_settings():
    if request.method == "GET":
        with _settings_lock:
            return jsonify(_load_settings())
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        return _error("Settings payload must be a JSON object.", 400, "invalid_settings")
    unknown_keys = set(payload) - {"theme", "reduced_motion", "protect_edits"}
    if unknown_keys:
        return _error("Settings include unsupported fields.", 400, "invalid_settings")
    if "theme" in payload and payload["theme"] not in {"light", "dark"}:
        return _error("Theme must be light or dark.", 400, "invalid_settings")
    for key in ("reduced_motion", "protect_edits"):
        if key in payload and not isinstance(payload[key], bool):
            return _error(f"{key} must be a boolean.", 400, "invalid_settings")
    with _settings_lock:
        settings = _load_settings()
        settings.update(payload)
        temporary_path = f"{SETTINGS_FILE}.{threading.get_ident()}.tmp"
        try:
            with open(temporary_path, "w", encoding="utf-8") as settings_file:
                json.dump(settings, settings_file, indent=2)
                settings_file.write("\n")
            os.replace(temporary_path, SETTINGS_FILE)
        except OSError as error:
            return _error(f"Could not save settings: {error}", 500, "settings_write_error")
    return jsonify(settings)


@app.get("/api/lectures/current/context")
def get_current_lecture_context():
    session_files = [
        os.path.join(LECTURES_DIR, filename)
        for filename in os.listdir(LECTURES_DIR)
        if filename.startswith("lecture_") and filename.endswith(".json")
    ] if os.path.isdir(LECTURES_DIR) else []
    context_file = (
        max(session_files, key=os.path.getmtime)
        if session_files
        else os.path.join(PROJECT_ROOT, "context.json")
    )
    try:
        with open(context_file, "r", encoding="utf-8") as file:
            context = json.load(file)
    except FileNotFoundError:
        return _error("No lecture context is available.", 404, "context_not_found")
    except json.JSONDecodeError:
        return _error("Lecture context is invalid JSON.", 500, "invalid_context")
    return jsonify(context)


@app.get("/api/images/search")
def search_images_route():
    query = request.args.get("q", "")
    try:
        limit = int(request.args.get("limit", "5"))
        results = search_images(query, limit=limit)
    except ValueError as error:
        return _error(str(error), 400, "invalid_search")
    except ImageSearchError as error:
        return _error(str(error), 502, "image_search_failed")
    return jsonify({"provider": "Pixabay", "results": results})


@app.errorhandler(413)
def request_too_large(_error):
    return _error("The uploaded request exceeds the 512 MB limit.", 413, "request_too_large")


if __name__ == "__main__":
    app.run(
        host="127.0.0.1",
        port=int(os.environ.get("NOTEAI_PORT", "5000")),
        threaded=True,
        use_reloader=False,
    )
