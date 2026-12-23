import json
import threading
from types import SimpleNamespace

from backend import app as app_module


class FakeMarkdownClient:
    def __init__(self):
        self.requests = []
        self.chat = SimpleNamespace(
            completions=SimpleNamespace(create=self.create)
        )

    def create(self, **request):
        self.requests.append(request)
        return SimpleNamespace(
            choices=[
                SimpleNamespace(
                    message=SimpleNamespace(
                        content="## Electricity\n\n- Current is charge flow."
                    )
                )
            ]
        )

    def close(self):
        pass


def test_transcript_flows_directly_to_incremental_markdown_builder(
    tmp_path,
    monkeypatch,
):
    pipeline = app_module._load_lecture_pipeline()
    monkeypatch.setattr(pipeline, "PROJECT_ROOT", str(tmp_path))
    client = FakeMarkdownClient()
    monkeypatch.setattr(pipeline, "create_markdown_client", lambda: client)
    chunk = {
        "chunk_id": 1,
        "timestamp": "00:00-00:30",
        "audio_file": "chunk_0001.wav",
        "transcript": "The lecturer explains that current is charge flow.",
        "previous_chunk_context": {"chunk_id": None, "text_tail": ""},
        "transcription_quality": {"review_recommended": False, "flags": []},
        "transcript_segments": [],
    }

    def fake_transcription(
        on_transcript,
        stop_event,
        on_started,
        session_id,
        pause_event=None,
        on_progress=None,
    ):
        on_started()
        on_transcript(chunk)

    monkeypatch.setattr(pipeline, "run_live_transcription", fake_transcription)
    notes_path = tmp_path / "notes" / "lecture_test.md"
    notes_path.parent.mkdir()
    notes_path.write_text("# Lecture Notes\n", encoding="utf-8")
    progress = []

    pipeline.run_pipeline(
        stop_event=threading.Event(),
        session_id="test",
        notes_path=str(notes_path),
        on_status=lambda status: None,
        on_progress=progress.append,
        title="Electricity",
    )

    notes = notes_path.read_text(encoding="utf-8")
    assert "## Electricity" in notes
    assert "- Current is charge flow." in notes
    assert len(client.requests) == 1
    request_payload = json.loads(client.requests[0]["messages"][1]["content"])
    assert request_payload["transcript"] == chunk["transcript"]
    assert request_payload["lecture_context"]["lecture_title"] == "Electricity"
    assert request_payload["lecture_context"]["recent_notes"] == "# Lecture Notes\n"
    assert "understanding" not in request_payload
    assert all(
        event.get("component") != "understanding_agent"
        for event in progress
    )
    note_states = [
        event["state"]
        for event in progress
        if event["component"] == "note_building_agent"
    ]
    assert note_states == ["ready", "queued", "processing", "updated", "stopped"]

    context_path = tmp_path / "lectures" / "lecture_test.json"
    context = json.loads(context_path.read_text(encoding="utf-8"))
    assert context["chunks"][0]["transcript"] == chunk["transcript"]
    assert context["chunks"][0]["status"] == "processed"
    assert context["chunks"][0]["note_status"] == "updated"
    assert "understanding" not in context["chunks"][0]
