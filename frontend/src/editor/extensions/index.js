import { Extension } from "@tiptap/core";
import StarterKit from "@tiptap/starter-kit";
import { Markdown } from "@tiptap/markdown";
import { Table, TableCell, TableHeader, TableRow } from "@tiptap/extension-table";
import Highlight from "@tiptap/extension-highlight";
import Underline from "@tiptap/extension-underline";
import { TextStyle } from "@tiptap/extension-text-style";
import Color from "@tiptap/extension-color";
import TextAlign from "@tiptap/extension-text-align";
import Image from "@tiptap/extension-image";
import TaskList from "@tiptap/extension-task-list";
import TaskItem from "@tiptap/extension-task-item";
import Placeholder from "@tiptap/extension-placeholder";
import { CodeBlockLowlight } from "@tiptap/extension-code-block-lowlight";
import Link from "@tiptap/extension-link";
import { common, createLowlight } from "lowlight";
import { BlockMath, InlineMath } from "./math.js";

const lowlight = createLowlight(common);
const DOCUMENT_FONTS = new Set([
  "Arial",
  "Georgia",
  "Times New Roman",
  "Verdana",
  "Consolas",
]);
const DOCUMENT_FONT_SIZES = new Set([
  "12px",
  "14px",
  "16px",
  "18px",
  "24px",
  "32px",
]);

const TextStyleAttributes = Extension.create({
  name: "textStyleAttributes",
  addGlobalAttributes() {
    return [{
      types: ["textStyle"],
      attributes: {
        fontFamily: {
          default: null,
          parseHTML: (element) => {
            const family = element.style.fontFamily.replace(/["']/g, "").split(",")[0].trim();
            return DOCUMENT_FONTS.has(family) ? family : null;
          },
          renderHTML: (attributes) => DOCUMENT_FONTS.has(attributes.fontFamily)
            ? { style: `font-family: "${attributes.fontFamily}"` }
            : {},
        },
        fontSize: {
          default: null,
          parseHTML: (element) => DOCUMENT_FONT_SIZES.has(element.style.fontSize)
            ? element.style.fontSize
            : null,
          renderHTML: (attributes) => DOCUMENT_FONT_SIZES.has(attributes.fontSize)
            ? { style: `font-size: ${attributes.fontSize}` }
            : {},
        },
      },
    }];
  },
});

export function createEditorExtensions() {
  return [
    StarterKit.configure({
      heading: { levels: [1, 2, 3, 4] },
      codeBlock: false,
      link: false,
      underline: false,
    }),
    CodeBlockLowlight.configure({ lowlight }),
    Link.configure({
      openOnClick: false,
      HTMLAttributes: { rel: "noopener noreferrer nofollow" },
    }),
    Underline,
    TextStyle,
    TextStyleAttributes,
    Color,
    Highlight.configure({ multicolor: true }),
    TextAlign.configure({ types: ["heading", "paragraph"] }),
    Table.configure({ resizable: true }),
    TableRow,
    TableHeader,
    TableCell,
    TaskList,
    TaskItem.configure({ nested: true }),
    Image.configure({ allowBase64: false, inline: false }),
    InlineMath,
    BlockMath,
    Placeholder.configure({ placeholder: "Start writing your document…" }),
    Markdown.configure({ markedOptions: { gfm: true, breaks: false } }),
  ];
}
