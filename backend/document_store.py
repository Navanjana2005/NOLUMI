"""Persistence for structured NOLUMI editor documents."""

import json
import os
import re
import threading
import uuid
from copy import deepcopy
from datetime import datetime

try:
    from .logging_config import LOGGER
except ImportError:
    from logging_config import LOGGER


DOCUMENT_ID_PATTERN = re.compile(r"^[0-9a-f]{32}$")
DOCUMENT_FILENAME_PATTERN = re.compile(r"^document_([0-9a-f]{32})\.json$")
DOCUMENT_SCHEMA_VERSION = 1
MAX_DOCUMENT_BYTES = 2 * 1024 * 1024
MAX_DOCUMENT_NODES = 50_000
MAX_DOCUMENT_DEPTH = 64
MAX_VERSIONS = 30


class DocumentStoreError(Exception):
    """Base error for a document storage request."""


class DocumentValidationError(DocumentStoreError):
    """Raised when a caller sends invalid document data."""


class DocumentNotFoundError(DocumentStoreError):
    """Raised when a requested document or version does not exist."""


class DocumentConflictError(DocumentStoreError):
    """Raised when a document has changed since the caller loaded it."""


class DocumentStore:
    def __init__(self, directory):
        self.directory = os.path.abspath(directory)
        self._locks_guard = threading.Lock()
        self._locks = {}
        self._directory_lock = threading.RLock()

    def list_documents(self):
        if not os.path.isdir(self.directory):
            return []
        with self._directory_lock:
            filenames = sorted(
                filename
                for filename in os.listdir(self.directory)
                if DOCUMENT_FILENAME_PATTERN.fullmatch(filename)
            )
        documents = []
        for filename in filenames:
            document_id = DOCUMENT_FILENAME_PATTERN.fullmatch(filename).group(1)
            document = self.get_document(document_id)
            documents.append(
                {
                    "document_id": document["document_id"],
                    "lecture_id": document.get("lecture_id"),
                    "title": document["title"],
                    "version": document["version"],
                    "revision": document.get("revision", 0),
                    "created_at": document["created_at"],
                    "updated_at": document["updated_at"],
                }
            )
        return sorted(
            documents,
            key=lambda document: document["updated_at"],
            reverse=True,
        )

    def get_document(self, document_id):
        path = self._path(document_id)
        with self._lock_for(document_id):
            try:
                with open(path, "r", encoding="utf-8") as document_file:
                    document = json.load(document_file)
            except FileNotFoundError as error:
                raise DocumentNotFoundError("Document was not found.") from error
            except (OSError, json.JSONDecodeError) as error:
                raise DocumentStoreError(
                    "Document data could not be read."
                ) from error
        return self._normalize(document_id, document)

    def get_by_lecture(self, lecture_id):
        matches = [
            document
            for document in self._all_documents()
            if document.get("lecture_id") == lecture_id
        ]
        if len(matches) > 1:
            raise DocumentConflictError(
                "More than one document is linked to this lecture."
            )
        return matches[0] if matches else None

    def create_document(
        self,
        title,
        editor_doc,
        lecture_id=None,
        source_markdown_revision=None,
        source_markdown_offset=None,
    ):
        if lecture_id is not None:
            if not isinstance(lecture_id, str) or not re.fullmatch(
                r"[A-Za-z0-9_-]{1,128}", lecture_id
            ):
                raise DocumentValidationError("Lecture identifier is invalid.")
        validate_editor_doc(editor_doc)
        clean_title = _validate_title(title)
        _validate_optional_counter(
            source_markdown_revision,
            "Source Markdown revision",
        )
        _validate_optional_counter(source_markdown_offset, "Source Markdown offset")

        with self._directory_lock:
            if lecture_id is not None:
                existing = self.get_by_lecture(lecture_id)
                if existing is not None:
                    return existing, False
            os.makedirs(self.directory, exist_ok=True)
            document_id = uuid.uuid4().hex
            now = _timestamp()
            document = {
                "schema_version": DOCUMENT_SCHEMA_VERSION,
                "document_id": document_id,
                "lecture_id": lecture_id,
                "title": clean_title,
                "version": 1,
                "revision": 0,
                "user_modified": False,
                "source_markdown_revision": source_markdown_revision,
                "source_markdown_offset": source_markdown_offset,
                "created_at": now,
                "updated_at": now,
                "editor_doc": deepcopy(editor_doc),
                "operation_history": [],
                "revision_suggestions": [],
                "versions": [
                    {
                        "version": 1,
                        "title": clean_title,
                        "created_at": now,
                        "editor_doc": deepcopy(editor_doc),
                    }
                ],
            }
            self._write(document)
        return document, True

    def save_document(
        self,
        document_id,
        expected_revision,
        title,
        editor_doc,
    ):
        path = self._path(document_id)
        clean_title = _validate_title(title)
        validate_editor_doc(editor_doc)
        if type(expected_revision) is not int or expected_revision < 0:
            raise DocumentValidationError("Document revision is invalid.")

        with self._lock_for(document_id):
            document = self._read_path(path, document_id)
            revision = document.get("revision", 0)
            if revision != expected_revision:
                raise DocumentConflictError(
                    f"Document changed since it was loaded (current revision {revision})."
                )
            document["title"] = clean_title
            document["editor_doc"] = deepcopy(editor_doc)
            document["revision"] = revision + 1
            document["user_modified"] = True
            document["updated_at"] = _timestamp()
            history = document.setdefault("operation_history", [])
            history.append(
                {
                    "revision": document["revision"],
                    "origin": "user",
                    "operation": "update",
                    "created_at": document["updated_at"],
                }
            )
            del history[:-100]
            self._write(document)
        return document

    def append_ai_nodes(
        self,
        document_id,
        expected_revision,
        expected_source_markdown_revision,
        source_markdown_offset,
        new_source_markdown_revision,
        new_markdown_offset,
        nodes,
    ):
        path = self._path(document_id)
        if type(expected_revision) is not int or expected_revision < 0:
            raise DocumentValidationError("Document revision is invalid.")
        if (
            type(expected_source_markdown_revision) is not int
            or expected_source_markdown_revision < 0
            or type(new_source_markdown_revision) is not int
            or new_source_markdown_revision <= expected_source_markdown_revision
        ):
            raise DocumentValidationError("Source Markdown revision must advance.")
        if type(source_markdown_offset) is not int or source_markdown_offset < 0:
            raise DocumentValidationError("Source Markdown offset is invalid.")
        if type(new_markdown_offset) is not int or new_markdown_offset <= source_markdown_offset:
            raise DocumentValidationError("Source Markdown offset must advance.")
        if not isinstance(nodes, list) or not nodes:
            raise DocumentValidationError("AI update must contain document nodes.")

        with self._lock_for(document_id):
            document = self._read_path(path, document_id)
            if document.get("revision", 0) != expected_revision:
                raise DocumentConflictError(
                    f"Document changed since it was loaded (current revision {document.get('revision', 0)})."
                )
            if (
                document.get("source_markdown_revision")
                != expected_source_markdown_revision
                or document.get("source_markdown_offset") != source_markdown_offset
            ):
                raise DocumentConflictError(
                    "AI note source changed since the document was synchronized."
                )
            old_content = document["editor_doc"].get("content", [])
            next_editor_doc = {
                **document["editor_doc"],
                "content": deepcopy(old_content) + deepcopy(nodes),
            }
            validate_editor_doc(next_editor_doc)
            document["editor_doc"] = next_editor_doc
            document["source_markdown_revision"] = new_source_markdown_revision
            document["source_markdown_offset"] = new_markdown_offset
            document["revision"] = expected_revision + 1
            document["updated_at"] = _timestamp()
            history = document.setdefault("operation_history", [])
            history.append(
                {
                    "revision": document["revision"],
                    "origin": "ai",
                    "operation": "append",
                    "created_at": document["updated_at"],
                }
            )
            del history[:-100]
            self._write(document)
        return document

    def create_version(self, document_id, expected_revision):
        path = self._path(document_id)
        if type(expected_revision) is not int or expected_revision < 0:
            raise DocumentValidationError("Document revision is invalid.")
        with self._lock_for(document_id):
            document = self._read_path(path, document_id)
            if document.get("revision", 0) != expected_revision:
                current = document.get("revision", 0)
                raise DocumentConflictError(
                    f"Document changed since it was loaded (current revision {current})."
                )
            version = document.get("version", 1) + 1
            now = _timestamp()
            document["version"] = version
            document["updated_at"] = now
            document.setdefault("versions", []).append(
                {
                    "version": version,
                    "title": document["title"],
                    "created_at": now,
                    "editor_doc": deepcopy(document["editor_doc"]),
                }
            )
            document["versions"] = document["versions"][-MAX_VERSIONS:]
            self._write(document)
        return document

    def list_versions(self, document_id):
        document = self.get_document(document_id)
        return [
            {
                "version": version["version"],
                "title": version["title"],
                "created_at": version["created_at"],
            }
            for version in document.get("versions", [])
            if isinstance(version, dict)
            and type(version.get("version")) is int
            and isinstance(version.get("title"), str)
            and isinstance(version.get("created_at"), str)
        ]

    def restore_version(self, document_id, version_number, expected_revision):
        path = self._path(document_id)
        if type(expected_revision) is not int or expected_revision < 0:
            raise DocumentValidationError("Document revision is invalid.")
        with self._lock_for(document_id):
            document = self._read_path(path, document_id)
            revision = document.get("revision", 0)
            if revision != expected_revision:
                raise DocumentConflictError(
                    f"Document changed since it was loaded (current revision {revision})."
                )
            snapshot = next(
                (
                    version
                    for version in document.get("versions", [])
                    if isinstance(version, dict)
                    and version.get("version") == version_number
                ),
                None,
            )
            if snapshot is None:
                raise DocumentNotFoundError("Document version was not found.")
            if (
                document["editor_doc"] == snapshot.get("editor_doc")
                and document["title"] == snapshot.get("title")
            ):
                return document

            now = _timestamp()
            version = document.get("version", 1) + 1
            document["title"] = snapshot["title"]
            document["editor_doc"] = deepcopy(snapshot["editor_doc"])
            document["version"] = version
            document["revision"] = revision + 1
            document["user_modified"] = True
            document["updated_at"] = now
            document.setdefault("versions", []).append(
                {
                    "version": version,
                    "title": document["title"],
                    "created_at": now,
                    "editor_doc": deepcopy(document["editor_doc"]),
                }
            )
            document["versions"] = document["versions"][-MAX_VERSIONS:]
            history = document.setdefault("operation_history", [])
            history.append(
                {
                    "revision": document["revision"],
                    "origin": "user",
                    "operation": "restore",
                    "restored_version": version_number,
                    "created_at": now,
                }
            )
            del history[:-100]
            self._write(document)
        return document

    def delete_document(self, document_id):
        path = self._path(document_id)
        with self._lock_for(document_id):
            try:
                os.remove(path)
            except FileNotFoundError as error:
                raise DocumentNotFoundError("Document was not found.") from error
            except OSError as error:
                raise DocumentStoreError("Document could not be deleted.") from error

    def delete_by_lecture(self, lecture_id):
        document = self.get_by_lecture(lecture_id)
        if document is not None:
            self.delete_document(document["document_id"])

    def _all_documents(self):
        if not os.path.isdir(self.directory):
            return []
        with self._directory_lock:
            filenames = sorted(
                filename
                for filename in os.listdir(self.directory)
                if DOCUMENT_FILENAME_PATTERN.fullmatch(filename)
            )
        return [
            self.get_document(DOCUMENT_FILENAME_PATTERN.fullmatch(filename).group(1))
            for filename in filenames
        ]

    def _normalize(self, document_id, document):
        if (
            isinstance(document, dict)
            and document.get("document_id") == f"document_{document_id}"
        ):
            document = deepcopy(document)
            legacy_editor_doc = document.get("editor_doc")
            legacy_sections = (
                legacy_editor_doc.get("content", [])
                if isinstance(legacy_editor_doc, dict)
                else []
            )
            user_modified = any(
                bool((section.get("attrs") or {}).get("user_modified"))
                for section in legacy_sections
                if isinstance(section, dict)
            )
            document["document_id"] = document_id
            document["editor_doc"] = _migrate_legacy_editor_doc(document)
            document["revision"] = 0
            document["user_modified"] = user_modified
            document["source_markdown_revision"] = None
            document["source_markdown_offset"] = None
            document["versions"] = []

        if (
            not isinstance(document, dict)
            or document.get("schema_version") != DOCUMENT_SCHEMA_VERSION
            or document.get("document_id") != document_id
            or not isinstance(document.get("title"), str)
            or not isinstance(document.get("created_at"), str)
            or not isinstance(document.get("updated_at"), str)
            or type(document.get("version")) is not int
            or document.get("version") < 1
        ):
            raise DocumentStoreError("Document data has an unsupported format.")
        try:
            validate_editor_doc(document.get("editor_doc"))
        except DocumentValidationError as error:
            raise DocumentStoreError(
                "Stored editor document is invalid."
            ) from error
        document.setdefault("revision", 0)
        document.setdefault("user_modified", False)
        document.setdefault("source_markdown_revision", None)
        document.setdefault("source_markdown_offset", None)
        document.setdefault("operation_history", [])
        document.setdefault("revision_suggestions", [])
        document.setdefault("versions", [])
        if (
            type(document["revision"]) is not int
            or document["revision"] < 0
            or not isinstance(document["user_modified"], bool)
            or not isinstance(document["operation_history"], list)
            or not isinstance(document["revision_suggestions"], list)
            or not isinstance(document["versions"], list)
        ):
            raise DocumentStoreError("Document metadata is invalid.")
        try:
            _validate_optional_counter(
                document["source_markdown_revision"],
                "Source Markdown revision",
            )
            _validate_optional_counter(
                document["source_markdown_offset"],
                "Source Markdown offset",
            )
        except DocumentValidationError as error:
            raise DocumentStoreError("Document source metadata is invalid.") from error
        if not document["versions"]:
            document["versions"] = [
                {
                    "version": document["version"],
                    "title": document["title"],
                    "created_at": document["created_at"],
                    "editor_doc": deepcopy(document["editor_doc"]),
                }
            ]
        for version in document["versions"]:
            if (
                not isinstance(version, dict)
                or type(version.get("version")) is not int
                or version["version"] < 1
                or not isinstance(version.get("title"), str)
                or not isinstance(version.get("created_at"), str)
            ):
                raise DocumentStoreError("Document version metadata is invalid.")
            try:
                validate_editor_doc(version.get("editor_doc"))
            except DocumentValidationError as error:
                raise DocumentStoreError("Stored document version is invalid.") from error
        return document

    def _read_path(self, path, document_id):
        try:
            with open(path, "r", encoding="utf-8") as document_file:
                document = json.load(document_file)
        except FileNotFoundError as error:
            raise DocumentNotFoundError("Document was not found.") from error
        except (OSError, json.JSONDecodeError) as error:
            raise DocumentStoreError("Document data could not be read.") from error
        return self._normalize(document_id, document)

    def _write(self, document):
        path = self._path(document["document_id"])
        os.makedirs(self.directory, exist_ok=True)
        temporary_path = f"{path}.{threading.get_ident()}.{uuid.uuid4().hex}.tmp"
        try:
            with open(temporary_path, "w", encoding="utf-8", newline="\n") as file:
                json.dump(document, file, ensure_ascii=False, separators=(",", ":"))
                file.write("\n")
            os.replace(temporary_path, path)
        except OSError as error:
            raise DocumentStoreError("Document could not be saved.") from error
        finally:
            if os.path.exists(temporary_path):
                try:
                    os.remove(temporary_path)
                except OSError:
                    LOGGER.exception(
                        "Could not remove temporary document file (document_id=%s)",
                        document["document_id"],
                    )

    def _path(self, document_id):
        if not isinstance(document_id, str) or not DOCUMENT_ID_PATTERN.fullmatch(
            document_id
        ):
            raise DocumentValidationError("Document identifier is invalid.")
        return os.path.join(self.directory, f"document_{document_id}.json")

    def _lock_for(self, document_id):
        with self._locks_guard:
            if document_id not in self._locks:
                self._locks[document_id] = threading.RLock()
            return self._locks[document_id]


