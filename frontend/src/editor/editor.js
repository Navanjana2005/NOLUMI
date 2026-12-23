import { Editor } from "@tiptap/core";
import { createEditorExtensions } from "./extensions/index.js";
import "./editor.css";

export function createDocumentEditor({
  element,
  content,
  contentType = "json",
  onUpdate,
  onSelectionUpdate,
}) {
  return new Editor({
    element,
    extensions: createEditorExtensions(),
    content,
    contentType,
    editorProps: {
      attributes: {
        class: "tiptap-document",
        role: "textbox",
        "aria-label": "Document editor",
        "aria-multiline": "true",
        spellcheck: "true",
      },
    },
    onUpdate,
    onSelectionUpdate,
  });
}

export function parseMarkdownDocument(markdown) {
  const element = document.createElement("div");
  const editor = createDocumentEditor({
    element,
    content: markdown,
    contentType: "markdown",
  });
  const documentJson = editor.getJSON();
  editor.destroy();
  return documentJson;
}

export function serializeDocumentMarkdown(editor) {
  return editor.getMarkdown();
}

export function collectDocumentOutline(documentJson) {
  const outline = [];
  let position = 0;
  const visit = (node) => {
    if (!node || typeof node !== "object") return;
    if (node.type === "heading") {
      const text = (node.content || [])
        .map((child) => child.text || child.attrs?.latex || "")
        .join("")
        .trim();
      outline.push({
        text,
        level: Number(node.attrs?.level) || 1,
        position,
      });
    }
    position += 1;
    for (const child of node.content || []) visit(child);
  };
  visit(documentJson);
  return outline.filter((item) => item.text);
}

export function countDocumentWords(documentJson) {
  let text = "";
  const visit = (node) => {
    if (!node || typeof node !== "object") return;
    if (typeof node.text === "string") text += `${node.text} `;
    if (typeof node.attrs?.latex === "string") text += `${node.attrs.latex} `;
    for (const child of node.content || []) visit(child);
  };
  visit(documentJson);
  const words = text.trim().match(/\S+/gu) || [];
  return { words: words.length, characters: text.trim().length };
}
