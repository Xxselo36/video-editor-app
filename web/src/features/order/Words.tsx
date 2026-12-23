/**
 * The server's German words for the screen: an amount, a date and a word with
 * a hyphen stay in one line. For the eye alone: nothing of it is sent back or
 * compared (the page's `version` is).
 */
import { Fragment } from "react";
import { unbroken } from "@/lib/selling/format";

const HYPHENED = /(E-Mail[\p{L}-]*|EU-\p{L}+|\d+-\p{L}+)/u;

export function Words({ children }: { children: string }) {
  const parts = unbroken(children).split(HYPHENED);
  return (
    <>
      {parts.map((part, i) =>
        i % 2 ? (
          <span key={i} className="whitespace-nowrap">
            {part}
          </span>
        ) : (
          <Fragment key={i}>{part}</Fragment>
        ),
      )}
    </>
  );
}

/** The same for a price: "29,99 € im Monat" is one piece. */
export function Price({ children }: { children: string }) {
  return <Words>{children.replaceAll("€ im Monat", "€\u00a0im\u00a0Monat")}</Words>;
}
