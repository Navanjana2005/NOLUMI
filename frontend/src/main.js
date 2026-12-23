import MarkdownIt from "markdown-it";
import texmath from "markdown-it-texmath";
import katex from "katex";
import hljs from "highlight.js";
import {
  collectDocumentOutline,
  countDocumentWords,
  createDocumentEditor,
  parseMarkdownDocument,
  serializeDocumentMarkdown,
} from "./editor/editor.js";
import {
  runEditorCommand,
  setEditorBlockType,
  setEditorCodeLanguage,
  setEditorColor,
  setEditorFont,
  setEditorHighlight,
} from "./editor/commands.js";
import { editorToolbar } from "./editor/toolbar.js";
import "katex/dist/katex.min.css";
import "highlight.js/styles/github.css";
import "./style.css";

const root = document.querySelector("#app");
const iconPaths = {
  home: '<path d="m3 10 9-7 9 7v10a1 1 0 0 1-1 1h-5v-6H9v6H4a1 1 0 0 1-1-1z"/>',
  book: '<path d="M4 5.5A2.5 2.5 0 0 1 6.5 3H20v16H6.5A2.5 2.5 0 0 0 4 21z"/><path d="M4 5.5v13A2.5 2.5 0 0 1 6.5 16H20M8 7h8M8 10h8"/>',
  notes: '<path d="M6 3h9l4 4v14H6z"/><path d="M14 3v5h5M9 12h7M9 16h7"/>',
  mic: '<rect x="9" y="2" width="6" height="12" rx="3"/><path d="M5 10v2a7 7 0 0 0 14 0v-2M12 19v3m-4 0h8"/>',
  search: '<circle cx="10.8" cy="10.8" r="6.8"/><path d="m16 16 5 5"/>',
  settings: '<circle cx="12" cy="12" r="3"/><path d="m19.4 15 .1.1 1.4 1.1-1.5 2.6-1.7-.7a8 8 0 0 1-1.7 1l-.3 1.9h-3l-.3-1.9a8 8 0 0 1-1.7-1l-1.7.7-1.5-2.6 1.4-1.1a7 7 0 0 1 0-2l-1.4-1.1 1.5-2.6 1.7.7a8 8 0 0 1 1.7-1L12.1 7h3l.3 1.9a8 8 0 0 1 1.7 1l1.7-.7 1.5 2.6-1.4 1.1a7 7 0 0 1 .5 2.1z"/>',
  upload: '<path d="M12 16V4m0 0L7 9m5-5 5 5"/><path d="M4 15v5h16v-5"/>',
  star: '<path d="m12 3 2.8 5.8 6.2.9-4.5 4.4 1.1 6.2-5.6-3-5.6 3 1.1-6.2L3 9.7l6.2-.9z"/>',
  clock: '<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/>',
  menu: '<path d="M4 6h16M4 12h16M4 18h16"/>',
  close: '<path d="m6 6 12 12M18 6 6 18"/>',
  pause: '<path d="M8 5h3v14H8zM15 5h3v14h-3z"/>',
  play: '<path d="m7 4 13 8-13 8z"/>',
  plus: '<path d="M12 5v14M5 12h14"/>',
  download: '<path d="M12 3v12m0 0 5-5m-5 5-5-5"/><path d="M4 17v4h16v-4"/>',
  copy: '<rect x="8" y="8" width="12" height="12" rx="2"/><path d="M16 8V5a2 2 0 0 0-2-2H5a2 2 0 0 0-2 2v9a2 2 0 0 0 2 2h3"/>',
  check: '<path d="m5 12 4 4L19 6"/>',
  trash: '<path d="M3 6h18M8 6V4h8v2m3 0-1 14H6L5 6m4 4v6m6-6v6"/>',
  arrow: '<path d="M5 12h14m-6-6 6 6-6 6"/>',
};

function icon(name, size = 18) {
  return `<svg aria-hidden="true" width="${size}" height="${size}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">${iconPaths[name] || ""}</svg>`;
}

function escapeHtml(value = "") {
  return String(value).replace(/[&<>"']/g, (char) => ({
    "&": "&amp;",
    "<": "&lt;",
    ">": "&gt;",
    '"': "&quot;",
    "'": "&#39;"
  })[char]);
}

function safeStorageGet(key, fallback) {
  try {
    const value = localStorage.getItem(key);
    if (value === null) return fallback;
    const parsed = JSON.parse(value);
    if (!Array.isArray(fallback)) return parsed;
    return Array.isArray(parsed)
      ? parsed.filter((item) => typeof item === "string")
      : fallback;
  } catch {
    return fallback;
  }
}

function liveRenderKey() {
  const last = state.transcript[state.transcript.length - 1];
  return JSON.stringify({
    status: state.pipeline?.status,
    error: state.pipeline?.error,
    stage: state.pipeline?.stage,
    services: state.pipeline?.services,
    issues: state.pipeline?.issues,
    revision: state.pipeline?.notes_revision,
    notesLength: state.notes.length,
    chunkCount: state.transcript.length,
    lastChunk: last ? [last.chunk_id, last.status, last.transcript] : null,
    panel: state.panelTab,
    mobile: state.mobileTab,
  });
}

function safeStorageSet(key, value) {
  try {
    localStorage.setItem(key, JSON.stringify(value));
  } catch {
    notify("Your browser could not save this preference.", true);
  }
}

function safeStorageRemove(key) {
  try {
    localStorage.removeItem(key);
  } catch {
    notify("Your browser could not clear a saved draft.", true);
  }
}

async function api(path, options = {}) {
  const response = await fetch(path, options);
  let payload = {};
  try {
    payload = await response.json();
  } catch {
    if (response.ok) return {};
  }
  if (!response.ok) {
    const error = new Error(payload.error?.message || `Request failed (${response.status}).`);
    error.status = response.status;
    error.code = payload.error?.code;
    throw error;
  }
  return payload;
}

