"""Pixabay image search with a persistent 24-hour cache and local downloads."""

import hashlib
import json
import os
import re
import tempfile
import threading
import time
from typing import Any
from urllib.parse import urlparse

import requests
from dotenv import load_dotenv

try:
    from .logging_config import LOGGER
except ImportError:
    from logging_config import LOGGER


BACKEND_DIR = os.path.dirname(os.path.abspath(__file__))
PROJECT_ROOT = os.path.dirname(BACKEND_DIR)
load_dotenv(os.path.join(BACKEND_DIR, ".env"))

PIXABAY_API_URL = "https://pixabay.com/api/"
CACHE_FILE = os.path.join(PROJECT_ROOT, "recordings", ".pixabay_search_cache.json")
CACHE_TTL_SECONDS = 24 * 60 * 60
MAX_CACHE_ENTRIES = 100
MAX_IMAGE_BYTES = 8 * 1024 * 1024
ALLOWED_IMAGE_TYPES = {
    "image/jpeg": ".jpg",
    "image/png": ".png",
    "image/webp": ".webp",
}
_CACHE_LOCK = threading.RLock()
_WORD_PATTERN = re.compile(r"[a-z0-9]{2,}", re.IGNORECASE)
_STOP_WORDS = {
    "about",
    "after",
    "and",
    "diagram",
    "educational",
    "from",
    "image",
    "illustration",
    "into",
    "showing",
    "the",
    "through",
    "with",
}


class ImageSearchError(RuntimeError):
    pass


def _https_pixabay_url(value: Any) -> bool:
    if not isinstance(value, str):
        return False
    try:
        parsed = urlparse(value)
        hostname = (parsed.hostname or "").lower()
        port = parsed.port
    except ValueError:
        return False
    return (
        parsed.scheme == "https"
        and (hostname == "pixabay.com" or hostname.endswith(".pixabay.com"))
        and port in (None, 443)
    )


def _cache_key(query: str) -> str:
    return " ".join(query.casefold().split())


def _read_cache() -> dict[str, Any]:
    try:
        with open(CACHE_FILE, "r", encoding="utf-8") as cache_file:
            cache = json.load(cache_file)
    except FileNotFoundError:
        return {}
    except (OSError, json.JSONDecodeError) as error:
        raise ImageSearchError("Pixabay search cache could not be read") from error
    if not isinstance(cache, dict):
        raise ImageSearchError("Pixabay search cache has an invalid format")
    return cache


def _write_cache(cache: dict[str, Any]) -> None:
    cache_directory = os.path.dirname(os.path.abspath(CACHE_FILE))
    os.makedirs(cache_directory, exist_ok=True)
    file_descriptor, temporary_path = tempfile.mkstemp(
        prefix=".pixabay-search-",
        suffix=".tmp",
        dir=cache_directory,
    )
    try:
        with os.fdopen(file_descriptor, "w", encoding="utf-8") as cache_file:
            json.dump(cache, cache_file, ensure_ascii=False)
            cache_file.write("\n")
        os.replace(temporary_path, CACHE_FILE)
    except OSError as error:
        raise ImageSearchError("Pixabay search cache could not be saved") from error
    finally:
        if os.path.exists(temporary_path):
            try:
                os.remove(temporary_path)
            except OSError:
                LOGGER.warning("Could not remove temporary Pixabay cache file")


def _search_pixabay(query: str, api_key: str) -> list[dict[str, Any]]:
    try:
        response = requests.get(
            PIXABAY_API_URL,
            params={
                "key": api_key,
                "q": query,
                "image_type": "all",
                "safesearch": "true",
                "order": "popular",
                "per_page": 12,
            },
            timeout=10,
        )
        response.raise_for_status()
        payload = response.json()
    except (requests.RequestException, ValueError) as error:
        raise ImageSearchError("Pixabay image search failed") from error

    if not isinstance(payload, dict) or not isinstance(payload.get("hits"), list):
        raise ImageSearchError("Pixabay returned an unexpected response")

    results = []
    for hit in payload["hits"]:
        if not isinstance(hit, dict):
            continue
        image_url = hit.get("webformatURL")
        source_url = hit.get("pageURL")
        if not (_https_pixabay_url(image_url) and _https_pixabay_url(source_url)):
            continue
        creator = hit.get("user")
        tags = hit.get("tags")
        results.append(
            {
                "id": str(hit.get("id", "")),
                "title": tags if isinstance(tags, str) else "",
                "url": image_url,
                "alt_text": tags if isinstance(tags, str) else query,
                "source": {
                    "provider": "Pixabay",
                    "creator": creator.strip() if isinstance(creator, str) else "",
                    "license": "Pixabay Content License",
                    "source_url": source_url,
                },
            }
        )
    return results


