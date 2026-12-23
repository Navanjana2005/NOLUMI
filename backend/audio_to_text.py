import os
import queue
import threading
from datetime import datetime
from typing import Callable, Optional

import numpy as np
from faster_whisper import WhisperModel

try:
    from .logging_config import LOGGER
    from .recode_audio import (
        CHANNELS,
        CHUNK_SECONDS,
        OUTPUT_DIR,
        SAMPLE_RATE,
        recode_audio_and_build_30s_chunks,
        write_wav_file,
    )
except ImportError:
    from logging_config import LOGGER
    from recode_audio import (
        CHANNELS,
        CHUNK_SECONDS,
        OUTPUT_DIR,
        SAMPLE_RATE,
        recode_audio_and_build_30s_chunks,
        write_wav_file,
    )

WHISPER_MODEL_NAME = "base"
TRANSCRIPTION_THRESHOLDS = {
    "compression_ratio_threshold": 2.4,
    "log_prob_threshold": -1.0,
    "no_speech_threshold": 0.6,
    "language_detection_threshold": 0.5,
}
TRANSCRIPTION_CONFIG = {
    "model": WHISPER_MODEL_NAME,
    "device": "cpu",
    "compute_type": "int8",
    "beam_size": 5,
    "thresholds": dict(TRANSCRIPTION_THRESHOLDS),
}
RECORDING_CONFIG = {
    "sample_rate_hz": SAMPLE_RATE,
    "channels": CHANNELS,
    "chunk_duration_seconds": CHUNK_SECONDS,
}


def load_whisper_model() -> WhisperModel:
    return WhisperModel(
        WHISPER_MODEL_NAME,
        device=TRANSCRIPTION_CONFIG["device"],
        compute_type=TRANSCRIPTION_CONFIG["compute_type"],
        cpu_threads=4,
    )


def transcribe_audio_chunk(
    audio_path: str,
    model: Optional[WhisperModel] = None,
) -> dict:
    if model is None:
        model = load_whisper_model()

    segments, info = model.transcribe(
        audio_path,
        beam_size=TRANSCRIPTION_CONFIG["beam_size"],
        **TRANSCRIPTION_THRESHOLDS,
    )
    transcript_segments = []
    transcript_parts = []
    text_offset = 0
    for segment_id, segment in enumerate(segments):
        segment_text = segment.text.strip()
        if segment_text:
            if transcript_parts:
                text_offset += 1
            text_start = text_offset
            transcript_parts.append(segment_text)
            text_offset += len(segment_text)
            text_end = text_offset
        else:
            text_start = text_offset
            text_end = text_offset

        transcript_segments.append(
            {
                "segment_id": segment_id,
                "start": round(segment.start, 3),
                "end": round(segment.end, 3),
                "transcript_start": text_start,
                "transcript_end": text_end,
                "avg_logprob": round(segment.avg_logprob, 4),
                "no_speech_prob": round(segment.no_speech_prob, 4),
                "compression_ratio": round(segment.compression_ratio, 4),
            }
        )
    transcript = " ".join(transcript_parts)

    quality_flags = []
    if not transcript:
        quality_flags.append("empty_transcript")
    if info.language_probability < TRANSCRIPTION_THRESHOLDS["language_detection_threshold"]:
        quality_flags.append("low_language_probability")
    if any(
        segment["avg_logprob"] < TRANSCRIPTION_THRESHOLDS["log_prob_threshold"]
        for segment in transcript_segments
    ):
        quality_flags.append("low_segment_log_probability")
    if any(
        segment["no_speech_prob"] > TRANSCRIPTION_THRESHOLDS["no_speech_threshold"]
        for segment in transcript_segments
    ):
        quality_flags.append("high_segment_no_speech_probability")
    if any(
        segment["compression_ratio"]
        > TRANSCRIPTION_THRESHOLDS["compression_ratio_threshold"]
        for segment in transcript_segments
    ):
        quality_flags.append("high_segment_compression_ratio")

    return {
        "transcript": transcript,
        "segments": transcript_segments,
        "quality": {
            "language": info.language,
            "language_probability": round(info.language_probability, 4),
            "flags": quality_flags,
            "review_recommended": bool(quality_flags),
        },
    }


def format_timestamp(seconds: float) -> str:
    minutes, remaining_seconds = divmod(round(seconds), 60)
    return f"{minutes:02d}:{remaining_seconds:02d}"