const markdown = new MarkdownIt({
  html: false,
  breaks: false,
  linkify: false,
  typographer: false,
  highlight(code, language) {
    if (language && hljs.getLanguage(language)) {
      return hljs.highlight(code, { language, ignoreIllegals: true }).value;
    }
    return hljs.highlightAuto(code).value;
  }
});
markdown.use(texmath, { engine: katex, delimiters: "dollars", katexOptions: { trust: false, throwOnError: false } });
markdown.validateLink = (url) => {
  const trimmed = String(url).trim();
  if (/^(https:|mailto:|#|\/(?!\/)|\.\/|\.\.\/)/i.test(trimmed)) return true;
  return !/^[a-z][a-z0-9+.-]*:/i.test(trimmed);
};
markdown.renderer.rules.fence = (tokens, index) => {
  const token = tokens[index];
  const language = token.info.trim().split(/\s+/)[0].toLowerCase();
  const source = token.content;
  if (language === "mermaid") {
    return `<div class="diagram-frame"><div class="mermaid" data-source="${escapeHtml(source)}"></div></div>`;
  }
  if (language === "chart") {
    try {
      const chart = JSON.parse(source);
      if (isValidChart(chart)) {
        return `<div class="chart-frame"><canvas class="note-chart" role="img" aria-label="${escapeHtml(chart.title || "Lecture chart")}" data-chart="${escapeHtml(JSON.stringify(chart))}"></canvas></div>`;
      }
    } catch {
      // Invalid chart data is shown as code below instead of failing the note.
    }
  }
  const highlighted = language && hljs.getLanguage(language)
    ? hljs.highlight(source, { language, ignoreIllegals: true }).value
    : hljs.highlightAuto(source).value;
  return `<div class="code-frame"><button class="copy-code" type="button" aria-label="Copy code">${icon("copy", 14)}<span>Copy</span></button><pre><code class="hljs">${highlighted}</code></pre></div>`;
};

function isValidChart(chart) {
  return Boolean(
    chart &&
    ["bar", "line", "pie", "doughnut"].includes(chart.type) &&
    Array.isArray(chart.labels) &&
    chart.labels.length > 0 &&
    chart.labels.length <= 100 &&
    Array.isArray(chart.datasets) &&
    chart.datasets.length > 0 &&
    chart.datasets.length <= 12 &&
    chart.datasets.every((dataset) =>
      dataset &&
      typeof dataset.label === "string" &&
      Array.isArray(dataset.data) &&
      dataset.data.length === chart.labels.length &&
      dataset.data.every((value) => typeof value === "number" && Number.isFinite(value))
    )
  );
}

const state = {
  route: "",
  lectures: [],
  lecture: null,
  context: null,
  transcript: [],
  notes: "",
  notesFile: null,
  notesRevision: 0,
  documentSourceMarkdown: "",
  documentSyncWarning: false,
  documentSyncMessage: "",
  documentRecord: null,
  documentEditor: null,
  documentSaveTimer: null,
  documentSaving: false,
  documentSavePromise: null,
  documentDirty: false,
  suppressEditorSave: false,
  pipeline: null,
  settings: { theme: "light", reduced_motion: false, protect_edits: true },
  panelTab: "transcript",
  mobileTab: "notes",
  chatPendingSession: null,
  chatDrafts: {},
  chatHistoryBySession: {},
  editing: false,
  filters: { notes: true, transcripts: true, concepts: true },
  starred: safeStorageGet("nolumi-starred", []),
  autoFollow: true,
  listView: false,
  error: "",
};

let renderGeneration = 0;
let refreshTimer = null;
let searchTimer = null;
let searchRequestId = 0;
let toastTimer = null;
let globalListenersWired = false;

function notify(message, error = false) {
  const toast = document.querySelector("#toast");
  if (!toast) return;
  toast.textContent = message;
  toast.classList.toggle("toast-error", error);
  toast.classList.add("visible");
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => toast.classList.remove("visible"), 3200);
}

function navigate(route) {
  state.error = "";
  state.editing = false;
  window.location.hash = route;
}

function currentRoute() {
  return (window.location.hash.replace(/^#\/?/, "").split("?")[0]) || "dashboard";
}

function routeParts() {
  return currentRoute().split("/").filter(Boolean);
}

function shortDate(value) {
  if (!value) return "Date unavailable";
  const date = new Date(value);
  return Number.isNaN(date.getTime())
    ? "Date unavailable"
    : new Intl.DateTimeFormat(undefined, { month: "short", day: "numeric", year: "numeric" }).format(date);
}

function relativeDate(value) {
  if (!value) return "—";
  const date = new Date(value);
  const days = Math.floor((Date.now() - date.getTime()) / 86400000);
  if (Number.isNaN(days)) return "—";
  if (days <= 0) return "Today";
  if (days === 1) return "Yesterday";
  return shortDate(value);
}

function formatDuration(seconds = 0) {
  const total = Math.max(0, Math.floor(Number(seconds) || 0));
  const hours = Math.floor(total / 3600);
  const minutes = Math.floor((total % 3600) / 60);
  const remainder = total % 60;
  return hours ? `${hours}h ${String(minutes).padStart(2, "0")}m` : `${minutes}m ${String(remainder).padStart(2, "0")}s`;
}

function labelStatus(status) {
  return ({
    listening: "Listening",
    starting: "Starting",
    processing: "Processing",
    queued: "Queued for notes",
    processed: "Notes ready",
    no_change: "No new notes",
    note_error: "Note generation failed",
    empty_transcript: "No speech detected",
    stopping: "Finishing",
    paused: "Paused",
    stopped: "Stopped",
    error: "Error",
    completed: "Completed",
    review: "Needs review",
    no_audio: "No audio captured",
    no_speech: "No speech detected",
    manual: "Manual note",
    idle: "Ready"
  })[status] || status || "Saved";
}

function statusClass(status) {
  if (["listening", "completed", "processed"].includes(status)) return "status-good";
  if (status === "online") return "status-good";
  if (["processing", "queued", "starting", "stopping"].includes(status)) return "status-active";
  if (status === "checking") return "status-active";
  if (["review", "needs_review", "error", "note_error", "no_speech", "empty_transcript"].includes(status)) return "status-warning";
  return "status-neutral";
}

function serviceStatusLabel(status) {
  return ({
    online: "Online",
    checking: "Checking",
    starting: "Starting",
    error: "Error",
    idle: "Standby",
    not_required: "Not used",
    stopped: "Stopped",
  })[status] || status || "Unknown";
}

function navigation(active) {
  const links = [
    ["dashboard", "home", "Dashboard"],
    ["library", "book", "My notebooks"],
    ["library", "notes", "All notes"],
    ["new", "mic", "Lecture sessions"],
    ["search", "search", "Search"],
    ["settings", "settings", "Settings"],
  ];
  return links.map(([route, symbol, label], index) => {
    const selected = route === active && (route !== "library" || index === 1);
    return `<a class="nav-link ${selected ? "active" : ""}" href="#${route}" ${selected ? 'aria-current="page"' : ""}>${icon(symbol)}<span>${label}</span></a>`;
  }).join("");
}

function shell(content, active = "") {
  return `
    <aside class="sidebar" id="sidebar" tabindex="-1">
      <a class="brand" href="#dashboard" aria-label="NOLUMI dashboard"><span class="brand-mark">N</span><span>NOLUMI</span></a>
      <nav class="side-nav" aria-label="Main navigation">${navigation(active)}</nav>
      <div class="sidebar-bottom">
        <button class="nav-link quiet-link" data-action="filter-starred">${icon("star")}<span>Starred notes</span></button>
        <button class="nav-link quiet-link" data-action="sort-recent">${icon("clock")}<span>Recently edited</span></button>
        <div class="profile-placeholder"><span class="avatar">N</span><span><strong>Local workspace</strong><small>Private on this device</small></span></div>
      </div>
    </aside>
    <div class="app-main">
      <header class="topbar">
        <button class="icon-button mobile-menu" type="button" data-action="toggle-menu" aria-label="Open navigation" aria-expanded="false" aria-controls="sidebar">${icon("menu")}</button>
        <span class="topbar-title">${escapeHtml(active === "dashboard" ? "Dashboard" : active === "library" ? "Notes library" : active === "search" ? "Search" : active === "settings" ? "Settings" : active === "chat" ? "NOLUMI Chat" : "Lecture workspace")}</span>
        <label class="top-search">${icon("search")}<input type="search" data-action="header-search" placeholder="Search notes or transcripts…" aria-label="Search notes and transcripts"></label>
        <button class="button button-primary top-new" data-action="route-new">${icon("plus")}<span>New lecture</span></button>
      </header>
      ${content}
    </div>
    <div class="mobile-backdrop" data-action="close-menu" hidden></div>
    <div id="toast" class="toast" role="status" aria-live="polite"></div>`;
}

function lectureCard(lecture, compact = false) {
  const title = escapeHtml(lecture.title);
  const starred = state.starred.includes(lecture.notes_filename);
  const active = state.pipeline?.session_id === lecture.session_id
    && ["starting", "listening", "processing", "paused", "stopping"].includes(state.pipeline.status);
  const action = ["no_audio", "error"].includes(lecture.status)
    ? "open-live-session"
    : "open-document";
  const actionLabel = ["no_audio", "error"].includes(lecture.status)
    ? "View details"
    : lecture.notes_filename
      ? "Open notes"
      : "Open session";
  const summary = lecture.status === "error"
    ? "Processing failed. Open the session to view the exact error and diagnostic log location."
    : lecture.status === "no_audio"
      ? "No audio was captured. Check microphone permissions and the selected input device, then try again."
      : lecture.status === "no_speech"
      ? "Audio was captured, but no speech was recognized. Review the transcript and audio."
      : lecture.notes_filename
        ? "Open the saved Markdown notes for this session."
        : lecture.transcript_available
          ? "Transcript saved; notes are not available yet."
          : "No transcript has been recorded yet.";
  return `<article class="lecture-card ${compact ? "lecture-card-compact" : ""}">
    <div class="card-meta"><span>${escapeHtml(lecture.source_type === "manual" ? "Personal notes" : lecture.source_type === "upload" ? "Uploaded lecture" : "Lecture session")}</span><span>${escapeHtml(relativeDate(lecture.created_at))}</span></div>
    <h3>${title}</h3>
    <p class="card-summary">${escapeHtml(summary)}</p>
    <div class="card-footer"><span class="status-pill ${statusClass(lecture.status)}">${escapeHtml(labelStatus(lecture.status))}</span>
      <button class="text-button" data-action="${action}" data-id="${escapeHtml(lecture.session_id)}">${actionLabel} ${icon("arrow", 15)}</button>
      <button class="icon-button star-button ${starred ? "is-starred" : ""}" data-action="toggle-star" data-file="${escapeHtml(lecture.notes_filename || "")}" aria-label="${starred ? "Remove from starred" : "Add to starred"}" ${lecture.notes_filename ? "" : "disabled"}>${icon("star", 17)}</button>
      <button class="icon-button delete-button" data-action="delete-lecture" data-id="${escapeHtml(lecture.session_id)}" data-title="${title}" aria-label="Delete ${title}" title="${active ? "Stop this lecture before deleting it" : "Delete lecture"}" ${active ? "disabled" : ""}>${icon("trash", 16)}</button>
    </div>
  </article>`;
}

function dashboard() {
  const active = state.pipeline && ["starting", "listening", "processing", "paused", "stopping"].includes(state.pipeline.status);
  const recent = state.lectures.slice(0, 3);
  const capturedLectures = state.lectures.filter((item) => item.status !== "no_audio");
  const week = Array.from({ length: 7 }, (_, offset) => {
    const day = new Date();
    day.setDate(day.getDate() - (6 - offset));
    const count = capturedLectures.filter((item) => {
      const date = new Date(item.created_at);
      return date.toDateString() === day.toDateString();
    }).length;
    return { day, count };
  });
  const maxCount = Math.max(1, ...week.map((item) => item.count));
  const weekTotal = week.reduce((sum, item) => sum + item.count, 0);
  return shell(`<main class="page dashboard-page">
    <section class="welcome-row">
      <div><p class="eyebrow">YOUR LEARNING WORKSPACE</p><h1>Good morning,<br class="desktop-break"> welcome back.</h1><p class="subheading">Your notes grow with every lecture.</p></div>
      <div class="welcome-actions">
        <button class="button button-primary" data-action="route-new">${icon("mic")}Start a new lecture</button>
        <button class="button button-secondary" data-action="route-upload">${icon("upload")}Upload lecture audio</button>
        <button class="text-button manual-link" data-action="manual-note">Create a manual note</button>
      </div>
    </section>
    ${active ? `<div class="active-banner"><span class="live-dot"></span><span><strong>${escapeHtml(state.pipeline.title || "Lecture session")}</strong> · ${escapeHtml(labelStatus(state.pipeline.status))}</span><button class="text-button" data-action="open-live">Open workspace ${icon("arrow", 15)}</button></div>` : ""}
    <section class="section-block"><div class="section-heading"><div><p class="eyebrow">PICK UP WHERE YOU LEFT OFF</p><h2>Continue learning</h2></div><button class="text-button" data-action="route-library">Open all notes ${icon("arrow", 15)}</button></div>
      ${recent.length ? `<div class="card-grid">${recent.map((item) => lectureCard(item)).join("")}</div>` : `<div class="empty-card"><span class="empty-mark">${icon("book", 22)}</span><h3>Your lecture library starts here</h3><p>Start a live session or upload a recording to create your first transcript and Markdown notes.</p><button class="button button-primary" data-action="route-new">${icon("plus")}Start a lecture</button></div>`}
    </section>
    <section class="dashboard-lower">
      <div><div class="section-heading"><div><p class="eyebrow">YOUR RECORDINGS</p><h2>Recent lecture sessions</h2></div><button class="text-button" data-action="route-library">View history ${icon("arrow", 15)}</button></div>
      <div class="session-list">${recent.length ? recent.map((item) => `<button class="session-row" data-action="${["no_audio", "error"].includes(item.status) ? "open-live-session" : "open-document"}" data-id="${escapeHtml(item.session_id)}"><span class="session-dot ${statusClass(item.status)}"></span><span class="session-main"><strong>${escapeHtml(item.title)}</strong><small>${escapeHtml(shortDate(item.created_at))} · ${escapeHtml(item.status === "no_audio" ? "No audio captured" : item.status === "no_speech" ? "No speech recognized" : item.chunk_count ? `${item.chunk_count} transcript chunks` : "No transcript")}</small></span><span class="session-duration">${escapeHtml(item.duration_seconds ? formatDuration(item.duration_seconds) : "")}</span><span class="status-pill ${statusClass(item.status)}">${escapeHtml(labelStatus(item.status))}</span></button>`).join("") : `<p class="empty-inline">Recorded sessions will appear here.</p>`}</div></div>
      <aside class="overview-card"><div class="section-heading compact"><div><p class="eyebrow">LAST 7 DAYS</p><h2>Learning overview</h2></div></div><div class="overview-total"><strong>${weekTotal}</strong><span>lecture${weekTotal === 1 ? "" : "s"} captured</span></div><div class="week-chart" aria-label="${weekTotal} lectures in the last seven days">${week.map(({ day, count }) => `<div class="week-day"><div class="week-bar-track"><span class="week-bar ${count ? "bar-filled" : ""}" style="height:${Math.max(4, (count / maxCount) * 100)}%" title="${count} lecture${count === 1 ? "" : "s"}"></span></div><small>${day.toLocaleDateString(undefined, { weekday: "narrow" })}</small></div>`).join("")}</div><p class="overview-caption">Counts are based on saved lecture records on this device.</p></aside>
    </section>
  </main>`, "dashboard");
}

function newSession() {
  return shell(`<main class="page session-page">
    <div class="breadcrumb"><a href="#dashboard">Dashboard</a><span>›</span><strong>New lecture session</strong></div>
    <section class="setup-card">
      <p class="eyebrow">NEW SESSION</p><h1>Set up your lecture session</h1><p class="subheading">Choose a capture method. Your transcript and notes stay in this local workspace.</p>
      <div class="mode-tabs" role="tablist" aria-label="Lecture capture method">
        <button id="mode-live" role="tab" tabindex="0" aria-controls="session-form" aria-selected="true" class="mode-tab selected" data-mode="live">${icon("mic")}Live lecture</button>
        <button id="mode-upload" role="tab" tabindex="-1" aria-controls="session-form" aria-selected="false" class="mode-tab" data-mode="upload">${icon("upload")}Upload audio</button>
        <button id="mode-manual" role="tab" tabindex="-1" aria-controls="session-form" aria-selected="false" class="mode-tab" data-mode="manual">${icon("notes")}Empty notebook</button>
      </div>
      <form id="session-form" class="session-form" role="tabpanel" aria-labelledby="mode-live">
        <label class="field-label">Lecture title<input id="lecture-title" name="title" type="text" maxlength="160" placeholder="e.g. Introduction to neural networks" autocomplete="off"></label>
        <div id="upload-field" class="field-block" hidden><label class="field-label">Audio recording<input id="audio-file" name="audio" type="file" accept=".wav,.mp3,.m4a,.aac,.flac,.ogg,.webm,audio/*"><small>WAV, MP3, M4A, AAC, FLAC, OGG, or WebM. The file is processed locally by this app.</small></label></div>
        <div id="capture-info" class="capture-info"><span class="capture-indicator"></span><div><strong>Default microphone</strong><small>Recording uses the microphone attached to the machine running NOLUMI.</small></div></div>
        <div class="session-preferences"><strong>Session preferences</strong><p><span class="check-mark">${icon("check", 13)}</span>Build transcript and notes as audio is processed</p><p><span class="check-mark">${icon("check", 13)}</span>Flag uncertain transcription instead of guessing</p></div>
        <div class="info-callout"><span>ⓘ</span><p><strong>What happens next:</strong> NOLUMI transcribes audio in chunks and sends each transcript directly to the Note Builder, which appends sections to your Markdown notes.</p></div>
        <div class="form-footer"><a href="#dashboard">Back to dashboard</a><button id="start-session" type="submit" class="button button-primary">${icon("mic")}<span>Start live lecture</span></button></div>
      </form>
    </section>
  </main>`, "new");
}

function transcriptChunk(chunk, highlight = "") {
  const status = chunk.status || "processing";
  return `<article class="transcript-chunk ${statusClass(status)}" data-chunk="${escapeHtml(chunk.chunk_id)}"><div class="transcript-meta"><time>${escapeHtml(chunk.timestamp || `Chunk ${chunk.chunk_id}`)}</time>${status === "needs_review" ? `<span class="status-pill status-warning">Needs review</span>` : ""}</div><p>${escapeHtml(chunk.transcript || "No speech was recognized.")}</p>${chunk.error ? `<small class="chunk-error" role="alert">${escapeHtml(chunk.error)}</small>` : ""}${chunk.quality?.review_recommended || chunk.transcription_quality?.review_recommended ? `<small class="quality-note">Automated transcription quality flags are present.</small>` : ""}</article>`;
}

function aiActivity(context, pipeline) {
  const chunks = context?.chunks || [];
  const recent = chunks.slice(-5).reverse();
  const updatedNotes = pipeline?.note_agent?.updated_chunks || 0;
  return `<section class="activity-panel"><div class="activity-summary"><span class="ai-orb">✦</span><div><strong>Lecture notes</strong><small>${escapeHtml(labelStatus(pipeline?.status || "idle"))} · ${chunks.length} transcript chunk${chunks.length === 1 ? "" : "s"}</small></div></div>
    <div class="activity-row"><span class="activity-dot mint"></span><div><strong>Transcription</strong><small>${chunks.length} chunk${chunks.length === 1 ? "" : "s"} saved</small></div></div>
    <div class="activity-row"><span class="activity-dot lavender"></span><div><strong>Note Building Agent</strong><small>${escapeHtml(pipeline?.note_agent?.last_output || "Waiting for transcript chunks")} · ${updatedNotes} note update${updatedNotes === 1 ? "" : "s"}</small></div></div>
    <h3>Recent chunks</h3>${recent.length ? recent.map((chunk) => {
      const chunkState = chunk.note_status || chunk.status;
      return `<div class="activity-chunk"><strong>Chunk ${escapeHtml(chunk.chunk_id)}</strong><span class="status-pill ${statusClass(chunkState)}">${escapeHtml(labelStatus(chunkState))}</span><small>${escapeHtml(chunk.transcript?.slice(0, 110) || "Processing")}</small></div>`;
    }).join("") : `<p class="empty-inline">AI activity appears here after the first transcript chunk.</p>`}
  </section>`;
}

function pipelineStatusPanel(pipeline, lecture) {
  if (!pipeline && !lecture) return "";
  const historical = !pipeline;
  if (!pipeline) {
    const message = lecture.error
      ? `Processing failed: ${lecture.error}`
      : lecture.status === "no_audio"
      ? "No audio frames were saved for this session. Check microphone permissions and the selected input device."
      : lecture.status === "no_speech"
        ? "Audio was captured, but speech recognition found no words."
        : `${labelStatus(lecture.status)} · ${lecture.chunk_count || 0} transcript chunks saved.`;
    pipeline = {
      status: lecture.status,
      stage: { message },
      services: {},
      issues: [],
    };
  }
  const services = pipeline.services || {};
  const serviceLabels = {
    microphone: "Microphone",
    audio_decoder: "Audio decoder",
    faster_whisper: "Faster-Whisper",
    note_building_agent: "Note Building Agent",
    pixabay: "Pixabay image search",
  };
  const issues = pipeline.issues || [];
  const serviceRows = Object.entries(serviceLabels).filter(([key]) => services[key]);
  return `<section class="pipeline-status-panel" aria-live="polite">
    <div class="pipeline-stage"><span class="pipeline-stage-indicator ${statusClass(pipeline.status)}"></span><div><strong>${escapeHtml(pipeline.stage?.message || "Preparing lecture services.")}</strong><small>${escapeHtml(pipeline.stage?.updated_at ? `Updated ${new Date(pipeline.stage.updated_at).toLocaleTimeString()}` : historical ? "Saved session · live health checks were not persisted" : "Waiting for status")}${pipeline.note_agent?.completed_chunks ? ` · ${escapeHtml(pipeline.note_agent.completed_chunks)} chunk${pipeline.note_agent.completed_chunks === 1 ? "" : "s"} processed · ${escapeHtml(pipeline.note_agent.updated_chunks || 0)} note updates` : ""}</small></div></div>
    <div class="service-health" aria-label="Service health">${serviceRows.length ? serviceRows.map(([key, label]) => {
      const service = services[key];
      return `<div class="service-health-item"><span class="status-pill ${statusClass(service.state)}">${escapeHtml(serviceStatusLabel(service.state))}</span><div><strong>${escapeHtml(label)}</strong><small>${escapeHtml(service.message || "")}</small></div></div>`;
    }).join("") : historical ? `<small class="service-health-empty">Service checks appear here while a lecture is active.</small>` : ""}</div>
    ${issues.length ? `<div class="pipeline-issues" role="alert"><strong>Processing issue${issues.length === 1 ? "" : "s"}</strong><ul>${issues.slice(-3).map((issue) => `<li><span>${escapeHtml(issue.component || "Pipeline")}${issue.chunk_id ? ` · chunk ${escapeHtml(issue.chunk_id)}` : ""}</span><p>${escapeHtml(issue.message || "Unknown error")}</p></li>`).join("")}</ul><small>Detailed log: <code>logs\\nolumi.log</code></small></div>` : ""}
    ${pipeline.error && !issues.some((issue) => issue.message === pipeline.error) ? `<div class="pipeline-issues" role="alert"><strong>Pipeline stopped</strong><p>${escapeHtml(pipeline.error)}</p><small>Detailed log: <code>logs\\nolumi.log</code></small></div>` : ""}
  </section>`;
}

function referencesPanel(context) {
  const references = (context?.chunks || [])
    .filter((chunk) => typeof chunk.transcript === "string" && chunk.transcript.trim())
    .slice(-12)
    .reverse()
    .map((chunk) => ({
      text: chunk.transcript.slice(0, 220),
      source: chunk.timestamp || `Chunk ${chunk.chunk_id}`,
    }));
  return `<section class="references-panel"><h3>Transcript references</h3>${references.length ? references.map((item) => `<article class="reference-item"><p>${escapeHtml(item.text)}</p><small>${escapeHtml(item.source)}</small></article>`).join("") : `<p class="empty-inline">Transcript references appear here after speech is recognized.</p>`}</section>`;
}

function contextPanelContent(tab, sessionId, pipeline = state.pipeline) {
  if (tab === "transcript") {
    const chunks = state.transcript;
    return `<div class="transcript-tools"><label class="transcript-search">${icon("search")}<input type="search" id="transcript-search" placeholder="Search transcript…" aria-label="Search transcript"></label><label class="follow-check"><input id="auto-follow" type="checkbox" ${state.autoFollow ? "checked" : ""}> Auto-follow</label></div><div id="transcript-list" class="transcript-list">${chunks.length ? chunks.map((chunk) => transcriptChunk(chunk)).join("") : `<div class="panel-empty"><span>${icon("mic", 24)}</span><strong>Transcript will appear here</strong><p>Once speech is detected, each processed chunk will be shown with its timestamp.</p></div>`}</div>`;
  }
  if (tab === "activity") return aiActivity(state.context, pipeline);
  if (tab === "references") return referencesPanel(state.context);
  return chatPanelContent(sessionId);
}

function liveWorkspace() {
  const chunks = state.transcript;
  const sessionPipeline = state.pipeline?.session_id === state.lecture?.session_id
    ? state.pipeline
    : null;
  const active = sessionPipeline && ["starting", "listening", "processing", "paused", "stopping"].includes(sessionPipeline.status);
  const sessionStatus = sessionPipeline?.status || state.lecture?.status || "idle";
  const lectureTitle = sessionPipeline?.title || state.lecture?.title || "Lecture workspace";
  const sessionId = routeParts()[1] || sessionPipeline?.session_id || state.lecture?.session_id;
  const notesAvailable = Boolean(state.notesFile);
  const panel = contextPanelContent(state.panelTab, sessionId, sessionPipeline);
  const noteHtml = state.editing
    ? `<textarea id="markdown-editor" class="markdown-editor" aria-label="Edit lecture Markdown">${escapeHtml(state.notes)}</textarea>`
    : renderMarkdown(state.notes, "live-note-content");
  return shell(`<div class="workspace-shell" data-mobile-view="${escapeHtml(state.mobileTab)}">
    <header class="session-toolbar"><div class="session-title-group"><span class="course-chip">LOCAL</span><div><h1>${escapeHtml(lectureTitle)}</h1><div class="session-mini-meta">    ${state.lecture ? escapeHtml(shortDate(state.lecture.created_at)) : "This device"}</div></div><span class="save-status"><span class="status-dot"></span>${notesAvailable ? "Saved to Markdown" : "Notes initializing"}</span></div>
      <div class="session-controls"><span class="status-pill ${statusClass(sessionStatus)}"><span class="live-dot"></span>${escapeHtml(labelStatus(sessionStatus))}${state.lecture?.duration_seconds ? ` · ${escapeHtml(formatDuration(state.lecture.duration_seconds))}` : ""}</span>
      ${sessionId ? `<button class="button button-secondary button-small" data-action="open-chat" data-id="${escapeHtml(sessionId)}" aria-label="Open NOLUMI lecture chat" title="Open NOLUMI lecture chat"><span class="ai-orb small">✦</span><span>Ask NOLUMI</span></button>` : ""}
      ${["listening", "processing", "paused"].includes(sessionPipeline?.status) ? `<button class="button button-secondary" data-action="pause-session" aria-label="${sessionPipeline.status === "paused" ? "Resume recording" : "Pause recording"}">${icon(sessionPipeline.status === "paused" ? "play" : "pause")}<span>${sessionPipeline.status === "paused" ? "Resume" : "Pause"}</span></button>` : ""}
      ${active ? `<button class="button button-secondary" data-action="stop-session">${icon("close")}End session</button>` : ""}
      ${!active && state.lecture ? `<button class="icon-button delete-button" data-action="delete-lecture" data-id="${escapeHtml(state.lecture.session_id)}" data-title="${escapeHtml(lectureTitle)}" aria-label="Delete lecture" title="Delete lecture">${icon("trash", 16)}</button>` : ""}
      ${notesAvailable ? `<a class="button button-secondary" href="/api/lecture/notes/download?filename=${encodeURIComponent(state.notesFile)}">${icon("download")}Markdown</a>` : ""}
      </div>
    </header>
    ${pipelineStatusPanel(sessionPipeline, state.lecture)}
    <div class="workspace-grid">
      <main class="note-column">
        <div class="note-toolbar"><div class="toolbar-label">LECTURE NOTES</div><div class="toolbar-actions">${state.editing ? `<button class="button button-primary button-small" data-action="save-markdown">${icon("check")}Save changes</button><button class="button button-quiet button-small" data-action="cancel-edit">Cancel</button>` : `<button class="button button-secondary button-small" data-action="edit-markdown" ${notesAvailable ? "" : "disabled"}>Edit Markdown</button>`}</div></div>
        <article class="note-paper">${noteHtml || `<div class="empty-note"><span class="ai-orb">✦</span><h2>Your lecture notes will grow here</h2><p>Transcript chunks go directly to the Note Builder, which adds Markdown sections as the lecture is processed.</p></div>`}</article>
        ${state.editing ? "" : `<div class="note-source">Markdown is the source of truth · AI-drafted notes remain editable</div>`}
      </main>
      <aside class="context-panel">
        <div class="context-tabs" role="tablist" aria-label="Lecture context">
          <button id="context-transcript-tab" role="tab" tabindex="${state.panelTab === "transcript" ? "0" : "-1"}" aria-controls="lecture-context-panel" aria-selected="${state.panelTab === "transcript"}" class="${state.panelTab === "transcript" ? "selected" : ""}" data-tab="transcript">Transcript</button>
          <button id="context-activity-tab" role="tab" tabindex="${state.panelTab === "activity" ? "0" : "-1"}" aria-controls="lecture-context-panel" aria-selected="${state.panelTab === "activity"}" class="${state.panelTab === "activity" ? "selected" : ""}" data-tab="activity">AI activity</button>
          <button id="context-references-tab" role="tab" tabindex="${state.panelTab === "references" ? "0" : "-1"}" aria-controls="lecture-context-panel" aria-selected="${state.panelTab === "references"}" class="${state.panelTab === "references" ? "selected" : ""}" data-tab="references">References</button>
          <button id="context-chat-tab" role="tab" tabindex="${state.panelTab === "chat" ? "0" : "-1"}" aria-controls="lecture-context-panel" aria-selected="${state.panelTab === "chat"}" class="${state.panelTab === "chat" ? "selected" : ""}" data-tab="chat">Ask NOLUMI</button>
        </div>
        <div id="lecture-context-panel" class="context-body" role="tabpanel" aria-labelledby="context-${state.panelTab}-tab">${panel}</div>
      </aside>
    </div>
    <nav class="mobile-workspace-nav" aria-label="Workspace views">
      <button class="${state.mobileTab === "notes" ? "selected" : ""}" data-mobile-tab="notes">${icon("notes")}<span>Notes</span></button>
      <button class="${state.mobileTab === "transcript" ? "selected" : ""}" data-mobile-tab="transcript">${icon("book")}<span>Transcript</span></button>
      <button class="${state.mobileTab === "activity" ? "selected" : ""}" data-mobile-tab="activity"><span class="ai-orb small">✦</span><span>AI</span></button>
      <button class="${state.mobileTab === "chat" ? "selected" : ""}" data-mobile-tab="chat"><span class="ai-orb small">✦</span><span>Ask</span></button>
    </nav>
  </div>`, "library");
}

function library() {
  const parts = routeParts();
  const filter = parts[1] || "all";
  const query = "";
  let lectures = state.lectures;
  if (filter === "starred") lectures = lectures.filter((item) => state.starred.includes(item.notes_filename));
  if (filter === "recent") lectures = [...lectures].sort((a, b) => new Date(b.created_at) - new Date(a.created_at));
  return shell(`<main class="page library-page">
    <div class="page-heading-row"><div><p class="eyebrow">YOUR KNOWLEDGE, ORGANIZED</p><h1>Notes library</h1><p class="subheading">Browse and revisit lecture notes created in this workspace.</p></div><div class="library-tools"><label class="input-with-icon">${icon("search")}<input id="library-search" type="search" placeholder="Filter by title…" value="${escapeHtml(query)}"></label><button class="view-toggle ${state.listView ? "" : "on"}" data-action="view-grid">Grid</button><button class="view-toggle ${state.listView ? "on" : ""}" data-action="view-list">List</button></div></div>
    <div class="filter-chips"><a class="filter-chip ${filter === "all" ? "on" : ""}" href="#library">All documents <span>${state.lectures.length}</span></a><a class="filter-chip ${filter === "starred" ? "on" : ""}" href="#library/starred">Starred <span>${state.lectures.filter((item) => state.starred.includes(item.notes_filename)).length}</span></a><a class="filter-chip ${filter === "recent" ? "on" : ""}" href="#library/recent">Recently edited</a></div>
    <section id="library-results" class="${state.listView ? "library-list" : "card-grid"}" aria-label="Lecture documents">${lectures.length ? lectures.map((item) => state.listView ? `<article class="library-list-row">${lectureCard(item, true)}</article>` : lectureCard(item)).join("") : `<div class="empty-card"><h3>${filter === "starred" ? "No starred notes yet" : "No lecture records yet"}</h3><p>When you create a lecture or manual note, it will show up here.</p><button class="button button-primary" data-action="route-new">${icon("plus")}New lecture</button></div>`}</section>
  </main>`, "library");
}

function renderMarkdown(source, className = "") {
  if (!source) return "";
  return `<div class="markdown-body ${className}">${markdown.render(source)}</div>`;
}

function lectureChatMessages(sessionId) {
  if (Object.prototype.hasOwnProperty.call(state.chatHistoryBySession, sessionId)) {
    return state.chatHistoryBySession[sessionId];
  }
  const saved = safeStorageGet(`nolumi-chat-${sessionId}`, null);
  if (!Array.isArray(saved)) return [];
  state.chatHistoryBySession[sessionId] = saved
    .filter((message) =>
      message &&
      ["user", "assistant", "error"].includes(message.role) &&
      typeof message.content === "string"
    )
    .slice(-60);
  return state.chatHistoryBySession[sessionId];
}

function saveLectureChatMessages(sessionId, messages) {
  state.chatHistoryBySession[sessionId] = messages.slice(-60);
  safeStorageSet(`nolumi-chat-${sessionId}`, state.chatHistoryBySession[sessionId]);
}

function chatMessageMarkup(message) {
  if (message.role === "error") {
    return `<article class="chat-message chat-message-error"><div class="chat-avatar" aria-hidden="true">!</div><div class="chat-bubble"><strong>Couldn’t answer that</strong><p>${escapeHtml(message.content)}</p></div></article>`;
  }
  const timeLabel = message.createdAt
    ? new Date(message.createdAt).toLocaleTimeString([], { hour: "numeric", minute: "2-digit" })
    : "";
  const content = message.role === "assistant"
    ? `<div class="markdown-body">${markdown.render(message.content)}</div>`
    : `<p>${escapeHtml(message.content)}</p>`;
  return `<article class="chat-message chat-message-${message.role}"><div class="chat-avatar" aria-hidden="true">${message.role === "assistant" ? "✦" : "Y"}</div><div class="chat-bubble">${content}<small>${message.role === "assistant" ? "NOLUMI" : "You"}${timeLabel ? ` · ${escapeHtml(timeLabel)}` : ""}</small></div></article>`;
}

function lectureIsActive(sessionId) {
  return state.pipeline?.session_id === sessionId &&
    ["starting", "listening", "processing", "paused", "stopping"].includes(state.pipeline.status);
}

function chatPanelContent(sessionId, full = false) {
  if (!sessionId) {
    return `<section class="lecture-chat"><div class="chat-empty-state"><span class="ai-orb">✦</span><h2>Choose a lecture to chat</h2><p>NOLUMI answers from a lecture’s notes and transcript.</p></div></section>`;
  }
  const messages = lectureChatMessages(sessionId);
  const pending = state.chatPendingSession === sessionId;
  const active = lectureIsActive(sessionId);
  const lectureTitle = state.lecture?.session_id === sessionId
    ? state.lecture.title
    : state.lectures.find((lecture) => lecture.session_id === sessionId)?.title || "Lecture";
  const draft = state.chatDrafts[sessionId] || "";
  const transcriptCount = (state.context?.chunks || state.transcript)
    .filter((chunk) => typeof chunk.transcript === "string" && chunk.transcript.trim())
    .length;
  const noteCount = headingOutline(state.notes).length;
  const prompts = [
    { iconName: "book", label: "Catch me up", question: "Summarize what we know so far" },
    { iconName: "notes", label: "Explain simply", question: "Explain the latest concept in simpler words" },
    { iconName: "check", label: "Test my recall", question: "Give me a quick review question based on this lecture" },
  ];
  return `<section class="lecture-chat ${full ? "lecture-chat-full" : ""}" data-chat-panel="${escapeHtml(sessionId)}">
    <header class="chat-header"><span class="chat-brand-mark" aria-hidden="true">✦</span><div class="chat-header-copy"><small>YOUR LECTURE TUTOR</small><h2>Study chat</h2><p title="${escapeHtml(lectureTitle)}">${escapeHtml(lectureTitle)}</p></div><span class="chat-context-badge ${active ? "is-live" : ""}"><span></span>${active ? "Following live" : "Lecture grounded"}</span>${full ? "" : `<button class="icon-button chat-expand" data-action="open-chat" data-id="${escapeHtml(sessionId)}" aria-label="Open full chat" title="Open full chat">${icon("arrow", 16)}</button>`}</header>
    <p class="chat-context-note" data-chat-context-status>${active ? "New transcript and note updates are included as they’re saved." : "Answers draw from this lecture’s saved transcript and Markdown notes."}</p>
    <div class="chat-messages" role="log" aria-label="Conversation with NOLUMI" aria-live="polite" aria-relevant="additions text">
      ${messages.length ? messages.map(chatMessageMarkup).join("") : `<div class="chat-welcome"><div class="chat-welcome-art" aria-hidden="true"><span class="chat-welcome-orbit orbit-one"></span><span class="chat-welcome-orbit orbit-two"></span><span class="chat-welcome-star">✦</span><span class="chat-welcome-spark">✧</span></div><span class="chat-welcome-eyebrow">YOUR LECTURE, MADE CLEARER</span><h3>Let’s make this click.</h3><p>Ask for a simple explanation, connect ideas, or check what you remember. I’ll stick to what’s in this lecture.</p><div class="chat-source-chips"><span>${icon("book", 13)} ${transcriptCount} transcript ${transcriptCount === 1 ? "segment" : "segments"}</span><span>${icon("notes", 13)} ${noteCount} note ${noteCount === 1 ? "section" : "sections"}</span></div><div class="chat-prompts" aria-label="Try asking">${prompts.map((prompt) => `<button type="button" class="chat-prompt" data-chat-prompt="${escapeHtml(prompt.question)}"><span class="chat-prompt-icon">${icon(prompt.iconName, 15)}</span><span><small>${escapeHtml(prompt.label)}</small><strong>${escapeHtml(prompt.question)}</strong></span>${icon("arrow", 14)}</button>`).join("")}</div></div>`}
      ${pending ? `<div class="chat-message chat-message-assistant" role="status"><div class="chat-avatar" aria-hidden="true">✦</div><div class="chat-bubble chat-typing"><span></span><span></span><span></span><small>NOLUMI is checking the lecture…</small></div></div>` : ""}
    </div>
    <form class="lecture-chat-form" id="lecture-chat-form" data-session-id="${escapeHtml(sessionId)}">
      <label class="sr-only" for="lecture-chat-question">Ask a question about this lecture</label>
      <textarea id="lecture-chat-question" name="question" maxlength="1000" rows="2" placeholder="Ask about a concept, example, or detail…" ${pending ? "disabled" : ""}>${escapeHtml(draft)}</textarea>
      <button class="button button-primary chat-send" type="submit" aria-label="Send question" title="Send question" ${pending ? "disabled" : ""}>${icon("arrow", 17)}</button>
      <small>Enter to send · Shift + Enter for a new line</small>
    </form>
  </section>`;
}

function chatPage() {
  const sessionId = routeParts()[1];
  const liveLecture = lectureIsActive(sessionId);
  const backRoute = `${liveLecture ? "live" : "document"}/${encodeURIComponent(sessionId || "")}`;
  return shell(`<main class="page chat-page">
    <div class="chat-page-heading"><a class="breadcrumb-link" href="#${backRoute}">${icon("arrow", 15)} ${liveLecture ? "Back to live lecture" : "Back to lecture notes"}</a><div class="chat-page-title-row"><span class="chat-page-title-icon" aria-hidden="true">✦</span><div><p class="eyebrow">YOUR PERSONAL LECTURE TUTOR</p><h1>${escapeHtml(state.lecture?.title || "Ask NOLUMI")}</h1><p class="subheading">Ask freely. Answers stay grounded in this lecture.</p></div><span class="chat-page-live-badge ${liveLecture ? "is-live" : ""}"><i></i>${liveLecture ? "LIVE CONTEXT" : "LECTURE CONTEXT"}</span></div></div>
    <div class="chat-page-card">${chatPanelContent(sessionId, true)}</div>
  </main>`, "chat");
}

function searchPage() {
  const params = new URLSearchParams(window.location.hash.split("?")[1] || "");
  const initialQuery = params.get("q") || "";
  return shell(`<main class="page search-page">
    <p class="eyebrow">YOUR PERSONAL KNOWLEDGE BASE</p><h1>Search your knowledge</h1><p class="subheading">Search saved notes, transcript passages, and note headings.</p>
    <div class="global-search-card"><label>${icon("search")}<input id="global-search-input" type="search" value="${escapeHtml(initialQuery)}" placeholder="Search notes, transcripts, concepts…" aria-label="Search all lecture data"></label><button class="button button-secondary" data-action="toggle-search-filters">Filters</button>
      <div id="search-filters" class="search-filters" hidden><span>Scope:</span><label><input type="checkbox" data-scope="notes" checked> Notes</label><label><input type="checkbox" data-scope="transcripts" checked> Transcripts</label><label><input type="checkbox" data-scope="concepts" checked> Concepts</label></div>
    </div>
    <div id="recent-searches" class="recent-searches"></div><section id="search-results" class="search-results" aria-live="polite"><p class="empty-inline">Enter a search term to find matching lecture content.</p></section>
  </main>`, "search");
}

function readerPage(review = false) {
  const parts = routeParts();
  const id = parts[1];
  const lecture = state.lecture;
  const context = state.context;
  const chunks = context?.chunks || [];
  const flagged = chunks.filter((chunk) =>
    chunk.status === "needs_review" ||
    chunk.transcription_quality?.review_recommended ||
    chunk.note_status === "error"
  );
  const noteSections = headingOutline(state.notes).slice(0, 10);
  const outline = review
    ? headingOutline(state.notes)
    : collectDocumentOutline(state.documentRecord?.editor_doc);
  return shell(`<div class="reader-topbar"><a href="#library" class="breadcrumb-link">${icon("arrow", 15)} Library</a><span class="reader-title">${escapeHtml(state.documentRecord?.title || lecture?.title || "Lecture notes")}</span><span class="spacer"></span><span class="save-status" id="document-save-status"><span class="status-dot"></span>${review ? "Saved Markdown" : "Saved document"}</span>${!review && state.documentRecord ? `<button class="button button-secondary" data-action="rename-document">Rename</button><button class="button button-secondary" data-action="save-document-now">Save now</button><button class="button button-secondary" data-action="save-document-version">Save version</button><button class="button button-secondary" data-action="document-version-history">History</button><button class="button button-secondary" data-action="export-document-markdown">${icon("download")}Markdown</button>` : ""}${lecture ? `<a class="button button-secondary" href="#chat/${encodeURIComponent(lecture.session_id)}"><span class="ai-orb small">✦</span>Ask NOLUMI</a>` : ""}<button class="button button-secondary" data-action="print-note">Print / PDF</button>${lecture ? `<button class="icon-button delete-button" data-action="delete-lecture" data-id="${escapeHtml(lecture.session_id)}" data-title="${escapeHtml(lecture.title)}" aria-label="Delete lecture" title="Delete lecture">${icon("trash", 16)}</button>` : ""}</div>
    <main class="${review ? "page review-page" : "reader-layout"}">
      ${review ? `<section class="review-hero"><span class="status-pill status-good">Session record · ${escapeHtml(labelStatus(lecture?.status))}</span><h1>Your lecture notes are ready.</h1><p>${escapeHtml(lecture?.title || "Lecture notes")} · ${escapeHtml(lecture?.duration_seconds ? formatDuration(lecture.duration_seconds) : "Duration unavailable")} · ${chunks.length} transcript chunks</p><div class="review-actions"><button class="button button-secondary" data-action="open-transcript">${icon("book")}Review transcript</button><a class="button button-primary" href="#document/${encodeURIComponent(id || "")}">Continue reading ${icon("arrow", 15)}</a></div></section>` : ""}
      <div class="reader-content-wrap">
        ${!review ? `<aside class="document-outline"><p class="eyebrow">DOCUMENT OUTLINE</p>${outline.length ? outline.map(({ text, level }, index) => `<button class="outline-link level-${level}" data-action="jump-document-heading" data-index="${index}">${escapeHtml(text)}</button>`).join("") : `<p class="empty-inline">Headings will appear as you write.</p>`}</aside>` : ""}
        <article class="reader-document">${review ? renderMarkdown(state.notes, "reader-markdown") : `${state.documentSyncWarning ? `<div class="document-sync-warning" role="status">${escapeHtml(state.documentSyncMessage)}</div>` : ""}<div class="document-toolbar-wrap">${editorToolbar()}</div><div id="rich-document-editor"></div><footer class="document-statusbar"><span id="document-word-count">0 words · 0 characters</span><span id="document-status-detail">Autosave is ready</span></footer>`}</article>
        ${review ? `<aside class="review-sidebar">
          <section class="review-side-card attention-card"><h2>Review suggestions <span>${flagged.length}</span></h2>${flagged.length ? flagged.slice(0, 8).map((chunk) => {
            const reason = chunk.note_status === "error"
              ? chunk.error || "The Note Builder could not process this transcript chunk."
              : `Transcription quality flags: ${(chunk.transcription_quality?.flags || []).join(", ") || "manual review recommended"}.`;
            return `<article><strong>${escapeHtml(chunk.timestamp || `Chunk ${chunk.chunk_id}`)}</strong><p>${escapeHtml(reason)}</p><button class="text-button" data-action="jump-transcript" data-chunk="${escapeHtml(chunk.chunk_id)}">Open transcript chunk ${icon("arrow", 14)}</button></article>`;
          }).join("") : `<p>No chunks are currently flagged for review.</p>`}</section>
          <section class="review-side-card"><h2>Note outline</h2>${noteSections.length ? `<ul>${noteSections.map((section) => `<li>${escapeHtml(section.text)}</li>`).join("")}</ul>` : `<p>Note sections will appear here as the Markdown is built.</p>`}</section>
          <section class="review-side-card"><h2>Transcript</h2><p>${chunks.length} saved chunks${flagged.length ? ` · ${flagged.length} flagged for review` : ""}</p><button class="button button-secondary button-small" data-action="open-transcript">View transcript</button></section>
        </aside>` : ""}
      </div>
    </main>`, "library");
}

function headingOutline(source) {
  const matches = [];
  for (const match of source.matchAll(/^(#{2,4})\s+(.+)$/gm)) {
    const text = match[2].replace(/[*_`]/g, "").trim();
    const slug = text.toLowerCase().replace(/[^\p{L}\p{N}\s-]/gu, "").trim().replace(/\s+/g, "-");
    matches.push({ text, id: slug || `section-${matches.length + 1}`, level: match[1].length });
  }
  return matches;
}

function settingsPage() {
  const settings = state.settings;
  return shell(`<main class="page settings-page">
    <div class="page-heading-row"><div><p class="eyebrow">MAKE THIS SPACE YOURS</p><h1>Settings</h1><p class="subheading">Manage the appearance and comfort of your local workspace.</p></div><span id="settings-saved" class="status-pill status-good">Saved on this device</span></div>
    <section class="settings-card"><h2>Account</h2><div class="local-account"><span class="avatar avatar-large">N</span><div><strong>Local workspace</strong><p>No account or remote profile is configured.</p></div></div></section>
    <section class="settings-card"><h2>Appearance</h2><div class="theme-options"><label class="theme-option ${settings.theme === "light" ? "chosen" : ""}"><span><strong>Luminous Paper (Light)</strong><small>Warm paper canvas · Default</small></span><input type="radio" name="theme" value="light" ${settings.theme === "light" ? "checked" : ""}></label><label class="theme-option dark-option ${settings.theme === "dark" ? "chosen" : ""}"><span><strong>Evening Ink (Dark)</strong><small>Low-glare study canvas</small></span><input type="radio" name="theme" value="dark" ${settings.theme === "dark" ? "checked" : ""}></label></div></section>
    <section class="settings-card"><h2>Editor &amp; note preferences</h2><label class="setting-row"><span><strong>Protect generated notes</strong><small>New AI sections append to Markdown; they do not overwrite existing text.</small></span><input type="checkbox" data-setting="protect_edits" ${settings.protect_edits ? "checked" : ""}></label><label class="setting-row"><span><strong>Reduced motion</strong><small>Reduce transitions and animated indicators.</small></span><input type="checkbox" data-setting="reduced_motion" ${settings.reduced_motion ? "checked" : ""}></label></section>
    <section class="settings-card privacy-card"><div><h2>Privacy &amp; audio retention</h2><p>Lecture audio, transcripts, notes, and settings are stored in the application’s local project folders. API credentials remain on the backend.</p></div><span class="status-pill status-neutral">Local files</span></section>
  </main>`, "settings");
}

function pageFor(route) {
  const parts = route.split("/");
  if (parts[0] === "new") return newSession();
  if (parts[0] === "live") return liveWorkspace();
  if (parts[0] === "chat") return chatPage();
  if (parts[0] === "library") return library();
  if (parts[0] === "search") return searchPage();
  if (parts[0] === "document") return readerPage(false);
  if (parts[0] === "review") return readerPage(true);
  if (parts[0] === "settings") return settingsPage();
  return dashboard();
}

async function loadBaseData() {
  const [lecturePayload, status, settings] = await Promise.all([
    api("/api/lectures"),
    api("/api/lecture/status"),
    api("/api/settings")
  ]);
  state.lectures = lecturePayload.lectures || [];
  state.pipeline = status;
  state.settings = settings;
  applySettings();
  document.querySelectorAll('.theme-option input[name="theme"]').forEach((input) => {
    input.closest(".theme-option")?.classList.toggle("chosen", input.value === state.settings.theme);
  });
}

function applySettings() {
  document.documentElement.dataset.theme = state.settings.theme || "light";
  document.documentElement.dataset.reducedMotion = String(Boolean(state.settings.reduced_motion));
}

async function loadLecture(sessionId) {
  if (!sessionId) {
    state.lecture = null;
    state.context = null;
    state.transcript = [];
    state.notes = "";
    state.notesFile = null;
    state.notesRevision = 0;
    state.documentSourceMarkdown = "";
    state.documentRecord = null;
    return;
  }
  if (state.lecture?.session_id !== sessionId) state.documentRecord = null;
  const result = await api(`/api/lectures/${encodeURIComponent(sessionId)}`);
  state.lecture = result.lecture;
  state.context = result.context;
  const transcript = await api(`/api/lectures/${encodeURIComponent(sessionId)}/transcript`);
  state.transcript = transcript.chunks || [];
  state.notesFile = result.lecture.notes_filename;
  if (state.notesFile && !state.editing) {
    const notes = await api(`/api/lecture/notes?filename=${encodeURIComponent(state.notesFile)}`);
    state.notes = notes.markdown || "";
    state.notesRevision = notes.revision || 0;
    state.documentSourceMarkdown = state.notes;
  } else if (!state.notesFile && !state.editing) {
    state.notes = "";
    state.notesRevision = 0;
    state.documentSourceMarkdown = "";
  }
}

async function loadLectureDocument(sessionId) {
  try {
    const result = await api(
      `/api/lectures/${encodeURIComponent(sessionId)}/document`
    );
    state.documentRecord = result.document;
    state.documentSyncWarning =
      !Number.isInteger(result.document.source_markdown_offset) ||
      !Number.isInteger(result.document.source_markdown_revision);
    state.documentSyncMessage = state.documentSyncWarning
      ? "This older document has no safe AI-sync checkpoint. Its content was preserved."
      : "";
    if (!state.documentSyncWarning) {
      try {
        await syncDocumentFromMarkdown(state.notes, state.notesRevision);
      } catch (error) {
        state.documentSyncWarning = true;
        state.documentSyncMessage = `New AI notes were not merged: ${error.message}`;
      }
    }
    return;
  } catch (error) {
    if (error.status !== 404 || error.code !== "document_not_found") throw error;
  }
  const markdown = state.notes || `# ${state.lecture?.title || "Lecture notes"}\n\n`;
  const result = await api(
    `/api/lectures/${encodeURIComponent(sessionId)}/document`,
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        title: state.lecture?.title || "Lecture notes",
        editor_doc: parseMarkdownDocument(markdown),
        source_markdown_revision: state.notesRevision,
        source_markdown_offset: markdown.length,
      }),
    }
  );
  state.documentRecord = result.document;
  state.documentSourceMarkdown = markdown;
  state.documentSyncWarning = false;
  state.documentSyncMessage = "";
}

async function syncDocumentFromMarkdown(markdown, revision) {
  const record = state.documentRecord;
  if (!record || !Number.isInteger(record.source_markdown_offset)) return;
  if (!Number.isInteger(revision)) return;
  const source = state.documentSourceMarkdown;
  if (!markdown.startsWith(source)) {
    state.documentSyncWarning = true;
    state.documentSyncMessage = "The source Markdown changed unexpectedly. AI notes were not merged.";
    setDocumentSaveStatus("AI note update needs review", true);
    return;
  }
  const delta = markdown.slice(record.source_markdown_offset);
  if (!delta.trim() || markdown.length <= record.source_markdown_offset) return;
  const nextRevision = Math.max(
    revision,
    (record.source_markdown_revision || 0) + 1
  );
  const nodes = parseMarkdownDocument(delta).content.filter((node) =>
    node.type !== "paragraph" || node.content?.length
  );
  if (!nodes.length) return;
  const response = await api(
    `/api/documents/${encodeURIComponent(record.document_id)}/append-ai`,
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        expected_revision: record.revision,
        source_markdown_revision: record.source_markdown_revision,
        source_markdown_offset: record.source_markdown_offset,
        new_source_markdown_revision: nextRevision,
        new_markdown_offset: markdown.length,
        nodes,
      }),
    }
  );
  state.documentRecord = response.document;
  state.documentSourceMarkdown = markdown;
  state.notes = markdown;
  state.notesRevision = revision;
  state.documentSyncWarning = false;
  state.documentSyncMessage = "";
  if (state.documentEditor) {
    state.suppressEditorSave = true;
    state.documentEditor.commands.insertContentAt(
      state.documentEditor.state.doc.content.size,
      nodes,
      { updateSelection: false }
    );
    state.suppressEditorSave = false;
    updateDocumentEditorUI();
  }
}

function mountDocumentEditor() {
  const element = document.querySelector("#rich-document-editor");
  if (!element || !state.documentRecord) return;
  state.documentEditor = createDocumentEditor({
    element,
    content: state.documentRecord.editor_doc,
    onUpdate: ({ editor }) => {
      if (state.suppressEditorSave) return;
      state.documentDirty = true;
      const key = `nolumi-document-draft-${state.documentRecord.document_id}`;
      safeStorageSet(key, {
        base_revision: state.documentRecord.revision,
        title: state.documentRecord.title,
        editor_doc: editor.getJSON(),
        saved_at: new Date().toISOString(),
      });
      updateDocumentEditorUI();
      scheduleDocumentSave();
    },
    onSelectionUpdate: () => updateEditorToolbarState(),
  });
  const draftKey = `nolumi-document-draft-${state.documentRecord.document_id}`;
  const draft = safeStorageGet(draftKey, null);
  if (
    draft &&
    draft.editor_doc?.type === "doc" &&
    Number.isInteger(draft.base_revision)
  ) {
    const sameRevision = draft.base_revision === state.documentRecord.revision;
    const restore = window.confirm(
      sameRevision
        ? "Recover unsaved document changes from this browser?"
        : "A browser draft is based on an older document revision. Restore it over the current document?"
    );
    if (restore) {
      state.suppressEditorSave = true;
      state.documentEditor.commands.setContent(draft.editor_doc, { emitUpdate: false });
      state.suppressEditorSave = false;
      state.documentRecord.title = draft.title || state.documentRecord.title;
      state.documentDirty = true;
      scheduleDocumentSave();
    } else if (sameRevision) {
      safeStorageRemove(draftKey);
    }
  }
  updateDocumentEditorUI();
  updateEditorToolbarState();
}

function updateDocumentEditorUI() {
  const editor = state.documentEditor;
  const record = state.documentRecord;
  if (!editor || !record) return;
  const outline = collectDocumentOutline(editor.getJSON());
  const outlineElement = document.querySelector(".document-outline");
  if (outlineElement) {
    outlineElement.innerHTML = `<p class="eyebrow">DOCUMENT OUTLINE</p>${outline.length ? outline.map(({ text, level }, index) => `<button class="outline-link level-${level}" data-action="jump-document-heading" data-index="${index}">${escapeHtml(text)}</button>`).join("") : `<p class="empty-inline">Headings will appear as you write.</p>`}`;
  }
  const counts = countDocumentWords(editor.getJSON());
  const countElement = document.querySelector("#document-word-count");
  if (countElement) {
    countElement.textContent = `${counts.words} words · ${counts.characters} characters`;
  }
  const titleElement = document.querySelector(".reader-title");
  if (titleElement) titleElement.textContent = record.title;
}

function updateEditorToolbarState() {
  const editor = state.documentEditor;
  if (!editor) return;
  const activeCommands = {
    bold: "bold",
    italic: "italic",
    underline: "underline",
    strike: "strike",
    bulletList: "bulletList",
    orderedList: "orderedList",
    taskList: "taskList",
    blockquote: "blockquote",
    codeBlock: "codeBlock",
  };
  for (const [action, type] of Object.entries(activeCommands)) {
    document.querySelector(`[data-editor-action="${action}"]`)
      ?.classList.toggle("is-active", editor.isActive(type));
  }
  const tableTools = document.querySelector(".editor-table-tools");
  if (tableTools) tableTools.hidden = !editor.isActive("table");
  const undo = document.querySelector('[data-editor-action="undo"]');
  const redo = document.querySelector('[data-editor-action="redo"]');
  if (undo) undo.disabled = !editor.can().undo();
  if (redo) redo.disabled = !editor.can().redo();
  const blockType = document.querySelector('[data-editor-select="blockType"]');
  if (blockType) {
    const heading = [1, 2, 3, 4].find((level) =>
      editor.isActive("heading", { level })
    );
    blockType.value = heading ? String(heading) : editor.isActive("codeBlock")
      ? "codeBlock"
      : "paragraph";
  }
  const textStyle = editor.getAttributes("textStyle");
  const fontFamily = document.querySelector('[data-editor-select="fontFamily"]');
  const fontSize = document.querySelector('[data-editor-select="fontSize"]');
  const codeLanguage = document.querySelector('[data-editor-select="codeLanguage"]');
  if (fontFamily) fontFamily.value = textStyle.fontFamily || "";
  if (fontSize) fontSize.value = textStyle.fontSize || "";
  if (codeLanguage) codeLanguage.value = editor.getAttributes("codeBlock").language || "";
}

function scheduleDocumentSave() {
  clearTimeout(state.documentSaveTimer);
  setDocumentSaveStatus("Unsaved changes");
  state.documentSaveTimer = setTimeout(() => {
    saveDocumentNow().catch((error) => {
      setDocumentSaveStatus("Save failed", true);
      notify(error.message, true);
    });
  }, 800);
}

function setDocumentSaveStatus(message, failed = false) {
  const status = document.querySelector("#document-save-status");
  if (status) {
    status.classList.toggle("status-error", failed);
    status.innerHTML = `<span class="status-dot"></span>${escapeHtml(message)}`;
  }
  const detail = document.querySelector("#document-status-detail");
  if (detail) detail.textContent = message;
}

async function saveDocumentNow() {
  if (!state.documentEditor || !state.documentRecord || !state.documentDirty) return;
  if (state.documentSavePromise) {
    await state.documentSavePromise;
    if (state.documentDirty) return saveDocumentNow();
    return;
  }
  clearTimeout(state.documentSaveTimer);
  const editor = state.documentEditor;
  const record = state.documentRecord;
  const snapshot = editor.getJSON();
  const title = record.title;
  state.documentSaving = true;
  setDocumentSaveStatus("Saving…");
  const request = (async () => {
    const result = await api(`/api/documents/${encodeURIComponent(record.document_id)}`, {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        expected_revision: record.revision,
        title,
        editor_doc: snapshot,
      }),
    });
    state.documentRecord = result.document;
    const changedDuringSave = JSON.stringify(editor.getJSON()) !== JSON.stringify(snapshot);
    state.documentDirty = changedDuringSave;
    if (!changedDuringSave) {
      safeStorageRemove(`nolumi-document-draft-${record.document_id}`);
      setDocumentSaveStatus("Saved");
    } else {
      setDocumentSaveStatus("Saving newer edits…");
      scheduleDocumentSave();
    }
    updateDocumentEditorUI();
  })();
  state.documentSavePromise = request.finally(() => {
    state.documentSaving = false;
    state.documentSavePromise = null;
  });
  await state.documentSavePromise;
}