def validate_editor_doc(editor_doc):
    if not isinstance(editor_doc, dict) or editor_doc.get("type") != "doc":
        raise DocumentValidationError("Editor document must have a doc root node.")
    try:
        encoded = json.dumps(editor_doc, ensure_ascii=False, allow_nan=False)
    except (TypeError, ValueError) as error:
        raise DocumentValidationError(
            "Editor document must contain valid JSON."
        ) from error
    if len(encoded.encode("utf-8")) > MAX_DOCUMENT_BYTES:
        raise DocumentValidationError("Editor document exceeds the 2 MB limit.")

    count = 0

    def visit(value, depth):
        nonlocal count
        if depth > MAX_DOCUMENT_DEPTH:
            raise DocumentValidationError("Editor document nesting is too deep.")
        if isinstance(value, dict):
            if "type" in value:
                count += 1
                if count > MAX_DOCUMENT_NODES:
                    raise DocumentValidationError(
                        "Editor document has too many nodes."
                    )
                node_type = value.get("type")
                if not isinstance(node_type, str) or not re.fullmatch(
                    r"[A-Za-z][A-Za-z0-9_-]{0,63}", node_type
                ):
                    raise DocumentValidationError(
                        "Editor document contains an invalid node."
                    )
                if "content" in value and not isinstance(value["content"], list):
                    raise DocumentValidationError(
                        "Editor node content must be an array."
                    )
                if "text" in value and not isinstance(value["text"], str):
                    raise DocumentValidationError("Editor node text must be a string.")
                if "attrs" in value and not isinstance(value["attrs"], dict):
                    raise DocumentValidationError(
                        "Editor node attributes must be an object."
                    )
                if "marks" in value and not isinstance(value["marks"], list):
                    raise DocumentValidationError(
                        "Editor node marks must be an array."
                    )
            for child in value.values():
                visit(child, depth + 1)
        elif isinstance(value, list):
            for child in value:
                visit(child, depth + 1)
        elif not isinstance(value, (str, int, float, bool, type(None))):
            raise DocumentValidationError(
                "Editor document contains an invalid value."
            )

    visit(editor_doc, 0)
    return encoded


