/**
 * Sentences after each other, each in a box of its own: a line with no room
 * for all of them breaks between two, not inside one (unless one alone is
 * too long for it). One that doesn't hold (null) is left out.
 */
import { Fragment, type ReactNode } from "react";
import { useLang } from "@/i18n";
import { sentenceGap } from "@/lib/i18n/sentences";

export function Sentences({ parts }: { parts: ReactNode[] }) {
  const lang = useLang();
  return parts.filter(Boolean).map((part, i) => (
    <Fragment key={i}>
      {i > 0 && sentenceGap(lang)}
      <span className="inline-block text-balance">{part}</span>
    </Fragment>
  ));
}