async function disposeDocumentEditor() {
  clearTimeout(state.documentSaveTimer);
  if (state.documentEditor && state.documentDirty) {
    try {
      await saveDocumentNow();
    } catch (error) {
      notify(`Unsaved editor changes were kept in this browser: ${error.message}`, true);
    }
  }
  state.documentEditor?.destroy();
  state.documentEditor = null;
}

async function createDocumentVersion() {
  if (!state.documentRecord) return;
  await saveDocumentNow();
  const result = await api(
    `/api/documents/${encodeURIComponent(state.documentRecord.document_id)}/versions`,
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ expected_revision: state.documentRecord.revision }),
    }
  );
  state.documentRecord = result.document;
  notify(`Version ${result.document.version} saved.`);
}

async function showDocumentVersionHistory() {
  if (!state.documentRecord) return;
  await saveDocumentNow();
  const result = await api(
    `/api/documents/${encodeURIComponent(state.documentRecord.document_id)}/versions`
  );
  const dialog = document.createElement("dialog");
  dialog.className = "document-history-dialog";
  const versions = [...result.versions].reverse();
  dialog.innerHTML = `<form method="dialog"><h2>Version history</h2><button class="icon-button" aria-label="Close version history">×</button></form><div class="document-history-list">${versions.length ? versions.map((version) => `<div class="document-history-item"><span><strong>Version ${version.version}</strong><br><small>${escapeHtml(shortDate(version.created_at))} · ${escapeHtml(version.title)}</small></span><button class="button button-secondary button-small" data-action="restore-document-version" data-version="${version.version}">Restore</button></div>`).join("") : `<p class="empty-inline">No saved versions yet.</p>`}</div>`;
  root.append(dialog);
  dialog.addEventListener("close", () => dialog.remove(), { once: true });
  dialog.showModal();
}