def transcription_worker(
    transcription_queue: queue.Queue,
    transcript_path: str,
    on_transcript: Optional[Callable[[dict], None]],
    ready_event: Optional[threading.Event] = None,
    on_progress: Optional[Callable[[dict], None]] = None,
) -> None:
    model = load_whisper_model()
    if ready_event is not None:
        ready_event.set()
    if on_progress is not None:
        on_progress(
            {
                "component": "service",
                "service": "faster_whisper",
                "state": "online",
                "message": f"Faster-Whisper {WHISPER_MODEL_NAME} model loaded on CPU.",
            }
        )
    chunk_id = 0
    previous_chunk_tail = ""
    previous_chunk_id = None

    with open(transcript_path, "w", encoding="utf-8") as transcript_file:
        while True:
            item = transcription_queue.get()
            try:
                if item is None:
                    return

                audio_path, time_offset_seconds, duration_seconds = item
                next_chunk_id = chunk_id + 1
                if on_progress is not None:
                    on_progress(
                        {
                            "component": "stage",
                            "stage": "transcribing",
                            "message": f"Transcribing audio chunk {next_chunk_id}.",
                        }
                    )
                result = transcribe_audio_chunk(
                    audio_path,
                    model=model,
                )
                chunk_id += 1
                transcript = result["transcript"]
                timestamp = (
                    f"{format_timestamp(time_offset_seconds)}-"
                    f"{format_timestamp(time_offset_seconds + duration_seconds)}"
                )
                transcript_file.write(f"[Chunk {chunk_id} | {timestamp}]\n")
                transcript_file.write(transcript or "[No speech recognized]\n")
                transcript_file.write("\n")
                transcript_file.flush()

                if on_transcript is not None:
                    chunk = {
                        "chunk_id": chunk_id,
                        "timestamp": timestamp,
                        "transcript": transcript,
                        "audio_file": os.path.relpath(
                            audio_path,
                            os.path.dirname(os.path.dirname(__file__)),
                        ),
                        "previous_chunk_context": {
                            "chunk_id": previous_chunk_id,
                            "text_tail": previous_chunk_tail,
                        },
                        "transcription_quality": result["quality"],
                        "transcript_segments": [
                            {
                                **segment,
                                "start": round(
                                    segment["start"] + time_offset_seconds,
                                    3,
                                ),
                                "end": round(
                                    segment["end"] + time_offset_seconds,
                                    3,
                                ),
                            }
                            for segment in result["segments"]
                        ],
                    }
                    on_transcript(chunk)

                previous_chunk_id = chunk_id
                previous_chunk_tail = transcript[-300:] if transcript else ""
                LOGGER.info(
                    "Transcript chunk saved (chunk_id=%s, session_file=%s)",
                    chunk_id,
                    os.path.basename(transcript_path),
                )
            finally:
                transcription_queue.task_done()


def run_live_transcription(
    on_transcript: Optional[Callable[[dict], None]] = None,
    stop_event: Optional[threading.Event] = None,
    on_started: Optional[Callable[[], None]] = None,
    session_id: Optional[str] = None,
    pause_event: Optional[threading.Event] = None,
    on_progress: Optional[Callable[[dict], None]] = None,
) -> None:
    if stop_event is None:
        stop_event = threading.Event()
    os.makedirs(OUTPUT_DIR, exist_ok=True)
    transcript_timestamp = session_id or datetime.now().strftime("%Y%m%d_%H%M%S_%f")
    transcript_path = os.path.join(
        OUTPUT_DIR,
        f"transcript_{transcript_timestamp}.txt",
    )
    transcription_queue: queue.Queue = queue.Queue()
    worker_ready = threading.Event()
    worker_errors = []

    def run_transcription_worker() -> None:
        try:
            transcription_worker(
                transcription_queue,
                transcript_path,
                on_transcript,
                ready_event=worker_ready,
                on_progress=on_progress,
            )
        except BaseException as error:
            LOGGER.exception("Live transcription worker failed")
            worker_errors.append(error)
            if on_progress is not None:
                on_progress(
                    {
                        "component": "service",
                        "service": "faster_whisper",
                        "state": "error",
                        "message": (
                            "Faster-Whisper failed "
                            f"({type(error).__name__}): {error}"
                        ),
                    }
                )
            worker_ready.set()

    transcription_thread = threading.Thread(
        target=run_transcription_worker,
    )
    transcription_thread.start()
    LOGGER.info("Live transcript file initialized: %s", os.path.basename(transcript_path))

    try:
        while not worker_ready.wait(0.1):
            if stop_event.is_set():
                break
        if worker_errors:
            error = worker_errors[0]
            raise RuntimeError(
                f"Faster-Whisper failed to start ({type(error).__name__}): {error}"
            ) from error
        if not stop_event.is_set():
            recode_audio_and_build_30s_chunks(
                transcription_queue,
                transcription_thread,
                stop_event=stop_event,
                pause_event=pause_event,
                on_started=on_started,
                on_progress=on_progress,
                session_id=session_id,
                transcription_errors=worker_errors,
            )
    finally:
        if transcription_thread.is_alive():
            transcription_queue.put(None)
            transcription_thread.join()
    if worker_errors:
        error = worker_errors[0]
        raise RuntimeError(
            f"Faster-Whisper failed while transcribing ({type(error).__name__}): {error}"
        ) from error


