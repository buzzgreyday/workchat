import type { ReactNode } from "react";

interface ViewFrameProps {
  /** What is in it, for a screen reader: "Python code", "Table". */
  name: string;
  /** The bar's left side: a file, a language. No bar without it. */
  title?: ReactNode;
  /** The bar's right side: `.view-action` buttons. */
  actions?: ReactNode;
  /** Under the content, across the whole width. */
  footer?: ReactNode;
  /** False for content that always fits the width, and so needs no scroller. */
  scrolls?: boolean;
  children: ReactNode;
}

/**
 * The box around anything in a reply that is shown rather than said.
 *
 * Code, tables and media today, and whatever a tool server's data needs
 * tomorrow: a new kind of view is a component that renders one of these with
 * its content inside, and gets the bar, the corners and the behaviour on a
 * phone with it.
 * The frame knows nothing about what it holds.
 */
export default function ViewFrame({
  name,
  title,
  actions,
  footer,
  scrolls = true,
  children,
}: ViewFrameProps) {
  return (
    <figure className="view" aria-label={name}>
      {title && (
        <figcaption className="view-bar chat-ui">
          <span className="view-title">{title}</span>
          {actions}
        </figcaption>
      )}
      {scrolls ? <Scroller name={name}>{children}</Scroller> : children}
      {footer}
    </figure>
  );
}

/**
 * Content that scrolls sideways inside the frame, so a long line never widens
 * the chat. Focusable, because a keyboard can only scroll what it can reach,
 * and Safari does not make a scroller a stop by itself.
 */
function Scroller({ name, children }: { name: string; children: ReactNode }) {
  return (
    <div className="view-body" role="region" aria-label={name} tabIndex={0}>
      {children}
    </div>
  );
}
