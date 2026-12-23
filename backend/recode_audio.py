import os
import queue
import threading
import time
import wave
from datetime import datetime
from typing import Callable, Optional

import numpy as np
import sounddevice as sd

try:
    from .logging_config import LOGGER
except ImportError:
    from logging_config import LOGGER

# --- Configuration ---
SAMPLE_RATE = 44100       # Samples per second (Hz)
CHANNELS = 1              # 1 = Mono, 2 = Stereo
CHUNK_SECONDS = 30        # Duration of each output file in seconds
OUTPUT_DIR = os.path.abspath(
    os.path.join(os.path.dirname(__file__), "..", "recordings")
)
SAVE_PARTIAL_ON_STOP = True  # Save leftover audio (<30s) when Ctrl+C is pressed
MICROPHONE_FRAME_TIMEOUT_SECONDS = 10

def write_wav_file(filepath: str, audio_data: np.ndarray, sample_rate: int, channels: int) -> None:
    """Write a NumPy int16 audio array to a WAV file."""
    with wave.open(filepath, "wb") as wf:
        wf.setnchannels(channels)
        wf.setsampwidth(2)  # 2 bytes = 16-bit PCM (int16)
        wf.setframerate(sample_rate)
        wf.writeframes(audio_data.tobytes())

def writer_worker(
    audio_queue: queue.Queue,
    stop_event: threading.Event,
    sample_rate: int,
    channels: int,
    chunk_seconds: int,
    output_dir: str,
    save_partial: bool,
    transcription_queue: queue.Queue,
    session_id: Optional[str] = None,
    worker_errors: Optional[list] = None,
) -> None:
    """Continuously pull audio blocks from the queue and write 30-second WAV chunks."""
    try:
        os.makedirs(output_dir, exist_ok=True)
        target_samples = sample_rate * chunk_seconds
        buffered_blocks = []
        buffered_frames = 0
        file_index = 1
        audio_session_id = session_id or datetime.now().strftime("%Y%m%d_%H%M%S_%f")

        while not stop_event.is_set() or not audio_queue.empty():
            try:
                block = audio_queue.get(timeout=0.2)
            except queue.Empty:
                continue

            buffered_blocks.append(block)
            buffered_frames += len(block)
            audio_queue.task_done()

            while buffered_frames >= target_samples:
                buffered_audio = np.concatenate(buffered_blocks, axis=0)
                chunk = buffered_audio[:target_samples]
                remainder = buffered_audio[target_samples:]
                buffered_blocks = [remainder] if len(remainder) else []
                buffered_frames = len(remainder)

                filename = f"chunk_{file_index:04d}_{audio_session_id}.wav"
                filepath = os.path.join(output_dir, filename)

                write_wav_file(filepath, chunk, sample_rate, channels)
                transcription_queue.put(
                    (filepath, (file_index - 1) * chunk_seconds, chunk_seconds)
                )
                LOGGER.info("Audio chunk saved: %s", filename)
                file_index += 1

        if save_partial and buffered_frames > 0:
            buffer = np.concatenate(buffered_blocks, axis=0)
            duration = len(buffer) / sample_rate
            filename = f"chunk_{file_index:04d}_{audio_session_id}_partial.wav"
            filepath = os.path.join(output_dir, filename)
            write_wav_file(filepath, buffer, sample_rate, channels)
            transcription_queue.put(
                (filepath, (file_index - 1) * chunk_seconds, duration)
            )
            LOGGER.info("Final partial audio chunk saved: %s", filename)
    except Exception as error:
        LOGGER.exception("Audio chunk writer failed")
        if worker_errors is not None:
            worker_errors.append(error)
        stop_event.set()


