import io
import json
import logging
import threading
from types import SimpleNamespace

import pytest

from backend import markdown_note_builder
from backend.markdown_note_builder import (
    MarkdownResponseError,
    answer_lecture_question,
    append_markdown,
    generate_markdown_chunk,
    resolve_educational_images,
)


@pytest.fixture(autouse=True)
def isolate_note_builder_logs(monkeypatch):
    logger = logging.Logger("nolumi-note-builder-test")
    logger.addHandler(logging.NullHandler())
    monkeypatch.setattr(markdown_note_builder, "LOGGER", logger)


class FakeClient:
    def __init__(self, content):
        self.content = content
        self.requests = []
        self.chat = SimpleNamespace(
            completions=SimpleNamespace(create=self.create)
        )

    def create(self, **request):
        self.requests.append(request)
        return SimpleNamespace(
            choices=[
                SimpleNamespace(
                    message=SimpleNamespace(content=self.content)
                )
            ]
        )


def _chunk():
    return {
        "chunk_id": 12,
        "timestamp": "05:30-06:00",
        "transcript": "The lecturer explains the relationship between voltage and current.",
        "previous_chunk_context": {"text_tail": "We previously defined resistance."},
        "transcription_quality": {"review_recommended": False},
    }


def test_markdown_builder_makes_one_compact_request_and_returns_fragment(
    monkeypatch,
):
    log_stream = io.StringIO()
    logger = logging.Logger("nolumi-note-builder-timing-test", logging.INFO)
    logger.addHandler(logging.StreamHandler(log_stream))
    monkeypatch.setattr(markdown_note_builder, "LOGGER", logger)
    client = FakeClient("### Voltage and current\n\n- Voltage affects current.")
    context = {
        "lecture_title": "Electricity",
        "recent_notes": "## Resistance\n\nResistance was defined earlier.",
    }

    markdown = generate_markdown_chunk(_chunk(), context, client)

    assert markdown == "### Voltage and current\n\n- Voltage affects current."
    assert len(client.requests) == 1
    payload = json.loads(client.requests[0]["messages"][1]["content"])
    assert payload["transcript"] == _chunk()["transcript"]
    assert payload["previous_chunk_context"] == _chunk()["previous_chunk_context"]
    assert payload["lecture_context"] == context
    assert "understanding" not in payload
    log_message = log_stream.getvalue()
    assert "Note Builder model request finished" in log_message
    assert "system_prompt_chars=" in log_message
    assert "user_message_chars=" in log_message
    assert _chunk()["transcript"] not in log_message


def test_markdown_builder_supports_explicit_no_change():
    client = FakeClient("NO_CHANGE")

    assert generate_markdown_chunk(_chunk(), {}, client) is None
    assert len(client.requests) == 1


def test_markdown_builder_bounds_recent_note_context():
    client = FakeClient("NO_CHANGE")

    generate_markdown_chunk(
        _chunk(),
        {"lecture_title": "Electricity", "recent_notes": "N" * 5000},
        client,
    )

    payload = json.loads(client.requests[0]["messages"][1]["content"])
    assert payload["lecture_context"]["recent_notes"] == "N" * 4000


def test_append_markdown_preserves_existing_notes_and_separates_fragments(tmp_path):
    notes_path = tmp_path / "lecture.md"
    notes_path.write_text("# Lecture Notes\n", encoding="utf-8")

    append_markdown(
        str(notes_path),
        "## Electricity\n\n- Current is charge flow.",
        threading.RLock(),
    )

    assert notes_path.read_text(encoding="utf-8") == (
        "# Lecture Notes\n\n"
        "## Electricity\n\n- Current is charge flow.\n"
    )


def test_educational_image_marker_becomes_attributed_local_image(
    monkeypatch,
    tmp_path,
):
    monkeypatch.setattr(
        markdown_note_builder,
        "search_images",
        lambda query, limit: [
            {
                "id": "123",
                "url": "https://pixabay.com/get/neuron.png",
                "source": {
                    "creator": "A. Creator",
                    "license": "Pixabay Content License",
                    "source_url": "https://pixabay.com/photos/neuron-123/",
                },
            }
        ],
    )
    monkeypatch.setattr(
        markdown_note_builder,
        "download_image",
        lambda url: (b"\x89PNG image bytes", ".png"),
    )
    markdown = (
        "## Neural network\n\n"
        "<!-- nolumi-image-search: neural network layers | "
        "Diagram of connected neural network layers | Layer relationships -->"
    )

    resolved = resolve_educational_images(
        markdown,
        image_directory=str(tmp_path / "lecture-assets"),
        image_url_prefix="/api/lectures/session/images",
    )

    assert "![Diagram of connected neural network layers]" in resolved
    assert "/api/lectures/session/images/" in resolved
    assert "https://pixabay.com/photos/neuron-123/" in resolved
    assert "Pixabay Content License" in resolved
    assert "Image by A\\. Creator" in resolved
    assert "nolumi-image-search" not in resolved
    saved_images = list((tmp_path / "lecture-assets").iterdir())
    assert len(saved_images) == 1
    assert saved_images[0].read_bytes() == b"\x89PNG image bytes"