async function restoreDocumentVersion(version) {
  if (!state.documentRecord || !Number.isInteger(version)) return;
  await saveDocumentNow();
  const result = await api(
    `/api/documents/${encodeURIComponent(state.documentRecord.document_id)}/versions/${version}/restore`,
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ expected_revision: state.documentRecord.revision }),
    }
  );
  state.documentRecord = result.document;
  state.suppressEditorSave = true;
  state.documentEditor.commands.setContent(result.document.editor_doc, { emitUpdate: false });
  state.suppressEditorSave = false;
  state.documentDirty = false;
  localStorage.removeItem(`nolumi-document-draft-${result.document.document_id}`);
  updateDocumentEditorUI();
  updateEditorToolbarState();
  document.querySelector(".document-history-dialog")?.close();
  setDocumentSaveStatus(`Restored version ${version}`);
  notify(`Restored version ${version}.`);
}

function jumpToDocumentHeading(index) {
  const editor = state.documentEditor;
  if (!editor || !Number.isInteger(index)) return;
  let headingPosition = null;
  let headingIndex = 0;
  editor.state.doc.descendants((node, position) => {
    if (headingPosition !== null) return false;
    if (node.type.name !== "heading") return;
    if (headingIndex === index) {
      headingPosition = position + 1;
      return false;
    }
    headingIndex += 1;
  });
  if (headingPosition !== null) {
    editor.chain().focus().setTextSelection(headingPosition).run();
    editor.view.dom.querySelectorAll("h1,h2,h3,h4").forEach((heading, current) => {
      if (current === index) heading.scrollIntoView({ behavior: "smooth", block: "start" });
    });
  }
}

