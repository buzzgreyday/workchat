import { Check, Copy, type LucideIcon, X } from "lucide-react";
import { type Dispatch, type SetStateAction, useEffect, useState } from "react";

import { CODE_COPIED, CODE_COPY, CODE_COPY_FAILED } from "@/lib/copy";

/** How long the button says how it went, before it is a copy button again. */
const NOTICE_MS = 2000;

type Outcome = "idle" | "copied" | "failed";

type Report = Dispatch<SetStateAction<Outcome>>;

/** What the button shows, and says to a screen reader, after each outcome. */
const SHOWN: Record<Outcome, { Icon: LucideIcon; said: string }> = {
  idle: { Icon: Copy, said: "" },
  copied: { Icon: Check, said: CODE_COPIED },
  failed: { Icon: X, said: CODE_COPY_FAILED },
};

/**
 * A button that copies some text, and says whether it could.
 *
 * Knows nothing of code: any view with text worth taking can use it.
 */
export default function CopyButton({ text }: { text: string }) {
  const [outcome, setOutcome] = useState<Outcome>("idle");

  useEffect(() => resetLater(outcome, setOutcome), [outcome]);

  const { Icon, said } = SHOWN[outcome];

  return (
    <>
      <button
        type="button"
        className="view-action"
        aria-label={CODE_COPY}
        title={said || CODE_COPY}
        onClick={copy.bind(null, text, setOutcome)}
      >
        <Icon size={16} aria-hidden="true" />
      </button>
      <span role="status" className="visually-hidden">
        {said}
      </span>
    </>
  );
}

/**
 * Copies the text, then reports how it went.
 *
 * The clipboard is absent on plain http, and refused where a host page's
 * permissions policy says so. Either way the button says it did not work.
 */
async function copy(text: string, report: Report): Promise<void> {
  try {
    await navigator.clipboard.writeText(text);
    report("copied");
  } catch {
    report("failed");
  }
}

/** Puts the button back after a moment; returns the effect's cleanup. */
function resetLater(outcome: Outcome, report: Report): (() => void) | undefined {
  if (outcome === "idle") {
    return undefined;
  }

  const timer = window.setTimeout(report, NOTICE_MS, "idle");

  return window.clearTimeout.bind(window, timer);
}
