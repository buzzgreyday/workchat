/**
 * The title, with its two halves trading places now and then.
 *
 * "Workchat" and "chatWork" — WORKCHAT and CHATWORK, in Bebas — are stacked
 * in the same place, and one cross-fades into the other. The title never
 * goes dark, so nothing blinks: for a moment the letters blend, then it
 * settles on the other word. Nothing moves.
 *
 * This only writes the two words. When they fade, and that they hold still for
 * anyone who asks for less motion, is `.rolling-title` in styles/page.css.
 *
 * Decoupled from everything else: it only needs the text, and splits it in
 * the middle. Screen readers get the text as written, once, and never the
 * swapped version.
 */
export default function RollingTitle({ text }: { text: string }) {
  const half = Math.floor(text.length / 2);
  const swapped = text.slice(half) + text.slice(0, half);

  return (
    <>
      <span className="visually-hidden">{text}</span>
      <span aria-hidden="true" className="rolling-title">
        <span className="rolling-title-layer">{text}</span>
        <span className="rolling-title-layer">{swapped}</span>
      </span>
    </>
  );
}