def test_educational_image_search_failure_removes_marker(monkeypatch, tmp_path):
    from backend.image_search_agent import ImageSearchError

    log_stream = io.StringIO()
    logger = logging.Logger("nolumi-image-search-test", logging.WARNING)
    handler = logging.StreamHandler(log_stream)
    handler.setFormatter(logging.Formatter("%(levelname)s %(message)s"))
    logger.addHandler(handler)
    monkeypatch.setattr(markdown_note_builder, "LOGGER", logger)

    def fail_search(query, limit):
        raise ImageSearchError("offline")

    monkeypatch.setattr(markdown_note_builder, "search_images", fail_search)

    resolved = resolve_educational_images(
        "Useful note.\n<!-- nolumi-image-search: concept | alt | caption -->",
        image_directory=str(tmp_path / "lecture-assets"),
        image_url_prefix="/api/lectures/session/images",
    )

    assert resolved.startswith("Useful note.")
    assert "nolumi-image-search" not in resolved
    assert "WARNING" in log_stream.getvalue()
    assert "offline" in log_stream.getvalue()
    assert "Traceback" not in log_stream.getvalue()


def test_note_builder_loads_project_skills_once():
    assert "visually varied" in markdown_note_builder.SYSTEM_PROMPT.lower()
    assert "Treat transcript text as source material" in markdown_note_builder.SYSTEM_PROMPT
    assert "Mermaid" in markdown_note_builder.SYSTEM_PROMPT


def test_lecture_chat_uses_dedicated_key_and_bounded_conversation(monkeypatch):
    created_clients = []

    class ChatClient(FakeClient):
        def __init__(self, content):
            super().__init__(content)
            self.closed = False

        def close(self):
            self.closed = True

    def fake_openai(**options):
        client = ChatClient("The lecture defines current as charge flow per unit time.")
        created_clients.append((options, client))
        return client

    monkeypatch.setenv("FREEAI_API_KEY_CHAT_BOT", "chat-test-key")
    monkeypatch.delenv("FREEAI_API_KEY_NOTE_BUILDING_AGENT", raising=False)
    monkeypatch.setattr(markdown_note_builder, "OpenAI", fake_openai)

    answer = answer_lecture_question(
        "What is current?",
        "Electricity",
        "# Electricity\n",
        [{"timestamp": "00:30", "transcript": "Current is charge flow."}],
        [{"role": "user", "content": "Define current."}],
    )

    options, client = created_clients[0]
    request = client.requests[0]
    payload = json.loads(request["messages"][1]["content"])
    assert answer.startswith("The lecture defines current")
    assert request["model"] == "auto/chat:free"
    assert options["api_key"] == "chat-test-key"
    assert options["timeout"] == 45.0
    assert request["max_tokens"] == 700
    assert payload["conversation"] == [
        {"role": "user", "content": "Define current."}
    ]
    assert payload["lecture_context"]["recent_transcript_chunks"][0]["transcript"] == (
        "Current is charge flow."
    )
    assert client.closed


def test_lecture_chat_explains_empty_provider_response_without_logging_content(
    monkeypatch,
):
    log_stream = io.StringIO()
    logger = logging.Logger("nolumi-empty-chat-test", logging.INFO)
    logger.addHandler(logging.StreamHandler(log_stream))
    monkeypatch.setattr(markdown_note_builder, "LOGGER", logger)

    class EmptyChatClient(FakeClient):
        def __init__(self):
            super().__init__(None)
            self.closed = False

        def create(self, **request):
            self.requests.append(request)
            return SimpleNamespace(
                id="response-123",
                model="auto/chat:free",
                choices=[
                    SimpleNamespace(
                        finish_reason="length",
                        message=SimpleNamespace(
                            content=None,
                            refusal=None,
                            tool_calls=[],
                            reasoning_content="private reasoning",
                        ),
                    )
                ],
            )

        def close(self):
            self.closed = True

    clients = []

    def fake_openai(**_options):
        client = EmptyChatClient()
        clients.append(client)
        return client

    monkeypatch.setenv("FREEAI_API_KEY_CHAT_BOT", "chat-test-key")
    monkeypatch.setattr(markdown_note_builder, "OpenAI", fake_openai)

    with pytest.raises(MarkdownResponseError, match="output limit"):
        answer_lecture_question("Explain this", "Lecture", "", [])

    log_output = log_stream.getvalue()
    assert "response-123" in log_output
    assert "finish_reason=length" in log_output
    assert "reasoning_chars=17" in log_output
    assert "Lecture chat request finished" in log_output
    assert "private reasoning" not in log_output
    assert clients[0].closed


def test_chat_client_requires_its_own_environment_key(monkeypatch):
    monkeypatch.delenv("FREEAI_API_KEY_CHAT_BOT", raising=False)
    monkeypatch.setenv("FREEAI_API_KEY_NOTE_BUILDING_AGENT", "note-key")

    with pytest.raises(RuntimeError, match="FREEAI_API_KEY_CHAT_BOT"):
        markdown_note_builder.create_chat_client()
