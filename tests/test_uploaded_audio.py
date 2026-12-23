import threading
import wave

import numpy as np

from backend import audio_to_text


def test_uploaded_audio_is_chunked_and_transcribed_through_shared_worker(
    tmp_path,
    monkeypatch,
):
    source_path = tmp_path / "source.wav"
    with wave.open(str(source_path), "wb") as audio_file:
        audio_file.setnchannels(1)
        audio_file.setsampwidth(2)
        audio_file.setframerate(16000)
        audio_file.writeframes(np.zeros(16000, dtype=np.int16).tobytes())

    output_dir = tmp_path / "recordings"
    monkeypatch.setattr(audio_to_text, "OUTPUT_DIR", str(output_dir))
    monkeypatch.setattr(audio_to_text, "load_whisper_model", lambda: object())
    monkeypatch.setattr(
        audio_to_text,
        "transcribe_audio_chunk",
        lambda audio_path, model: {
            "transcript": "A one-second lecture.",
            "segments": [
                {
                    "segment_id": 0,
                    "start": 0.1,
                    "end": 0.9,
                    "transcript_start": 0,
                    "transcript_end": 21,
                    "avg_logprob": -0.2,
                    "no_speech_prob": 0.1,
                    "compression_ratio": 1.0,
                }
            ],
            "quality": {
                "language": "en",
                "language_probability": 0.99,
                "flags": [],
                "review_recommended": False,
            },
        },
    )
    chunks = []

    audio_to_text.run_uploaded_transcription(
        str(source_path),
        "test-session",
        on_transcript=chunks.append,
        stop_event=threading.Event(),
    )

    assert len(chunks) == 1
    assert chunks[0]["transcript"] == "A one-second lecture."
    assert chunks[0]["timestamp"] == "00:00-00:01"
    assert (output_dir / "transcript_test-session.txt").read_text(
        encoding="utf-8"
    ).find("A one-second lecture.") >= 0
    assert list(output_dir.glob("chunk_*.wav"))


def test_faster_whisper_decoder_works_with_the_pinned_pyav_api(tmp_path):
    from faster_whisper.audio import decode_audio

    source_path = tmp_path / "decoder-compatibility.wav"
    with wave.open(str(source_path), "wb") as audio_file:
        audio_file.setnchannels(1)
        audio_file.setsampwidth(2)
        audio_file.setframerate(16000)
        audio_file.writeframes(np.zeros(1600, dtype=np.int16).tobytes())

    decoded = decode_audio(str(source_path), sampling_rate=16000)

    assert decoded.shape == (1600,)