def recode_audio_and_build_30s_chunks(
    transcription_queue: queue.Queue,
    transcription_thread: threading.Thread,
    stop_event: Optional[threading.Event] = None,
    pause_event: Optional[threading.Event] = None,
    on_started: Optional[Callable[[], None]] = None,
    on_progress: Optional[Callable[[dict], None]] = None,
    session_id: Optional[str] = None,
    transcription_errors: Optional[list] = None,
) -> None:
    audio_queue: queue.Queue = queue.Queue()
    worker_errors = []
    capture_lock = threading.Lock()
    captured_frames = 0
    if stop_event is None:
        stop_event = threading.Event()

    def audio_callback(indata: np.ndarray, frames: int, _, status) -> None:
        nonlocal captured_frames
        if status:
            LOGGER.warning("Microphone stream reported an audio status: %s", status)
        # Put a copy of the incoming int16 frames into the queue
        if not stop_event.is_set() and not (
            pause_event is not None and pause_event.is_set()
        ):
            audio_queue.put(indata.copy())
            with capture_lock:
                captured_frames += frames

    os.makedirs(OUTPUT_DIR, exist_ok=True)

    worker = threading.Thread(
        target=writer_worker,
        args=(
            audio_queue,
            stop_event,
            SAMPLE_RATE,
            CHANNELS,
            CHUNK_SECONDS,
            OUTPUT_DIR,
            SAVE_PARTIAL_ON_STOP,
            transcription_queue,
            session_id,
            worker_errors,
        ),
    )
    worker.start()

    LOGGER.info("Microphone capture started; chunk duration=%s seconds", CHUNK_SECONDS)

    try:
        last_audio_at = time.monotonic()
        last_progress_at = 0.0
        last_reported_frames = 0
        with sd.InputStream(
            samplerate=SAMPLE_RATE,
            channels=CHANNELS,
            dtype="int16",
            callback=audio_callback,
        ):
            if on_started is not None:
                on_started()
            while not stop_event.is_set():
                if not worker.is_alive():
                    raise RuntimeError("Audio writer stopped unexpectedly.")
                if not transcription_thread.is_alive():
                    if transcription_errors:
                        error = transcription_errors[0]
                        raise RuntimeError(
                            "Transcription worker failed "
                            f"({type(error).__name__}): {error}"
                        ) from error
                    raise RuntimeError("Transcription worker stopped unexpectedly.")
                now = time.monotonic()
                if pause_event is not None and pause_event.is_set():
                    last_audio_at = now
                else:
                    with capture_lock:
                        current_frames = captured_frames
                    if current_frames > last_reported_frames:
                        last_audio_at = now
                        last_reported_frames = current_frames
                        if (
                            on_progress is not None
                            and now - last_progress_at >= 5
                        ):
                            captured_seconds = current_frames / SAMPLE_RATE
                            on_progress(
                                {
                                    "component": "service",
                                    "service": "microphone",
                                    "state": "online",
                                    "message": (
                                        "Microphone is receiving audio; "
                                        f"{captured_seconds:.0f} seconds captured."
                                    ),
                                }
                            )
                            on_progress(
                                {
                                    "component": "stage",
                                    "stage": "capturing_audio",
                                    "message": (
                                        "Microphone audio is being captured. "
                                        f"{captured_seconds:.0f} seconds captured; "
                                        f"transcription starts with a {CHUNK_SECONDS}-second chunk."
                                    ),
                                }
                            )
                            last_progress_at = now
                    elif now - last_audio_at >= MICROPHONE_FRAME_TIMEOUT_SECONDS:
                        if current_frames:
                            message = (
                                "The microphone stopped delivering audio frames. "
                                "Check the selected input device and microphone permissions."
                            )
                        else:
                            message = (
                                "The microphone opened but delivered no audio frames. "
                                "Check the selected input device and microphone permissions."
                            )
                        if on_progress is not None:
                            on_progress(
                                {
                                    "component": "service",
                                    "service": "microphone",
                                    "state": "error",
                                    "message": message,
                                }
                            )
                            on_progress(
                                {
                                    "component": "stage",
                                    "stage": "microphone_error",
                                    "message": message,
                                }
                            )
                        raise RuntimeError(message)
                stop_event.wait(0.5)
    except KeyboardInterrupt:
        print("\nStopping recording...")
    finally:
        stop_event.set()
        worker.join()
        LOGGER.info("Microphone capture stopped")
    if worker_errors:
        error = worker_errors[0]
        raise RuntimeError(
            f"Audio chunk writer failed ({type(error).__name__}): {error}"
        ) from error