function exportDocumentMarkdown() {
  if (!state.documentEditor || !state.documentRecord) return;
  const markdown = serializeDocumentMarkdown(state.documentEditor);
  const blob = new Blob([markdown], { type: "text/markdown;charset=utf-8" });
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = `${state.documentRecord.title.replace(/[^\w.-]+/g, "_") || "document"}.md`;
  link.click();
  URL.revokeObjectURL(url);
}

async function syncRouteData() {
  const parts = routeParts();
  state.route = currentRoute();
  if (!["dashboard", "new", "live", "chat", "library", "search", "document", "review", "settings"].includes(parts[0])) {
    window.location.hash = "dashboard";
    return;
  }
  if (["live", "chat", "document", "review"].includes(parts[0])) {
    let id = parts[1];
    if (!id && parts[0] === "live") {
      id = state.pipeline?.session_id || state.lectures[0]?.session_id;
    }
    if (id) {
      await loadLecture(decodeURIComponent(id));
      if (parts[0] === "document") {
        await loadLectureDocument(decodeURIComponent(id));
      }
    }
    else {
      state.lecture = null;
      state.context = null;
      state.transcript = [];
      state.notes = "";
      state.notesFile = null;
    }
  }
}

async function render() {
  const generation = ++renderGeneration;
  try {
    await disposeDocumentEditor();
    await loadBaseData();
    await syncRouteData();
    if (generation !== renderGeneration) return;
    root.innerHTML = pageFor(state.route);
    if (state.route.startsWith("live")) {
      state._liveKey = liveRenderKey();
      const liveShell = document.querySelector(".workspace-shell");
      if (liveShell) liveShell.dataset.mobileView = state.mobileTab;
    }
    wirePage();
    if (state.route.startsWith("document/")) mountDocumentEditor();
    await enhanceRenderedNotes();
    if (state.route.startsWith("search")) {
      const query = new URLSearchParams(window.location.hash.split("?")[1] || "").get("q");
      if (query) runSearch(query);
      else renderRecentSearches();
    }
  } catch (error) {
    if (generation !== renderGeneration) return;
    root.innerHTML = `<main class="fatal-error"><div class="error-mark">!</div><h1>NOLUMI could not load this view</h1><p>${escapeHtml(error.message)}</p><button class="button button-primary" data-action="retry">Try again</button></main><div id="toast" class="toast" role="status"></div>`;
    wireGlobalActions();
  }
}

