import type { ReactNode } from "react";

import ViewFrame from "./ViewFrame";

/** What a screen reader calls it. */
const NAME = "Table";

/**
 * A table, framed so a wide one scrolls inside the reply rather than widening
 * it. Takes the rows as they are; the markdown decides what goes in them.
 */
export default function TableView({ children }: { children?: ReactNode }) {
  return (
    <ViewFrame name={NAME}>
      <table className="view-table">{children}</table>
    </ViewFrame>
  );
}
