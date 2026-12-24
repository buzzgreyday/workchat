import type { ComponentProps } from "react";
import ReactMarkdown, { type Components, type ExtraProps } from "react-markdown";
import remarkGfm from "remark-gfm";

import CodeView from "@/components/view/CodeView";
import TableView from "@/components/view/TableView";
import { MEDIA_LANGUAGE } from "@/lib/media";

import MediaBlock from "./MediaBlock";

/** The tree node react-markdown hands a component, and what can sit inside one. */
type HastElement = NonNullable<ExtraProps["node"]>;
type HastChild = HastElement["children"][number];

/** How a fence's language reaches the tree: ```python becomes class="language-python". */
const LANGUAGE_PREFIX = "language-";

/**
 * A word that looks like a file: a name with an extension, maybe in folders.
 * A model may write anything after a fence's language, so nothing else counts.
 */
const FILE_NAME = /^[\w@./()[\]-]*\.\w+$/;

/**
 * How each kind of markdown is drawn. This module maps markdown onto views;
 * what a view looks like is components/view's business.
 *
 * Named components at module level, so each is the same type on every render.
 * Made inside a render, each entry is a new component type on every token, and
 * React throws the old one away with its state: a block unfolded or wrapped
 * while the reply is still arriving would snap back.
 */
const COMPONENTS: Components = {
  a: ExternalLink,
  img: ImageLink,
  pre: CodeBlock,
  table: TableView,
};

const PLUGINS: ComponentProps<typeof ReactMarkdown>["remarkPlugins"] = [remarkGfm];

/** A message's text, drawn. */
export default function Markdown({ children }: { children: string }) {
  return (
    <ReactMarkdown remarkPlugins={PLUGINS} components={COMPONENTS}>
      {children}
    </ReactMarkdown>
  );
}

/**
 * An answer citing a repository or a profile should open beside the chat, not
 * replace it. Navigating away drops the access token, which is held in memory
 * on purpose.
 */
function ExternalLink({ href, title, children }: ComponentProps<"a">) {
  return (
    <a href={href} title={title} target="_blank" rel="noopener noreferrer">
      {children}
    </a>
  );
}

/**
 * An image from an address in the reply, as a link to it.
 *
 * Never loaded: the address is the model's, perhaps copied from something it
 * read, and fetching it would tell that site about the visitor. The CV's own
 * pictures come by id instead (`MediaBlock`).
 */
function ImageLink({ src, alt }: ComponentProps<"img">) {
  return typeof src === "string" ? (
    <ExternalLink href={src}>{alt || src}</ExternalLink>
  ) : null;
}

/** A fence becomes media or code; any other `<pre>` stays as it was written. */
function CodeBlock({ node, children }: ComponentProps<"pre"> & ExtraProps) {
  const fence = readFence(node);

  if (!fence) {
    return <pre>{children}</pre>;
  }

  return fence.language === MEDIA_LANGUAGE ? (
    <MediaBlock text={fence.code} />
  ) : (
    <CodeView {...fence} />
  );
}

/**
 * What a fence holds: its text, its language, and the file it names.
 *
 * Read from the tree rather than from the rendered children, which would mean
 * taking React elements apart to find the text again.
 */
function readFence(node: HastElement | undefined) {
  const code = node?.children[0];

  if (code?.type !== "element" || code.tagName !== "code") {
    return null;
  }

  return {
    code: fenceText(code),
    language: fenceLanguage(code),
    file: fenceFile(code),
  };
}

/** The code, without the newline before the closing fence, which is the fence's. */
function fenceText(code: HastElement): string {
  return code.children.map(textOf).join("").replace(/\n$/, "");
}

function textOf(child: HastChild): string {
  return child.type === "text" ? child.value : "";
}

function fenceLanguage(code: HastElement): string | null {
  const classes = code.properties.className;
  const found = Array.isArray(classes)
    ? classes.map(String).find(isLanguageClass)
    : undefined;

  return found ? found.slice(LANGUAGE_PREFIX.length) : null;
}

function isLanguageClass(name: string): boolean {
  return name.startsWith(LANGUAGE_PREFIX);
}

/** The rest of the fence's first line, ```python app/main.py, if it names a file. */
function fenceFile(code: HastElement): string | null {
  const meta = (code.data as { meta?: string | null } | undefined)?.meta;

  return meta?.split(/\s+/).find(looksLikeFile) ?? null;
}

function looksLikeFile(word: string): boolean {
  return FILE_NAME.test(word);
}