async function refreshLive() {
  const isLiveRoute = currentRoute().startsWith("live");
  const isChatRoute = currentRoute().startsWith("chat");
  const isDocumentRoute = currentRoute().startsWith("document");
  if (!isLiveRoute && !isChatRoute && !isDocumentRoute) return;
  try {
    if (isDocumentRoute) {
      state.pipeline = await api("/api/lecture/status");
      const sessionId = routeParts()[1];
      if (
        state.pipeline.session_id === sessionId &&
        state.pipeline.notes_revision > state.notesRevision
      ) {
        const latestNotes = await api(
          `/api/lecture/notes?filename=${encodeURIComponent(state.notesFile)}`
        );
        await syncDocumentFromMarkdown(
          latestNotes.markdown || "",
          latestNotes.revision || 0
        );
      }
      return;
    }
    const before = state._liveKey || liveRenderKey();
    state.pipeline = await api("/api/lecture/status");
    const sessionId = routeParts()[1] || state.pipeline.session_id;
    if (sessionId) await loadLecture(sessionId);
    if (isChatRoute) {
      updateChatContextStatus(sessionId);
      return;
    }
    const after = liveRenderKey();
    if (before !== after && !state.editing) {
      const oldTranscript = document.querySelector("#transcript-list");
      const scroll = oldTranscript?.scrollTop || 0;
      const autoFollow = document.querySelector("#auto-follow")?.checked ?? state.autoFollow;
      root.innerHTML = pageFor(state.route);
      state._liveKey = after;
      wirePage();
      await enhanceRenderedNotes();
      const transcriptList = document.querySelector("#transcript-list");
      if (transcriptList) {
        transcriptList.scrollTop = autoFollow ? transcriptList.scrollHeight : scroll;
      }
    }
  } catch (error) {
    notify(error.message, true);
  }
}

