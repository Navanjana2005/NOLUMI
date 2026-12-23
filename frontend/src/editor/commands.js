export function runEditorCommand(editor, action) {
  if (!editor) return false;
  const chain = editor.chain().focus();
  const commands = {
    bold: () => chain.toggleBold().run(),
    italic: () => chain.toggleItalic().run(),
    underline: () => chain.toggleUnderline().run(),
    strike: () => chain.toggleStrike().run(),
    bulletList: () => chain.toggleBulletList().run(),
    orderedList: () => chain.toggleOrderedList().run(),
    taskList: () => chain.toggleTaskList().run(),
    blockquote: () => chain.toggleBlockquote().run(),
    codeBlock: () => chain.toggleCodeBlock().run(),
    undo: () => chain.undo().run(),
    redo: () => chain.redo().run(),
    clearFormatting: () => chain.unsetAllMarks().clearNodes().run(),
    horizontalRule: () => chain.setHorizontalRule().run(),
    alignLeft: () => chain.setTextAlign("left").run(),
    alignCenter: () => chain.setTextAlign("center").run(),
    alignRight: () => chain.setTextAlign("right").run(),
    insertTable: () => chain.insertTable({ rows: 3, cols: 3, withHeaderRow: true }).run(),
    addRow: () => chain.addRowAfter().run(),
    addColumn: () => chain.addColumnAfter().run(),
    deleteRow: () => chain.deleteRow().run(),
    deleteColumn: () => chain.deleteColumn().run(),
    deleteTable: () => chain.deleteTable().run(),
    mergeCells: () => chain.mergeCells().run(),
    splitCell: () => chain.splitCell().run(),
    mathInline: () => insertMath(editor, "inlineMath", "x^2 + y^2 = z^2"),
    mathBlock: () => insertMath(editor, "blockMath", "\\int_0^1 x^2\\,dx = \\frac{1}{3}"),
  };
  return commands[action]?.() || false;
}

export function setEditorBlockType(editor, value) {
  if (!editor) return false;
  const chain = editor.chain().focus();
  if (value === "paragraph") return chain.setParagraph().run();
  if (value === "codeBlock") return chain.setCodeBlock().run();
  return chain.toggleHeading({ level: Number(value) }).run();
}

export function setEditorColor(editor, color) {
  if (!editor) return false;
  if (color) return editor.chain().focus().setColor(color).run();
  return editor.chain().focus().unsetColor().run();
}

export function setEditorHighlight(editor, color) {
  if (!editor) return false;
  if (color) return editor.chain().focus().toggleHighlight({ color }).run();
  return editor.chain().focus().unsetHighlight().run();
}

export function setEditorFont(editor, attribute, value) {
  if (!editor || !["fontFamily", "fontSize"].includes(attribute)) return false;
  return editor.chain().focus().setMark("textStyle", {
    [attribute]: value || null,
  }).run();
}

export function setEditorCodeLanguage(editor, language) {
  if (!editor) return false;
  const allowed = new Set([
    "python", "javascript", "html", "css", "java", "c", "cpp",
    "csharp", "sql", "bash", "json", "xml", "yaml",
  ]);
  if (language && !allowed.has(language)) return false;
  return editor.chain().focus().setCodeBlock({ language: language || null }).run();
}

function insertMath(editor, type, fallback) {
  const latex = window.prompt("Enter LaTeX", fallback);
  if (latex === null) return false;
  return editor.chain().focus().insertContent({ type, attrs: { latex } }).run();
}
