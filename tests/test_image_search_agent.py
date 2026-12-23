import json

import pytest

from backend import image_search_agent
from backend.image_search_agent import ImageSearchError, search_images


def test_pixabay_results_are_relevant_and_cached_for_24_hours(
    monkeypatch,
    tmp_path,
):
    class Response:
        def raise_for_status(self):
            return None

        def json(self):
            return {
                "hits": [
                    {
                        "id": 123,
                        "tags": "electric circuit wires",
                        "webformatURL": "https://pixabay.com/get/circuit.jpg",
                        "pageURL": "https://pixabay.com/photos/electric-circuit-123/",
                        "user": "A. Creator",
                    },
                    {
                        "id": 456,
                        "tags": "sunset ocean",
                        "webformatURL": "https://pixabay.com/get/ocean.jpg",
                        "pageURL": "https://pixabay.com/photos/ocean-456/",
                        "user": "Other",
                    },
                    {
                        "id": 789,
                        "tags": "electric circuit",
                        "webformatURL": "javascript:alert(1)",
                        "pageURL": "https://pixabay.com/photos/bad-789/",
                        "user": "Bad URL",
                    },
                ]
            }

    calls = []

    def fake_get(url, params, timeout):
        calls.append((url, params, timeout))
        return Response()

    monkeypatch.setattr(image_search_agent.requests, "get", fake_get)
    monkeypatch.setattr(
        image_search_agent,
        "CACHE_FILE",
        str(tmp_path / "cache.json"),
    )
    monkeypatch.setenv("PIXABAY_API_KEY", "test-key")
    clock = [1_000.0]
    monkeypatch.setattr(image_search_agent.time, "time", lambda: clock[0])

    results = search_images("electric circuit", limit=3)
    cached_results = search_images("Electric circuit", limit=3)

    assert len(results) == 1
    assert results == cached_results
    assert results[0]["id"] == "123"
    assert results[0]["source"]["creator"] == "A. Creator"
    assert results[0]["source"]["license"] == "Pixabay Content License"
    assert results[0]["source"]["source_url"].startswith("https://pixabay.com/")
    assert len(calls) == 1
    assert calls[0][1]["q"] == "electric circuit"
    assert calls[0][1]["key"] == "test-key"
    cache = json.loads((tmp_path / "cache.json").read_text(encoding="utf-8"))
    assert cache["electric circuit"]["results"]
    clock[0] += image_search_agent.CACHE_TTL_SECONDS
    search_images("electric circuit", limit=3)
    assert len(calls) == 2


def test_pixabay_errors_are_explicit_and_search_inputs_are_bounded(monkeypatch):
    monkeypatch.setattr(
        image_search_agent.requests,
        "get",
        lambda *args, **kwargs: (_ for _ in ()).throw(
            image_search_agent.requests.Timeout("timeout")
        ),
    )
    with pytest.raises(ValueError):
        search_images(" ")
    with pytest.raises(ValueError):
        search_images("valid", limit=11)
    monkeypatch.setenv("PIXABAY_API_KEY", "test-key")
    with pytest.raises(ImageSearchError):
        search_images("valid")


def test_pixabay_download_validates_url_and_image_content(monkeypatch):
    with pytest.raises(ImageSearchError):
        image_search_agent.download_image("https://example.com/image.png")

    class Response:
        status_code = 200
        url = "https://pixabay.com/get/image.png"
        headers = {
            "Content-Type": "image/png",
            "Content-Length": str(len(b"\x89PNG\r\n\x1a\n")),
        }

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return None

        def raise_for_status(self):
            return None

        def iter_content(self, chunk_size):
            return iter((b"\x89PNG\r\n\x1a\n",))

    monkeypatch.setattr(
        image_search_agent.requests,
        "get",
        lambda *args, **kwargs: Response(),
    )
    image_bytes, extension = image_search_agent.download_image(
        "https://pixabay.com/get/image.png"
    )
    assert image_bytes == b"\x89PNG\r\n\x1a\n"
    assert extension == ".png"