function wireGlobalActions() {
  if (globalListenersWired) return;
  globalListenersWired = true;
  root.addEventListener("click", handleClick);
  root.addEventListener("change", handleChange);
  root.addEventListener("input", handleInput);
  root.addEventListener("submit", handleSubmit);
  root.addEventListener("keydown", handleKeydown);
}

function wirePage() {
  wireGlobalActions();
  const editor = document.querySelector("#markdown-editor");
  if (editor) editor.focus();
  if (state._focusContextTab) {
    document.querySelector(`#context-${state._focusContextTab}-tab`)?.focus();
    state._focusContextTab = null;
  }
  document.querySelector(".workspace-shell")?.setAttribute("data-mobile-view", state.mobileTab);
  if (currentRoute() === "new") {
    const mode = new URLSearchParams(window.location.hash.split("?")[1] || "").get("mode");
    setupSessionMode(["upload", "manual"].includes(mode) ? mode : "live");
  }
  if (currentRoute().startsWith("library")) {
    const input = document.querySelector("#library-search");
    input?.addEventListener("input", () => filterLibrary(input.value));
  }
  if (currentRoute().startsWith("live")) {
    document.querySelector("#transcript-search")?.addEventListener("input", (event) => filterTranscript(event.target.value));
  }
}

function setupSessionMode(mode) {
  document.querySelectorAll(".mode-tab").forEach((tab) => {
    const selected = tab.dataset.mode === mode;
    tab.classList.toggle("selected", selected);
    tab.setAttribute("aria-selected", String(selected));
    tab.tabIndex = selected ? 0 : -1;
  });
  const upload = document.querySelector("#upload-field");
  const capture = document.querySelector("#capture-info");
  const button = document.querySelector("#start-session span");
  if (upload) upload.hidden = mode !== "upload";
  if (capture) capture.hidden = mode !== "live";
  if (button) button.textContent = mode === "upload" ? "Process uploaded audio" : mode === "manual" ? "Create empty notebook" : "Start live lecture";
  document.querySelector("#start-session")?.setAttribute("data-mode", mode);
  document.querySelector("#session-form")?.setAttribute("aria-labelledby", `mode-${mode}`);
}

function filterLibrary(query) {
  const needle = query.trim().toLowerCase();
  document.querySelectorAll("#library-results .lecture-card").forEach((card) => {
    card.hidden = needle && !card.textContent.toLowerCase().includes(needle);
  });
}

function filterTranscript(query) {
  const needle = query.trim().toLowerCase();
  document.querySelectorAll(".transcript-chunk").forEach((item) => {
    item.hidden = needle && !item.textContent.toLowerCase().includes(needle);
  });
}

function renderRecentSearches() {
  const recent = safeStorageGet("nolumi-recent-searches", []);
  const target = document.querySelector("#recent-searches");
  if (!target) return;
  target.innerHTML = recent.length
    ? `<span>Recent:</span>${recent.slice(0, 6).map((item) => `<button class="recent-chip" data-action="repeat-search" data-query="${escapeHtml(item)}">${escapeHtml(item)}</button>`).join("")}`
    : "";
}

function highlightSnippet(snippet, query) {
  const safe = escapeHtml(snippet);
  const escapedQuery = escapeHtml(query);
  if (!escapedQuery) return safe;
  const expression = new RegExp(`(${escapedQuery.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")})`, "ig");
  return safe.replace(expression, "<mark>$1</mark>");
}

async function runSearch(query = "") {
  const target = document.querySelector("#search-results");
  if (!target) return;
  const requestId = ++searchRequestId;
  const trimmed = query.trim();
  if (!trimmed) {
    target.innerHTML = `<p class="empty-inline">Enter a search term to find matching lecture content.</p>`;
    return;
  }
  target.innerHTML = `<p class="loading-line">Searching saved lecture data…</p>`;
  const scopes = [...document.querySelectorAll("[data-scope]:checked")].map((item) => item.dataset.scope);
  try {
    const payload = await api(`/api/search?q=${encodeURIComponent(trimmed)}`);
    if (requestId !== searchRequestId || !document.querySelector("#search-results")) return;
    const results = payload.results.filter((item) => {
      if (item.kind === "note") return scopes.includes("notes");
      if (item.kind === "transcript") return scopes.includes("transcripts");
      return scopes.includes("concepts");
    });
    const recent = safeStorageGet("nolumi-recent-searches", []);
    safeStorageSet("nolumi-recent-searches", [trimmed, ...recent.filter((item) => item.toLowerCase() !== trimmed.toLowerCase())].slice(0, 8));
    renderRecentSearches();
    target.innerHTML = `<p class="result-count">${results.length} match${results.length === 1 ? "" : "es"} for “${escapeHtml(trimmed)}”</p>${results.length ? results.map((item) => `<button class="search-result" data-action="open-document" data-id="${escapeHtml(item.session_id)}"><span class="result-meta">${escapeHtml(item.kind)}${item.timestamp ? ` · ${escapeHtml(item.timestamp)}` : ""}<span>${escapeHtml(item.title)}</span></span><span class="result-snippet">${highlightSnippet(item.snippet, trimmed)}</span></button>`).join("") : `<div class="empty-card"><h3>No matching lecture content</h3><p>Try a different phrase or enable more search scopes.</p></div>`}`;
  } catch (error) {
    if (requestId === searchRequestId && document.querySelector("#search-results")) {
      target.innerHTML = `<p class="inline-error">${escapeHtml(error.message)}</p>`;
    }
  }
}

async function enhanceRenderedNotes() {
  const containers = document.querySelectorAll(".markdown-body");
  containers.forEach((container) => {
    const used = new Set();
    container.querySelectorAll("h1,h2,h3,h4").forEach((heading) => {
      const base = heading.textContent.toLowerCase().trim().replace(/[^\p{L}\p{N}\s-]/gu, "").replace(/\s+/g, "-") || "section";
      let id = base;
      let count = 2;
      while (used.has(id)) id = `${base}-${count++}`;
      used.add(id);
      heading.id = id;
    });
    container.querySelectorAll("img").forEach((image) => {
      image.loading = "lazy";
      image.referrerPolicy = "no-referrer";
      image.alt ||= "Lecture-related visual";
    });
  });
  for (const element of document.querySelectorAll(".mermaid[data-source]")) {
    element.textContent = element.dataset.source;
  }
  const diagrams = [...document.querySelectorAll(".mermaid[data-source]")];
  if (diagrams.length) {
    try {
      const { default: mermaid } = await import("mermaid");
      mermaid.initialize({
        startOnLoad: false,
        securityLevel: "strict",
        theme: "neutral",
        fontFamily: "DM Sans, sans-serif"
      });
      await mermaid.run({ nodes: diagrams });
    } catch {
      diagrams.forEach((diagram) => {
        const code = document.createElement("pre");
        code.className = "diagram-error";
        code.textContent = `Diagram syntax could not be rendered.\n\n${diagram.dataset.source}`;
        diagram.replaceWith(code);
      });
    }
  }
  const charts = [...document.querySelectorAll("canvas.note-chart")];
  if (charts.length) {
    const { default: Chart } = await import("chart.js/auto");
    charts.forEach((canvas) => {
    try {
      const chart = JSON.parse(canvas.dataset.chart);
      if (!isValidChart(chart)) throw new Error("Invalid chart data");
      new Chart(canvas, {
        type: chart.type,
        data: {
          labels: chart.labels,
          datasets: chart.datasets.map((dataset, index) => ({
            ...dataset,
            backgroundColor: dataset.backgroundColor || ["#5b55d6", "#35a996", "#e7a954", "#9d8bd4"][index % 4],
            borderColor: dataset.borderColor || ["#5b55d6", "#35a996", "#e7a954", "#9d8bd4"][index % 4],
            borderWidth: dataset.borderWidth || 1,
          })),
        },
        options: {
          responsive: true,
          maintainAspectRatio: false,
          plugins: {
            legend: { display: chart.type !== "bar" || chart.datasets.length > 1 },
            title: { display: Boolean(chart.title), text: chart.title || "" },
          },
        },
      });
    } catch {
      const fallback = document.createElement("p");
      fallback.className = "chart-error";
      fallback.textContent = "This chart could not be rendered from the supplied data.";
      canvas.replaceWith(fallback);
    }
    });
  }
}

async function saveSettings(change) {
  state.settings = await api("/api/settings", {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(change),
  });
  applySettings();
  notify("Settings saved on this device.");
}

function refreshChatPanels(sessionId, focus = false) {
  document.querySelectorAll("[data-chat-panel]").forEach((panel) => {
    if (panel.dataset.chatPanel !== sessionId) return;
    const full = panel.classList.contains("lecture-chat-full");
    const template = document.createElement("template");
    template.innerHTML = chatPanelContent(sessionId, full);
    panel.replaceWith(template.content.firstElementChild);
  });
  document.querySelectorAll(`[data-chat-panel="${CSS.escape(sessionId)}"] .chat-messages`).forEach((messages) => {
    messages.scrollTop = messages.scrollHeight;
  });
  if (focus) document.querySelector("#lecture-chat-question")?.focus();
  enhanceRenderedNotes().catch((error) => notify(error.message, true));
}

function updateChatContextStatus(sessionId) {
  const active = lectureIsActive(sessionId);
  document.querySelectorAll("[data-chat-panel]").forEach((panel) => {
    if (panel.dataset.chatPanel !== sessionId) return;
    const badge = panel.querySelector(".chat-context-badge");
    const note = panel.querySelector("[data-chat-context-status]");
    if (badge) {
      badge.classList.toggle("is-live", active);
      badge.innerHTML = `<span></span>${active ? "Live lecture" : "Lecture context"}`;
    }
    if (note) {
      note.textContent = active
        ? "New transcript and note updates are included as they’re saved."
        : "Answers draw from this lecture’s saved transcript and Markdown notes.";
    }
  });
}

async function sendLectureQuestion(sessionId, question) {
  if (!sessionId || state.chatPendingSession) return;
  const messages = lectureChatMessages(sessionId);
  const conversation = messages
    .filter((message) => message.role === "user" || message.role === "assistant")
    .slice(-8)
    .map(({ role, content }) => ({ role, content: content.slice(0, 1500) }));
  const requestId = `${Date.now()}-${Math.random()}`;
  messages.push({ role: "user", content: question, createdAt: new Date().toISOString(), requestId });
  saveLectureChatMessages(sessionId, messages);
  state.chatDrafts[sessionId] = "";
  state.chatPendingSession = sessionId;
  refreshChatPanels(sessionId);
  try {
    const response = await api(`/api/lectures/${encodeURIComponent(sessionId)}/ask`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ question, conversation }),
    });
    const updatedMessages = lectureChatMessages(sessionId);
    updatedMessages.push({
      role: "assistant",
      content: response.answer,
      createdAt: new Date().toISOString(),
    });
    saveLectureChatMessages(sessionId, updatedMessages);
  } catch (error) {
    const updatedMessages = lectureChatMessages(sessionId).filter(
      (message) => message.requestId !== requestId
    );
    updatedMessages.push({
      role: "error",
      content: error.message || "The answer could not be generated. Please try again.",
      createdAt: new Date().toISOString(),
    });
    saveLectureChatMessages(sessionId, updatedMessages);
  } finally {
    state.chatPendingSession = null;
    refreshChatPanels(sessionId, true);
  }
}

async function handleSubmit(event) {
  if (event.target.id === "lecture-chat-form") {
    event.preventDefault();
    const input = event.target.querySelector("#lecture-chat-question");
    const question = input?.value.trim();
    if (!question) return;
    const sessionId = event.target.dataset.sessionId;
    state.chatDrafts[sessionId] = question;
    await sendLectureQuestion(sessionId, question);
    return;
  }
  if (event.target.id !== "session-form") return;
  event.preventDefault();
  const mode = document.querySelector("#start-session")?.dataset.mode || "live";
  const title = document.querySelector("#lecture-title")?.value.trim() || "";
  const button = document.querySelector("#start-session");
  if (button) button.disabled = true;
  try {
    if (mode === "manual") {
      const payload = await api("/api/notes", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ title }),
      });
      navigate(`document/${encodeURIComponent(payload.session_id)}`);
    } else if (mode === "upload") {
      const file = document.querySelector("#audio-file")?.files?.[0];
      if (!file) throw new Error("Choose an audio file to upload.");
      const form = new FormData();
      form.append("audio", file);
      form.append("title", title);
      const payload = await api("/api/lecture/upload", { method: "POST", body: form });
      navigate(`live/${encodeURIComponent(payload.session_id)}`);
    } else {
      const payload = await api("/api/lecture/start", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ title }),
      });
      navigate(`live/${encodeURIComponent(payload.session_id)}`);
    }
  } catch (error) {
    notify(error.message, true);
    if (button) button.disabled = false;
  }
}

