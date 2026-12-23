/**
 * German sentences for the screen, the server's and those around a contract:
 * an amount, a date, a word with a hyphen ("E-Mail"), a phone number and a
 * postcode with its town stay in one line. For the eye alone: nothing of it is
 * sent back or compared (an order page's `version` is).
 */
import { Fragment } from "react";
import { unbroken } from "@/lib/selling/format";

const WHOLE = /(E-Mail[\p{L}-]*|EU-\p{L}+|\d+-\p{L}+|[+0]\d+(?: \d+)+|\d{5} \p{L}+)/u;

export function Unbroken({ children }: { children: string }) {
  const parts = unbroken(children).split(WHOLE);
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
  return <Unbroken>{children.replaceAll("€ im Monat", "€\u00a0im\u00a0Monat")}</Unbroken>;
}