def _migrate_legacy_editor_doc(document):
    source_sections = {}
    history = document.get("operation_history", [])
    for operation in (history if isinstance(history, list) else []):
        if not isinstance(operation, dict):
            continue
        section = (operation.get("operation_data") or {}).get("section")
        if isinstance(section, dict) and isinstance(section.get("id"), str):
            source_sections[section["id"]] = section

    content = []
    editor_doc = document.get("editor_doc")
    legacy_content = editor_doc.get("content", []) if isinstance(editor_doc, dict) else []
    for section in legacy_content:
        if not isinstance(section, dict):
            continue
        attributes = section.get("attrs") or {}
        section_id = attributes.get("id")
        source = source_sections.get(section_id, {})
        title = attributes.get("title") or source.get("title")
        if isinstance(title, str) and title.strip():
            content.append(
                {
                    "type": "heading",
                    "attrs": {"level": 2},
                    "content": [{"type": "text", "text": title.strip()}],
                }
            )
        content.extend(
            _migrate_legacy_blocks(
                source.get("content", section.get("content", []))
            )
        )
    if not content:
        content.append({"type": "paragraph"})
    return {"type": "doc", "content": content}


def _migrate_legacy_blocks(blocks):
    if not isinstance(blocks, list):
        return []
    migrated = []
    for block in blocks:
        if not isinstance(block, dict):
            continue
        block_type = block.get("type")
        if block_type == "paragraph":
            text = block.get("text")
            if not isinstance(text, str):
                text = _legacy_plain_text(block.get("content", []))
            migrated.append(
                {
                    "type": "paragraph",
                    "content": [{"type": "text", "text": text}] if text else [],
                }
            )
        elif block_type == "definition_card":
            term = block.get("term")
            meaning = block.get("meaning")
            if isinstance(term, str) and term.strip():
                migrated.append(
                    {
                        "type": "heading",
                        "attrs": {"level": 3},
                        "content": [{"type": "text", "text": term.strip()}],
                    }
                )
            if isinstance(meaning, str) and meaning.strip():
                migrated.append(
                    {
                        "type": "paragraph",
                        "content": [{"type": "text", "text": meaning.strip()}],
                    }
                )
        elif block_type == "callout":
            title = block.get("title")
            text = block.get("text")
            if isinstance(title, str) and title.strip():
                migrated.append(
                    {
                        "type": "heading",
                        "attrs": {"level": 3},
                        "content": [{"type": "text", "text": title.strip()}],
                    }
                )
            if isinstance(text, str) and text.strip():
                migrated.append(
                    {
                        "type": "paragraph",
                        "content": [{"type": "text", "text": text.strip()}],
                    }
                )
        else:
            text = block.get("text")
            if isinstance(text, str) and text.strip():
                migrated.append(
                    {
                        "type": "paragraph",
                        "content": [{"type": "text", "text": text.strip()}],
                    }
                )
    return migrated


def _legacy_plain_text(value):
    if isinstance(value, str):
        return value
    if isinstance(value, list):
        return "".join(_legacy_plain_text(item) for item in value)
    if isinstance(value, dict):
        if isinstance(value.get("text"), str):
            return value["text"]
        return _legacy_plain_text(value.get("content", []))
    return ""


def _validate_title(title):
    if not isinstance(title, str) or not title.strip() or len(title) > 200:
        raise DocumentValidationError(
            "Document title must contain 1 to 200 characters."
        )
    return title.strip()


def _validate_optional_counter(value, label):
    if value is not None and (type(value) is not int or value < 0):
        raise DocumentValidationError(f"{label} is invalid.")


def _timestamp():
    return datetime.now().astimezone().isoformat(timespec="seconds")
