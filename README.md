<div align="center">

# NOLUMI

### Turn lectures into knowledge you can keep.

**A local-first lecture workspace for recording, understanding, organizing, and refining your study notes.**

[![Python](https://img.shields.io/badge/Python-3.13%20tested-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![Flask](https://img.shields.io/badge/API-Flask-000000?logo=flask&logoColor=white)](https://flask.palletsprojects.com/)
[![Vite](https://img.shields.io/badge/Frontend-Vite-646CFF?logo=vite&logoColor=white)](https://vite.dev/)
[![Tiptap](https://img.shields.io/badge/Editor-Tiptap-1A1A1A)](https://tiptap.dev/)
[![KaTeX](https://img.shields.io/badge/Math-KaTeX-1B9E77)](https://katex.org/)

**Capture the lecture. Keep the insight.**

</div>

> **GitHub repository description:** NOLUMI is a local-first AI lecture workspace that transcribes live or uploaded lectures, builds structured study notes, and lets you search, chat with, and edit your learning materials.

## A look at NOLUMI

![NOLUMI dashboard preview](docs/screenshots/dashboard.png)

The images below are **Stitch design previews** supplied with this project.
They show the intended NOLUMI visual direction and may include concepts that
are not implemented yet; they are not screenshots captured from the running
application. The previews use fictional example lecture data.

<table>
  <tr>
    <td width="50%"><img src="docs/screenshots/live-lecture-desktop.png" alt="Live lecture workspace design preview"></td>
    <td width="50%"><img src="docs/screenshots/live-lecture-mobile.png" alt="Mobile lecture workspace design preview"></td>
  </tr>
  <tr>
    <td align="center"><sub>Live lecture — desktop concept</sub></td>
    <td align="center"><sub>Live lecture — mobile concept</sub></td>
  </tr>
  <tr>
    <td width="50%"><img src="docs/screenshots/document-editor.png" alt="Structured document editor design preview"></td>
    <td width="50%"><img src="docs/screenshots/post-lecture-review.png" alt="Post-lecture review design preview"></td>
  </tr>
  <tr>
    <td align="center"><sub>Structured notes — concept</sub></td>
    <td align="center"><sub>Post-lecture review — concept</sub></td>
  </tr>
</table>

<details>
  <summary>More design previews</summary>

  ![Notes library design preview](docs/screenshots/notes-library.png)
  ![New lecture session design preview](docs/screenshots/new-lecture-session.png)
  ![Global search design preview](docs/screenshots/global-search.png)
  ![Settings design preview](docs/screenshots/settings.png)
</details>

## What NOLUMI does

NOLUMI helps turn a lecture into material you can revisit and improve. Run it
locally, record a lecture or upload audio, review the transcript, and work with
the notes built from the lecture.

### Current capabilities

- **Live recording and audio upload** — captures microphone audio in chunks or
  accepts WAV, MP3, M4A, AAC, FLAC, OGG, or WebM recordings (up to 512 MB).
- **Local transcription** — uses Faster-Whisper on the machine running NOLUMI.
- **AI note building** — sends transcript text to the configured FreeAI service
  and incrementally adds generated study notes.
- **Structured document editing** — edits lecture notes with Tiptap and stores
  the document as JSON, including formatting, headings, lists, tables, code
  blocks, and editable LaTeX math.
- **Autosave and recovery** — saves changes with revision checks, keeps a
  browser recovery draft, and supports named document snapshots and restore.
- **Lecture-aware chat** — asks questions using the saved transcript and
  structured notes as context.
- **Search** — finds material in saved notes and transcript passages.
- **Optional image search** — can retrieve and locally store Pixabay images for
  generated notes when a Pixabay key is configured.
- **Markdown and print** — exports notes as Markdown and supports browser print
  to PDF.

### Current scope and known gaps

NOLUMI is under active development. The current editor is integrated into the
lecture reader; it is not yet a complete general-purpose document suite.

Not implemented yet: a full multi-document organizer, rich-editor image upload
and manipulation, editable diagram or drawing canvases, AI edit proposals with
accept/reject, full DOCX/PDF import/export, and Electron desktop integration.
The repository currently contains a Flask web application, not an Electron
desktop package. See the [project roadmap](#roadmap).

## Quick start

### Requirements

- Python with working Faster-Whisper and PyAV wheels. **Python 3.13 was used
  for project validation.**
- Node.js and npm (Node.js 18 or newer recommended for Vite 6).
- A working microphone and audio input device for live recording.
- A FreeAI API key for AI note generation; a separate chat key for lecture chat.
- Internet access for the configured AI provider and optional Pixabay search.

### 1. Get the code and create a Python environment

```powershell
git clone https://github.com/Navanjana2005/NOLUMI.git
cd NOLUMI

py -3.13 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
```

If PowerShell blocks environment activation, either adjust the execution policy
for your user or run the environment's Python directly:

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

### 2. Install frontend dependencies

```powershell
npm ci
```

### 3. Configure API keys

Create `backend\.env` from the safe template:

```powershell
Copy-Item backend\.env.example backend\.env
```

Edit `backend\.env` and set:

| Variable | Required | Used for |
| --- | :---: | --- |
| `FREEAI_API_KEY_NOTE_BUILDING_AGENT` | Yes | AI note generation |
| `FREEAI_API_KEY_CHAT_BOT` | For chat | Lecture question answering |
| `PIXABAY_API_KEY` | No | Optional image search |
| `NOTEAI_PORT` | No | Flask port; defaults to `5000` |

Keep real keys in `backend\.env`. **Never commit that file or paste API keys
into source code, issues, or screenshots.**

### 4. Build and run

```powershell
npm run build
python backend\app.py
```

Open [http://127.0.0.1:5000](http://127.0.0.1:5000). NOLUMI binds to the local
machine by default; do not expose this unauthenticated development server to a
public network.

The first transcription run may need to download the Faster-Whisper model.
Microphone capture uses the audio device available to the machine running Flask.

### Frontend development

Keep Flask running, then start Vite in another terminal:

```powershell
npm run dev
```

Open [http://127.0.0.1:5173](http://127.0.0.1:5173). Vite proxies `/api`
requests to Flask on port `5000`. Set `NOTEAI_PORT` if you run Flask on another
port, and update the proxy in `vite.config.js` to match.

## How it works

```text
Microphone or uploaded audio
            |
            v
   Flask lecture pipeline
            |
            v
  Faster-Whisper transcription
            |
            v
 FreeAI Note Builder <--- transcript text
            |
            v
 Markdown compatibility notes ---> Tiptap/ProseMirror editor
                                         |
                                         v
                              versioned JSON documents
```

The editor's persisted document is structured JSON. Markdown remains the
Note Builder's compatibility format and is used for interchange and export.
AI-generated note updates are appended only when the document revision and
tracked Markdown checkpoint match; the append endpoint does not replace the
existing document.

### Main components

| Path | Responsibility |
| --- | --- |
| `backend/app.py` | Flask application, HTTP API, and local web entry point |
| `backend/lecture_pipeline.py` | Coordinates chunk transcription and incremental note generation |
| `backend/audio_to_text.py` | Audio processing and Faster-Whisper integration |
| `backend/markdown_note_builder.py` | FreeAI note generation, lecture chat, and prompt setup |
| `backend/image_search_agent.py` | Optional Pixabay search, caching, and local image storage |
| `backend/document_store.py` | Structured JSON persistence, revision checks, and document versions |
| `backend/skills/` | Original project-specific Note Builder guidance |
| `frontend/src/main.js` | Vanilla JavaScript application shell and page integration |
| `frontend/src/editor/` | Modular Tiptap editor, toolbar, extensions, and styles |
| `tests/` | Backend, pipeline, upload, document, and API tests |

### API overview

The Flask API includes endpoints for lecture lifecycle and upload, lecture
transcripts and notes, lecture-aware chat, search, optional image search, and
structured documents. Document routes support CRUD, revision-checked saves,
AI append updates, version snapshots, and restore. See `backend/app.py` for
the complete route definitions.

## Data, privacy, and external services

- Lecture audio, transcripts, Markdown notes, document JSON, and settings are
  stored locally in the project data directories.
- Audio transcription runs locally through Faster-Whisper.
- Transcript text is sent to FreeAI for note generation; lecture context and
  questions are sent to FreeAI when using lecture chat.
- Search terms are sent to Pixabay only when optional image search is used.
- API keys are read by the backend and should never be placed in frontend code.
- The Flask server binds to `127.0.0.1` by default and has no authentication.

Generated lecture content, logs, local settings, virtual environments, build
output, dependencies, test media, and API keys are excluded from Git by
`.gitignore`. Do not add private lecture data to screenshots or bug reports.

## Tests and build

From the project root, with the Python environment activated:

```powershell
python -m pytest tests -q
npm run build
```

The test suite uses local fixtures and does not require live AI API calls.

## Roadmap

- [x] Local lecture workspace and chunked transcription pipeline
- [x] AI note generation and lecture-aware chat
- [x] Structured Tiptap editing for lecture notes
- [x] JSON persistence, autosave recovery, and version restoration
- [x] Markdown export and browser print support
- [ ] General multi-document organization
- [ ] Rich-editor image management
- [ ] Editable diagrams and drawing
- [ ] AI edits with review and explicit approval
- [ ] DOCX/PDF import and richer export
- [ ] Electron desktop application and secure preload integration

## Contributing

Issues and focused pull requests are welcome. Before opening a pull request,
run the backend tests and frontend production build. Please do not include
recordings, transcripts, API credentials, generated user documents, or
`test_codes/` material.

## License

This repository does not yet include a license. Until the owner selects and
adds one, the project remains under its default copyright; please do not assume
permission to reuse or redistribute it.
