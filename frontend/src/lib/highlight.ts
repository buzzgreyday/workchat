import bash from "highlight.js/lib/languages/bash";
import css from "highlight.js/lib/languages/css";
import diff from "highlight.js/lib/languages/diff";
import dockerfile from "highlight.js/lib/languages/dockerfile";
import javascript from "highlight.js/lib/languages/javascript";
import json from "highlight.js/lib/languages/json";
import python from "highlight.js/lib/languages/python";
import sql from "highlight.js/lib/languages/sql";
import typescript from "highlight.js/lib/languages/typescript";
import xml from "highlight.js/lib/languages/xml";
import yaml from "highlight.js/lib/languages/yaml";
import { createLowlight } from "lowlight";

/**
 * Colouring code, for the languages the owner's repositories are written in.
 *
 * Named one by one: the embed is a single file, so every language here is
 * downloaded by every visitor to every page that embeds the chat. A language
 * that is not here is shown plain, which is still readable. No guessing from
 * the text either: a wrong guess colours the wrong things, and costs a parse
 * per language on every token of a reply being written.
 */
const lowlight = createLowlight({
  bash,
  css,
  diff,
  dockerfile,
  javascript,
  json,
  python,
  sql,
  typescript,
  xml,
  yaml,
});

/** Past this it is shown plain: re-parsed on every token, it would drag. */
const MAX_CHARS = 40_000;

/** What a language is called above the code, where its name is not enough. */
const NAMES: Record<string, string> = {
  bash: "Shell",
  sh: "Shell",
  shell: "Shell",
  css: "CSS",
  diff: "Diff",
  dockerfile: "Dockerfile",
  html: "HTML",
  javascript: "JavaScript",
  js: "JavaScript",
  json: "JSON",
  jsx: "JSX",
  py: "Python",
  python: "Python",
  sql: "SQL",
  toml: "TOML",
  ts: "TypeScript",
  tsx: "TSX",
  typescript: "TypeScript",
  xml: "XML",
  yaml: "YAML",
  yml: "YAML",
};

export function languageName(language: string | null): string {
  if (!language) {
    return "Code";
  }

  return NAMES[language.toLowerCase()] ?? language;
}

/**
 * The code as a tree of spans, or null to show it plain. A tree rather than a
 * string of HTML: the code is a model's, quoting somebody's repository, and
 * nothing it holds should ever be parsed as markup.
 */
export function highlight(code: string, language: string | null) {
  if (
    !language ||
    code.length > MAX_CHARS ||
    !lowlight.registered(language)
  ) {
    return null;
  }

  return lowlight.highlight(language, code);
}
