import queue
import threading

import numpy as np
import pytest

from backend import recode_audio


def test_live_capture_reports_started_only_after_input_stream_opens(
    tmp_path,
    monkeypatch,
):
    stop_event = threading.Event()
    started = []

    class InputStream:
        def __init__(self, **kwargs):
            pass

        def __enter__(self):
            stop_event.set()
            return self

        def __exit__(self, *args):
            return False

    monkeypatch.setattr(recode_audio, "OUTPUT_DIR", str(tmp_path))
    monkeypatch.setattr(recode_audio.sd, "InputStream", InputStream)

    recode_audio.recode_audio_and_build_30s_chunks(
        queue.Queue(),
        threading.Thread(),
        stop_event=stop_event,
        on_started=lambda: started.append(True),
    )

    assert started == [True]


def test_live_capture_surfaces_microphone_open_errors(tmp_path, monkeypatch):
    stop_event = threading.Event()
    started = []

    class InputStream:
        def __init__(self, **kwargs):
            pass

        def __enter__(self):
            raise OSError("No default input device")

        def __exit__(self, *args):
            return False

    monkeypatch.setattr(recode_audio, "OUTPUT_DIR", str(tmp_path))
    monkeypatch.setattr(recode_audio.sd, "InputStream", InputStream)

    with pytest.raises(OSError, match="No default input device"):
        recode_audio.recode_audio_and_build_30s_chunks(
            queue.Queue(),
            threading.Thread(),
            stop_event=stop_event,
            on_started=lambda: started.append(True),
        )

    assert started == []


def test_live_capture_fails_when_input_stream_produces_no_frames(
    tmp_path,
    monkeypatch,
):
    stop_event = threading.Event()
    progress = []

    class InputStream:
        def __init__(self, **kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

    transcription_thread = threading.Thread(target=stop_event.wait)
    transcription_thread.start()
    monkeypatch.setattr(recode_audio, "OUTPUT_DIR", str(tmp_path))
    monkeypatch.setattr(recode_audio.sd, "InputStream", InputStream)
    monkeypatch.setattr(recode_audio, "MICROPHONE_FRAME_TIMEOUT_SECONDS", 0)

    with pytest.raises(RuntimeError, match="delivered no audio frames"):
        recode_audio.recode_audio_and_build_30s_chunks(
            queue.Queue(),
            transcription_thread,
            stop_event=stop_event,
            on_progress=progress.append,
        )
    transcription_thread.join(timeout=1)

    assert any(
        event.get("service") == "microphone"
        and event.get("state") == "error"
        for event in progress
    )


def test_live_capture_surfaces_the_transcription_worker_exception(
    tmp_path,
    monkeypatch,
):
    stop_event = threading.Event()

    class InputStream:
        def __init__(self, **kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

    monkeypatch.setattr(recode_audio, "OUTPUT_DIR", str(tmp_path))
    monkeypatch.setattr(recode_audio.sd, "InputStream", InputStream)

    with pytest.raises(
        RuntimeError,
        match=r"Transcription worker failed \(TypeError\): unexpected decoder argument",
    ):
        recode_audio.recode_audio_and_build_30s_chunks(
            queue.Queue(),
            threading.Thread(),
            stop_event=stop_event,
            transcription_errors=[TypeError("unexpected decoder argument")],
        )


def test_live_audio_chunk_names_include_the_lecture_session_id(tmp_path):
    audio_queue = queue.Queue()
    audio_queue.put(np.zeros((1, 1), dtype=np.int16))
    transcription_queue = queue.Queue()
    stop_event = threading.Event()
    stop_event.set()

    recode_audio.writer_worker(
        audio_queue,
        stop_event,
        recode_audio.SAMPLE_RATE,
        recode_audio.CHANNELS,
        recode_audio.CHUNK_SECONDS,
        str(tmp_path),
        True,
        transcription_queue,
        session_id="lecture-session",
    )

    assert (tmp_path / "chunk_0001_lecture-session_partial.wav").is_file()
    assert transcription_queue.qsize() == 1