async function saveMarkdown() {
  if (!state.notesFile) return;
  const content = document.querySelector("#markdown-editor")?.value;
  if (typeof content !== "string") return;
  await api(`/api/lecture/notes/${encodeURIComponent(state.notesFile)}`, {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ markdown: content }),
  });
  state.notes = content;
  state.editing = false;
  await render();
  notify("Markdown notes saved.");
}

async function stopLecture() {
  const payload = await api("/api/lecture/stop", { method: "POST" });
  state.pipeline = payload;
  notify("Finishing the current audio chunk.");
}

async function togglePause() {
  await api("/api/lecture/pause", { method: "POST" });
}

function toggleStar(filename) {
  if (!filename) return;
  state.starred = state.starred.includes(filename)
    ? state.starred.filter((item) => item !== filename)
    : [...state.starred, filename];
  safeStorageSet("nolumi-starred", state.starred);
  render();
}

async function deleteLecture(sessionId, title = "this lecture") {
  if (!sessionId) return;
  if (!window.confirm(`Permanently delete "${title}" and its transcript, notes, and audio? This cannot be undone.`)) {
    return;
  }

  await api(`/api/lectures/${encodeURIComponent(sessionId)}`, {
    method: "DELETE",
  });
  const lecture = state.lectures.find((item) => item.session_id === sessionId)
    || state.lecture;
  const noteFilenames = [
    lecture?.notes_filename,
    `lecture_${sessionId}.md`,
  ];
  state.starred = state.starred.filter((filename) => !noteFilenames.includes(filename));
  safeStorageSet("nolumi-starred", state.starred);
  let chatHistoryCleanupFailed = false;
  try {
    localStorage.removeItem(`nolumi-chat-${sessionId}`);
  } catch {
    chatHistoryCleanupFailed = true;
  }
  delete state.chatDrafts[sessionId];
  delete state.chatHistoryBySession[sessionId];

  const [route, currentSessionId] = routeParts();
  if (["live", "chat", "document", "review"].includes(route) && currentSessionId === sessionId) {
    window.history.replaceState(
      null,
      "",
      `${window.location.pathname}${window.location.search}#library`,
    );
  }
  await render();
  notify(
    chatHistoryCleanupFailed
      ? "Lecture deleted, but chat history could not be cleared from this browser."
      : "Lecture and its saved files were deleted."
  );
}

function handleClick(event) {
  const modeTab = event.target.closest("[data-mode]");
  if (modeTab && modeTab.matches(".mode-tab")) {
    setupSessionMode(modeTab.dataset.mode);
    return;
  }
  const prompt = event.target.closest("[data-chat-prompt]");
  if (prompt && !state.chatPendingSession) {
    const form = prompt.closest(".lecture-chat")?.querySelector("#lecture-chat-form");
    const input = form?.querySelector("#lecture-chat-question");
    if (form && input) {
      input.value = prompt.dataset.chatPrompt;
      state.chatDrafts[form.dataset.sessionId] = input.value;
      form.requestSubmit();
    }
    return;
  }
  const tab = event.target.closest("[data-tab]");
  if (tab) {
    state.panelTab = tab.dataset.tab;
    state._focusContextTab = state.panelTab;
    render();
    return;
  }
  const mobileTab = event.target.closest("[data-mobile-tab]");
  if (mobileTab) {
    state.mobileTab = mobileTab.dataset.mobileTab;
    if (state.mobileTab === "transcript") state.panelTab = "transcript";
    if (state.mobileTab === "activity") state.panelTab = "activity";
    if (state.mobileTab === "chat") state.panelTab = "chat";
    const liveShell = document.querySelector(".workspace-shell");
    if (liveShell) liveShell.dataset.mobileView = state.mobileTab;
    const panel = document.querySelector("#lecture-context-panel");
    const sessionId = routeParts()[1] || state.pipeline?.session_id || state.lecture?.session_id;
    if (panel) {
      panel.innerHTML = contextPanelContent(state.panelTab, sessionId);
      wirePage();
      if (state.panelTab === "chat") {
        enhanceRenderedNotes().catch((error) => notify(error.message, true));
      }
    }
    document.querySelectorAll(".mobile-workspace-nav [data-mobile-tab]").forEach((item) => {
      item.classList.toggle("selected", item.dataset.mobileTab === state.mobileTab);
    });
    return;
  }
  const editorButton = event.target.closest("[data-editor-action]");
  if (editorButton) {
    runEditorCommand(state.documentEditor, editorButton.dataset.editorAction);
    updateEditorToolbarState();
    return;
  }
  const button = event.target.closest("[data-action]");
  if (!button) return;
  const action = button.dataset.action;
  const actions = {
    "route-new": () => navigate("new"),
    "route-upload": () => navigate("new?mode=upload"),
    "route-library": () => navigate("library"),
    "route-search": () => navigate("search"),
    "open-live": () => navigate(`live/${encodeURIComponent(state.pipeline?.session_id || "")}`),
    "open-live-session": () => navigate(`live/${encodeURIComponent(button.dataset.id)}`),
    "open-document": () => navigate(`document/${encodeURIComponent(button.dataset.id)}`),
    "open-chat": () => navigate(`chat/${encodeURIComponent(button.dataset.id)}`),
    "manual-note": () => navigate("new?mode=manual"),
    "view-grid": () => { state.listView = false; render(); },
    "view-list": () => { state.listView = true; render(); },
    "toggle-star": () => toggleStar(button.dataset.file),
    "delete-lecture": () => deleteLecture(button.dataset.id, button.dataset.title)
      .catch((error) => notify(error.message, true)),
    "filter-starred": () => navigate("library/starred"),
    "sort-recent": () => navigate("library/recent"),
    "toggle-search-filters": () => { const filters = document.querySelector("#search-filters"); filters.hidden = !filters.hidden; },
    "repeat-search": () => { const input = document.querySelector("#global-search-input"); input.value = button.dataset.query; runSearch(input.value); },
    "edit-markdown": () => { state.editing = true; render(); },
    "cancel-edit": () => { state.editing = false; render(); },
    "save-markdown": () => saveMarkdown().catch((error) => notify(error.message, true)),
    "save-document-now": () => saveDocumentNow().catch((error) => notify(error.message, true)),
    "save-document-version": () => createDocumentVersion().catch((error) => notify(error.message, true)),
    "document-version-history": () => showDocumentVersionHistory().catch((error) => notify(error.message, true)),
    "restore-document-version": () => restoreDocumentVersion(Number(button.dataset.version))
      .catch((error) => notify(error.message, true)),
    "rename-document": () => {
      if (!state.documentRecord) return;
      const title = window.prompt("Document title", state.documentRecord.title);
      if (title === null || !title.trim()) return;
      state.documentRecord.title = title.trim();
      state.documentDirty = true;
      updateDocumentEditorUI();
      scheduleDocumentSave();
    },
    "export-document-markdown": () => exportDocumentMarkdown(),
    "jump-document-heading": () => jumpToDocumentHeading(Number(button.dataset.index)),
    "stop-session": () => stopLecture().catch((error) => notify(error.message, true)),
    "pause-session": () => togglePause().catch((error) => notify(error.message, true)),
    "print-note": () => window.print(),
    "jump-heading": () => {
      const heading = document.querySelector(`.reader-markdown #${CSS.escape(button.dataset.heading)}`);
      heading?.scrollIntoView({ behavior: "smooth", block: "start" });
    },
    "open-transcript": () => navigate(`live/${encodeURIComponent(state.lecture?.session_id || "")}`),
    "retry": () => render(),
    "toggle-menu": () => {
      const sidebar = document.querySelector("#sidebar");
      const opening = !sidebar?.classList.contains("drawer-open");
      sidebar?.classList.toggle("drawer-open", opening);
      const backdrop = document.querySelector(".mobile-backdrop");
      if (backdrop) backdrop.hidden = !opening;
      button.setAttribute("aria-expanded", String(opening));
      if (opening) sidebar?.querySelector("a")?.focus();
    },
    "close-menu": () => {
      closeMobileMenu();
    },
  };
  if (actions[action]) actions[action]();
  if (button.closest("#sidebar") && window.matchMedia("(max-width: 680px)").matches) {
    closeMobileMenu();
  }
  if (action === "jump-transcript") {
    navigate(`live/${encodeURIComponent(state.lecture?.session_id || "")}`);
    state.panelTab = "transcript";
    state.mobileTab = "transcript";
  }
}

function handleChange(event) {
  if (event.target.dataset.editorSelect === "blockType") {
    setEditorBlockType(state.documentEditor, event.target.value);
    updateEditorToolbarState();
  }
  if (event.target.dataset.editorSelect === "fontFamily") {
    setEditorFont(state.documentEditor, "fontFamily", event.target.value);
  }
  if (event.target.dataset.editorSelect === "fontSize") {
    setEditorFont(state.documentEditor, "fontSize", event.target.value);
  }
  if (event.target.dataset.editorSelect === "codeLanguage") {
    setEditorCodeLanguage(state.documentEditor, event.target.value);
  }
  if (event.target.hasAttribute("data-editor-color")) {
    setEditorColor(state.documentEditor, event.target.value);
  }
  if (event.target.hasAttribute("data-editor-highlight")) {
    setEditorHighlight(state.documentEditor, event.target.value);
  }
  if (event.target.id === "auto-follow") {
    state.autoFollow = event.target.checked;
  }
  if (event.target.name === "theme") {
    saveSettings({ theme: event.target.value }).catch((error) => notify(error.message, true));
  }
  if (event.target.dataset.setting) {
    saveSettings({ [event.target.dataset.setting]: event.target.checked }).catch((error) => notify(error.message, true));
  }
  if (event.target.dataset.scope) {
    const input = document.querySelector("#global-search-input");
    if (input?.value) runSearch(input.value);
  }
}

function handleInput(event) {
  if (event.target.id === "lecture-chat-question") {
    const sessionId = event.target.closest("#lecture-chat-form")?.dataset.sessionId;
    if (sessionId) state.chatDrafts[sessionId] = event.target.value;
  }
  if (event.target.id === "global-search-input") {
    clearTimeout(searchTimer);
    searchTimer = setTimeout(() => runSearch(event.target.value), 220);
  }
  if (event.target.dataset.action === "header-search") {
    event.target.dataset.pendingSearch = event.target.value.trim();
  }
}

function handleKeydown(event) {
  if (
    event.target.id === "lecture-chat-question" &&
    event.key === "Enter" &&
    !event.shiftKey &&
    !event.isComposing
  ) {
    event.preventDefault();
    event.target.closest("#lecture-chat-form")?.requestSubmit();
    return;
  }
  const activeTab = event.target.closest('[role="tab"]');
  if (activeTab && ["ArrowLeft", "ArrowRight", "Home", "End"].includes(event.key)) {
    const tabs = [...activeTab.closest('[role="tablist"]').querySelectorAll('[role="tab"]')];
    const index = tabs.indexOf(activeTab);
    const nextIndex = event.key === "Home"
      ? 0
      : event.key === "End"
        ? tabs.length - 1
        : (index + (event.key === "ArrowRight" ? 1 : -1) + tabs.length) % tabs.length;
    event.preventDefault();
    tabs[nextIndex].focus();
    tabs[nextIndex].click();
    return;
  }
  if (event.key === "Escape" && document.querySelector("#sidebar.drawer-open")) {
    closeMobileMenu();
    document.querySelector(".mobile-menu")?.focus();
    return;
  }
  if (event.target.dataset.action === "header-search" && event.key === "Enter") {
    event.preventDefault();
    navigate(`search?q=${encodeURIComponent(event.target.value.trim())}`);
  }
}

function closeMobileMenu() {
  document.querySelector("#sidebar")?.classList.remove("drawer-open");
  document.querySelector(".mobile-backdrop")?.setAttribute("hidden", "");
  document.querySelector(".mobile-menu")?.setAttribute("aria-expanded", "false");
}

document.addEventListener("click", (event) => {
  const copy = event.target.closest(".copy-code");
  if (copy) {
    const code = copy.closest(".code-frame")?.querySelector("code")?.innerText || "";
    navigator.clipboard?.writeText(code).then(() => notify("Code copied.")).catch(() => notify("Could not copy code.", true));
  }
});

window.addEventListener("hashchange", () => render());
window.addEventListener("beforeunload", () => clearInterval(refreshTimer));

render().then(() => {
  clearInterval(refreshTimer);
  refreshTimer = setInterval(() => {
    const route = currentRoute();
    const chatSessionId = routeParts()[1];
    if (
      route.startsWith("live") ||
      (route.startsWith("chat") && lectureIsActive(chatSessionId)) ||
      (route.startsWith("document") && lectureIsActive(chatSessionId))
    ) refreshLive();
  }, 1800);
});
