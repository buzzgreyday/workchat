import { toJsxRuntime } from "hast-util-to-jsx-runtime";
import { WrapText } from "lucide-react";
import { type ReactNode, useMemo, useReducer } from "react";
import { Fragment, jsx, jsxs } from "react/jsx-runtime";

import { CODE_WRAP, showAllLines, SHOW_FEWER_LINES } from "@/lib/copy";
import { highlight, languageName } from "@/lib/highlight";

import CopyButton from "./CopyButton";
import ViewFrame from "./ViewFrame";

/**
 * More lines than this and the rest wait behind a button. Above the 10 to 25
 * the chat is asked to quote (backend/tool-servers.json), so an ordinary
 * answer is never cut; `--view-lines` in styles/view.css is how many show.
 */
const FOLD_ABOVE = 28;

interface CodeViewProps {
  code: string;
  language: string | null;
  /** The file it is from, when the fence names one: ```python app/main.py */
  file?: string | null;
}

/** Code, with its language coloured, to copy, wrap or unfold. */
export default function CodeView({ code, language, file }: CodeViewProps) {
  const [wrapped, toggleWrapped] = useReducer(flip, false);
  const [unfolded, toggleUnfolded] = useReducer(flip, false);

  // Only what this block says is parsed again as a reply arrives, not every
  // block before it.
  const content = useMemo(() => colour(code, language), [code, language]);

  const lines = code.split("\n").length;
  const folds = lines > FOLD_ABOVE;
  const name = languageName(language);

  return (
    <ViewFrame
      name={file ? `${file}, ${name}` : `${name} example`}
      title={file ? <FilePath path={file} /> : name}
      actions={
        <>
          <button
            type="button"
            className="view-action"
            aria-label={CODE_WRAP}
            title={CODE_WRAP}
            aria-pressed={wrapped}
            onClick={toggleWrapped}
          >
            <WrapText size={16} aria-hidden="true" />
          </button>
          <CopyButton text={code} />
        </>
      }
      footer={
        folds && (
          <FoldButton lines={lines} unfolded={unfolded} onToggle={toggleUnfolded} />
        )
      }
    >
      <pre
        className="view-code"
        data-wrapped={wrapped || undefined}
        data-folded={(folds && !unfolded) || undefined}
      >
        <code>{content}</code>
      </pre>
    </ViewFrame>
  );
}

interface FoldButtonProps {
  lines: number;
  unfolded: boolean;
  onToggle: () => void;
}

/** Under code that is folded: the rest of it, or back to less. */
function FoldButton({ lines, unfolded, onToggle }: FoldButtonProps) {
  return (
    <button
      type="button"
      className="view-more chat-ui"
      aria-expanded={unfolded}
      onClick={onToggle}
    >
      {unfolded ? SHOW_FEWER_LINES : showAllLines(lines)}
    </button>
  );
}

/**
 * The folders give way before the file does: on a phone the end of a path is
 * the part that says which file it is.
 */
function FilePath({ path }: { path: string }) {
  const cut = path.lastIndexOf("/") + 1;

  return (
    <span className="view-path" title={path}>
      {cut > 0 && <span className="view-folders">{path.slice(0, cut)}</span>}
      <span className="view-file">{path.slice(cut)}</span>
    </span>
  );
}

/** The code as React elements: coloured where its language is known, plain text where not. */
function colour(code: string, language: string | null): ReactNode {
  const tree = highlight(code, language);

  return tree ? toJsxRuntime(tree, { Fragment, jsx, jsxs }) : code;
}

/** A toggle's reducer: each dispatch turns it over. */
function flip(on: boolean): boolean {
  return !on;
}