def _relevance_score(query: str, result: dict[str, Any]) -> float:
    query_words = {
        word.casefold()
        for word in _WORD_PATTERN.findall(query)
        if word.casefold() not in _STOP_WORDS
    }
    if not query_words:
        return 0
    candidate_text = " ".join(
        (
            str(result.get("title", "")),
            str(result.get("alt_text", "")),
        )
    ).casefold()
    candidate_words = set(_WORD_PATTERN.findall(candidate_text))
    return len(query_words & candidate_words) / len(query_words)


def search_images(query: str, limit: int = 5) -> list[dict[str, Any]]:
    if not isinstance(query, str) or not query.strip() or len(query) > 100:
        raise ValueError("query must be a non-empty string of at most 100 characters")
    if type(limit) is not int or not 1 <= limit <= 10:
        raise ValueError("limit must be an integer from 1 to 10")

    api_key = os.environ.get("PIXABAY_API_KEY") or os.environ.get("Pixabay_API")
    if not api_key:
        raise ImageSearchError("Pixabay API key is not configured in backend/.env")

    normalized_query = " ".join(query.split())
    key = _cache_key(normalized_query)
    now = time.time()
    with _CACHE_LOCK:
        cache = _read_cache()
        entry = cache.get(key)
        if (
            isinstance(entry, dict)
            and isinstance(entry.get("cached_at"), (int, float))
            and now - entry["cached_at"] < CACHE_TTL_SECONDS
            and isinstance(entry.get("results"), list)
        ):
            results = entry["results"]
        else:
            results = _search_pixabay(normalized_query, api_key)
            cache[key] = {"cached_at": now, "results": results}
            valid_entries = {
                cache_key: cache_entry
                for cache_key, cache_entry in cache.items()
                if isinstance(cache_entry, dict)
                and isinstance(cache_entry.get("cached_at"), (int, float))
                and now - cache_entry["cached_at"] < CACHE_TTL_SECONDS
            }
            if len(valid_entries) > MAX_CACHE_ENTRIES:
                valid_entries = dict(
                    sorted(
                        valid_entries.items(),
                        key=lambda item: item[1]["cached_at"],
                        reverse=True,
                    )[:MAX_CACHE_ENTRIES]
                )
            _write_cache(valid_entries)

    ranked_results = sorted(
        (
            result
            for result in results
            if isinstance(result, dict)
            and _relevance_score(normalized_query, result) >= 0.25
        ),
        key=lambda result: _relevance_score(normalized_query, result),
        reverse=True,
    )
    return ranked_results[:limit]


def download_image(image_url: str) -> tuple[bytes, str]:
    if not _https_pixabay_url(image_url):
        raise ImageSearchError("Pixabay returned an unsafe image URL")
    try:
        with requests.get(
            image_url,
            timeout=10,
            stream=True,
            allow_redirects=False,
        ) as response:
            if 300 <= response.status_code < 400:
                raise ImageSearchError("Pixabay redirected the image download")
            response.raise_for_status()
            if not _https_pixabay_url(response.url):
                raise ImageSearchError("Pixabay redirected to an unsafe image URL")
            content_type = response.headers.get("Content-Type", "").split(";", 1)[0].lower()
            extension = ALLOWED_IMAGE_TYPES.get(content_type)
            if extension is None:
                raise ImageSearchError("Pixabay returned an unsupported image format")
            content_length = response.headers.get("Content-Length")
            if content_length and int(content_length) > MAX_IMAGE_BYTES:
                raise ImageSearchError("Pixabay image exceeds the 8 MB size limit")
            image_bytes = bytearray()
            for chunk in response.iter_content(chunk_size=64 * 1024):
                if not chunk:
                    continue
                image_bytes.extend(chunk)
                if len(image_bytes) > MAX_IMAGE_BYTES:
                    raise ImageSearchError("Pixabay image exceeds the 8 MB size limit")
    except (requests.RequestException, ValueError) as error:
        raise ImageSearchError("Pixabay image download failed") from error
    if not image_bytes:
        raise ImageSearchError("Pixabay returned an empty image")
    image = bytes(image_bytes)
    if extension == ".jpg" and not image.startswith(b"\xff\xd8\xff"):
        raise ImageSearchError("Pixabay returned an invalid JPEG image")
    if extension == ".png" and not image.startswith(b"\x89PNG\r\n\x1a\n"):
        raise ImageSearchError("Pixabay returned an invalid PNG image")
    if extension == ".webp" and not (
        len(image) >= 12 and image[:4] == b"RIFF" and image[8:12] == b"WEBP"
    ):
        raise ImageSearchError("Pixabay returned an invalid WebP image")
    return image, extension