def run_uploaded_transcription(
    audio_path: str,
    session_id: str,
    on_transcript: Optional[Callable[[dict], None]] = None,
    stop_event: Optional[threading.Event] = None,
    pause_event: Optional[threading.Event] = None,
    on_progress: Optional[Callable[[dict], None]] = None,
) -> None:
    """Decode an uploaded recording into the same bounded WAV chunks as live capture."""
    if on_progress is not None:
        on_progress(
            {
                "component": "service",
                "service": "audio_decoder",
                "state": "checking",
                "message": "Loading the local audio decoder.",
            }
        )
    try:
        import av
    except Exception as error:
        if on_progress is not None:
            on_progress(
                {
                    "component": "service",
                    "service": "audio_decoder",
                    "state": "error",
                    "message": f"Audio decoder could not load ({type(error).__name__}): {error}",
                }
            )
        raise
    if on_progress is not None:
        on_progress(
            {
                "component": "service",
                "service": "audio_decoder",
                "state": "online",
                "message": "PyAV audio decoder is ready.",
            }
        )

    if stop_event is None:
        stop_event = threading.Event()

    os.makedirs(OUTPUT_DIR, exist_ok=True)
    transcript_path = os.path.join(
        OUTPUT_DIR,
        f"transcript_{session_id}.txt",
    )
    transcription_queue: queue.Queue = queue.Queue()
    worker_ready = threading.Event()
    worker_errors = []

    def run_transcription_worker() -> None:
        try:
            transcription_worker(
                transcription_queue,
                transcript_path,
                on_transcript,
                ready_event=worker_ready,
                on_progress=on_progress,
            )
        except BaseException as error:
            LOGGER.exception("Uploaded-audio transcription worker failed")
            worker_errors.append(error)
            if on_progress is not None:
                on_progress(
                    {
                        "component": "service",
                        "service": "faster_whisper",
                        "state": "error",
                        "message": (
                            "Faster-Whisper failed "
                            f"({type(error).__name__}): {error}"
                        ),
                    }
                )
            worker_ready.set()

    transcription_thread = threading.Thread(
        target=run_transcription_worker,
        name=f"noteai-upload-transcription-{session_id}",
    )
    transcription_thread.start()
    while not worker_ready.wait(0.1):
        if stop_event.is_set():
            break
    if worker_errors:
        transcription_thread.join()
        error = worker_errors[0]
        raise RuntimeError(
            f"Faster-Whisper failed to start ({type(error).__name__}): {error}"
        ) from error

    target_samples = SAMPLE_RATE * CHUNK_SECONDS
    buffered_blocks = []
    buffered_frames = 0
    chunk_index = 1
    resampler = av.AudioResampler(format="s16", layout="mono", rate=SAMPLE_RATE)

    def save_chunk(audio: np.ndarray, duration: float) -> None:
        nonlocal chunk_index
        filename = f"chunk_{chunk_index:04d}_{session_id}.wav"
        chunk_path = os.path.join(OUTPUT_DIR, filename)
        write_wav_file(chunk_path, audio, SAMPLE_RATE, CHANNELS)
        transcription_queue.put(
            (chunk_path, (chunk_index - 1) * CHUNK_SECONDS, duration)
        )
        chunk_index += 1

    try:
        if on_progress is not None:
            on_progress(
                {
                    "component": "stage",
                    "stage": "decoding_audio",
                    "message": "Decoding the uploaded audio into transcription chunks.",
                }
            )
        with av.open(audio_path) as source:
            audio_stream = next(
                (stream for stream in source.streams if stream.type == "audio"),
                None,
            )
            if audio_stream is None:
                raise ValueError("The uploaded file does not contain an audio stream.")
            for frame in source.decode(audio_stream):
                if stop_event.is_set():
                    break
                while pause_event is not None and pause_event.is_set():
                    if stop_event.wait(0.1):
                        break
                if stop_event.is_set():
                    break
                for resampled_frame in resampler.resample(frame):
                    block = resampled_frame.to_ndarray().reshape(-1, 1)
                    buffered_blocks.append(block)
                    buffered_frames += len(block)
                    while buffered_frames >= target_samples:
                        joined = np.concatenate(buffered_blocks, axis=0)
                        save_chunk(joined[:target_samples], float(CHUNK_SECONDS))
                        remainder = joined[target_samples:]
                        buffered_blocks = [remainder] if len(remainder) else []
                        buffered_frames = len(remainder)

        if not stop_event.is_set():
            for resampled_frame in resampler.resample(None):
                block = resampled_frame.to_ndarray().reshape(-1, 1)
                buffered_blocks.append(block)
                buffered_frames += len(block)
        if buffered_frames:
            save_chunk(
                np.concatenate(buffered_blocks, axis=0),
                buffered_frames / SAMPLE_RATE,
            )
    finally:
        transcription_queue.put(None)
        transcription_thread.join()
    if worker_errors:
        error = worker_errors[0]
        raise RuntimeError(
            f"Faster-Whisper failed while transcribing ({type(error).__name__}): {error}"
        ) from error