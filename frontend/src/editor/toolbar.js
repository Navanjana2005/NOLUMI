const button = (action, label, title, iconText) =>
  `<button type="button" class="editor-tool" data-editor-action="${action}" aria-label="${label}" title="${title}">${iconText}</button>`;

export function editorToolbar() {
  return `<div class="editor-toolbar" role="toolbar" aria-label="Document formatting">
    <div class="editor-tool-group">
      <label class="sr-only" for="editor-block-type">Text style</label>
      <select id="editor-block-type" data-editor-select="blockType" aria-label="Text style">
        <option value="paragraph">Normal text</option><option value="1">Heading 1</option>
        <option value="2">Heading 2</option><option value="3">Heading 3</option>
        <option value="4">Heading 4</option><option value="codeBlock">Code</option>
      </select>
      <label class="sr-only" for="editor-font-family">Font family</label>
      <select id="editor-font-family" data-editor-select="fontFamily" aria-label="Font family">
        <option value="">Font</option><option>Arial</option><option>Georgia</option>
        <option>Times New Roman</option><option>Verdana</option><option>Consolas</option>
      </select>
      <label class="sr-only" for="editor-font-size">Font size</label>
      <select id="editor-font-size" data-editor-select="fontSize" aria-label="Font size">
        <option value="">Size</option><option value="12px">12</option><option value="14px">14</option>
        <option value="16px">16</option><option value="18px">18</option><option value="24px">24</option>
        <option value="32px">32</option>
      </select>
    </div>
    <div class="editor-tool-group" aria-label="Text formatting">
      ${button("bold", "Bold", "Bold (Ctrl+B)", "B")}
      ${button("italic", "Italic", "Italic (Ctrl+I)", "<i>I</i>")}
      ${button("underline", "Underline", "Underline (Ctrl+U)", "<u>U</u>")}
      ${button("strike", "Strikethrough", "Strikethrough", "<s>S</s>")}
      <label class="editor-color-label" title="Text color">A<input type="color" data-editor-color aria-label="Text color"></label>
      <label class="editor-color-label editor-highlight-label" title="Highlight color">▰<input type="color" data-editor-highlight aria-label="Highlight color"></label>
    </div>
    <div class="editor-tool-group" aria-label="Paragraph formatting">
      ${button("bulletList", "Bulleted list", "Bulleted list", "•")}
      ${button("orderedList", "Numbered list", "Numbered list", "1.")}
      ${button("taskList", "Checklist", "Checklist", "☑")}
      ${button("blockquote", "Block quote", "Block quote", "❝")}
      ${button("alignLeft", "Align left", "Align left", "⇤")}
      ${button("alignCenter", "Align center", "Align center", "↔")}
      ${button("alignRight", "Align right", "Align right", "⇥")}
      ${button("clearFormatting", "Clear formatting", "Clear formatting", "Tx")}
    </div>
    <div class="editor-tool-group" aria-label="Insert content">
      ${button("insertTable", "Insert table", "Insert a 3 by 3 table", "▦")}
      ${button("mathInline", "Insert inline equation", "Insert inline LaTeX", "x²")}
      ${button("mathBlock", "Insert display equation", "Insert display LaTeX", "∑")}
      ${button("codeBlock", "Code block", "Code block", "&lt;/&gt;")}
      <label class="sr-only" for="editor-code-language">Code language</label>
      <select id="editor-code-language" data-editor-select="codeLanguage" aria-label="Code language">
        <option value="">Language</option><option value="python">Python</option>
        <option value="javascript">JavaScript</option><option value="html">HTML</option>
        <option value="css">CSS</option><option value="java">Java</option><option value="c">C</option>
        <option value="cpp">C++</option><option value="csharp">C#</option><option value="sql">SQL</option>
        <option value="bash">Bash</option><option value="json">JSON</option><option value="xml">XML</option>
        <option value="yaml">YAML</option>
      </select>
      ${button("horizontalRule", "Horizontal divider", "Horizontal divider", "―")}
    </div>
    <div class="editor-tool-group editor-table-tools" aria-label="Table editing">
      ${button("addRow", "Add table row", "Add row after", "+↕")}
      ${button("addColumn", "Add table column", "Add column after", "+↔")}
      ${button("deleteRow", "Delete table row", "Delete row", "−↕")}
      ${button("deleteColumn", "Delete table column", "Delete column", "−↔")}
      ${button("mergeCells", "Merge table cells", "Merge selected cells", "⇲")}
      ${button("splitCell", "Split table cell", "Split cell", "⇱")}
      ${button("deleteTable", "Delete table", "Delete table", "⌫")}
    </div>
    <div class="editor-tool-group editor-history-tools" aria-label="Edit history">
      ${button("undo", "Undo", "Undo (Ctrl+Z)", "↶")}
      ${button("redo", "Redo", "Redo (Ctrl+Shift+Z)", "↷")}
    </div>
  </div>`;
}
