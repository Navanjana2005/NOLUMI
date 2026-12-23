import { Node } from "@tiptap/core";
import katex from "katex";

function renderMath(element, latex, displayMode) {
  try {
    katex.render(latex || "", element, {
      displayMode,
      throwOnError: false,
      trust: false,
    });
  } catch {
    element.textContent = latex || "";
  }
}

function mathNode({ name, inline, displayMode, markdownTokenName, markdownTokenizer }) {
  return Node.create({
    name,
    group: inline ? "inline" : "block",
    inline,
    atom: true,
    selectable: true,
    isolating: !inline,
    addAttributes() {
      return { latex: { default: "" } };
    },
    parseHTML() {
      return [{
        tag: `[data-type="${name}"]`,
        getAttrs: (element) => ({ latex: element.getAttribute("data-latex") || "" }),
      }];
    },
    renderHTML({ node }) {
      return [
        inline ? "span" : "div",
        { "data-type": name, "data-latex": node.attrs.latex },
        node.attrs.latex,
      ];
    },
    addNodeView() {
      return ({ node, getPos, editor }) => {
        const element = document.createElement(inline ? "span" : "div");
        element.className = `document-math ${inline ? "document-math-inline" : "document-math-block"}`;
        element.contentEditable = "false";
        element.dataset.type = name;

        let currentNode = node;
        const updateRender = () => {
          element.dataset.latex = currentNode.attrs.latex || "";
          renderMath(element, currentNode.attrs.latex, displayMode);
        };
        const edit = () => {
          if (!editor.isEditable) return;
          const next = window.prompt("Edit LaTeX", currentNode.attrs.latex || "");
          const position = getPos();
          if (next !== null && typeof position === "number") {
            editor.chain().focus().setNodeSelection(position)
              .updateAttributes(name, { latex: next }).run();
          }
        };
        element.addEventListener("dblclick", edit);
        element.title = "Double-click to edit LaTeX";
        updateRender();

        return {
          dom: element,
          update(updatedNode) {
            if (updatedNode.type.name !== name) return false;
            currentNode = updatedNode;
            updateRender();
            return true;
          },
          destroy() {
            element.removeEventListener("dblclick", edit);
          },
        };
      };
    },
    markdownTokenName,
    markdownTokenizer,
    parseMarkdown(token, helpers) {
      return helpers.createNode(name, { latex: token.latex || "" });
    },
    renderMarkdown(node) {
      const latex = node.attrs?.latex || "";
      return inline ? `$${latex}$` : `$$\n${latex}\n$$`;
    },
  });
}

const InlineMath = mathNode({
  name: "inlineMath",
  inline: true,
  displayMode: false,
  markdownTokenName: "inlineMath",
  markdownTokenizer: {
    name: "inlineMath",
    level: "inline",
    start: "$",
    tokenize(source) {
      const match = source.match(/^\$(?!\$)([^\n$]+?)\$/);
      return match
        ? { type: "inlineMath", raw: match[0], latex: match[1] }
        : undefined;
    },
  },
});

const BlockMath = mathNode({
  name: "blockMath",
  inline: false,
  displayMode: true,
  markdownTokenName: "blockMath",
  markdownTokenizer: {
    name: "blockMath",
    level: "block",
    start: "$$",
    tokenize(source) {
      const match = source.match(/^\$\$[ \t]*\r?\n?([\s\S]+?)\r?\n?\$\$[ \t]*(?:\r?\n|$)/);
      return match
        ? { type: "blockMath", raw: match[0], latex: match[1].trim() }
        : undefined;
    },
  },
});

export { BlockMath, InlineMath };
