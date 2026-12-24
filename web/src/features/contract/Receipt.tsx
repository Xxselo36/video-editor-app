"use client";
/**
 * A declaration has arrived: said at once, with what was declared, when, and
 * what follows (./receiptText), and to be kept as a PDF (§ 312k Abs. 4, § 356a
 * Abs. 4 BGB; the e-mail says the same). It takes the form's place: the page
 * starts at its top again, and the focus on its title.
 */
import { useEffect, useRef } from "react";
import { CircleCheck, FileDown } from "lucide-react";
import { Tile } from "@/components/billing/Message";
import { Unbroken } from "@/components/billing/Unbroken";
import { WriteTo } from "@/components/billing/WriteTo";
import { useDocumentTitle } from "@/components/DocumentTitle";
import { buttonClass } from "@/components/ui/Button";
import { Icon } from "@/components/ui/Icon";
import { cx } from "@/components/ui/cx";
import { receiptUrl } from "@/lib/selling/forms";
import type { Declared } from "@/lib/selling/types";
import { screenTitle } from "@/lib/title";
import { SitePage } from "./frame";
import { useSay } from "./messages";
import { receiptRows, whatNext, type Known } from "./receiptText";
import s from "./contract.module.css";

const WORDS = {
  cancel: { done: "cancel.done", sent: "cancel.sent", save: "cancel.save" },
  withdraw: { done: "withdraw.done", sent: "withdraw.sent", save: "withdraw.save" },
} as const;

export function Receipt({ declared, known }: { declared: Declared; known: Known }) {
  const { say, lang } = useSay();
  const words = WORDS[declared.kind];
  const title = say(words.done);
  const top = useRef<HTMLHeadingElement>(null);
  useDocumentTitle(screenTitle(title));
  useEffect(() => {
    window.scrollTo(0, 0);
    top.current?.focus({ preventScroll: true });
  }, []);
  return (
    <SitePage>
      <main className={cx("phase-fade", s.main)} data-testid="receipt" data-effect={declared.effect.code}>
        <Tile tone="good" icon={CircleCheck} />
        <h1 ref={top} tabIndex={-1} className={cx(s.title, s.received)}>
          {title}
        </h1>
        <p className={s.say}>{say(words.sent, { email: declared.declared.email })}</p>
        <dl className={s.record}>
          {receiptRows(declared, lang).map((row) => (
            <div key={row.id} data-testid={`receipt-${row.id}`}>
              <dt>{row.term}</dt>
              <dd data-strong={row.strong ? "" : undefined}>{row.text}</dd>
            </div>
          ))}
        </dl>
        <a href={receiptUrl(declared)} className={cx(buttonClass("tint", "md"), s.save)} data-testid="receipt-save">
          <Icon icon={FileDown} size={17} />
          {say(words.save)}
        </a>
        <section className={s.next} data-testid="receipt-next">
          <h2>{say("next.title")}</h2>
          {whatNext(declared, known, lang).map((text) => (
            <p key={text}>
              <Unbroken>{text}</Unbroken>
            </p>
          ))}
          <p>
            <WriteTo>{say("next.noMail")}</WriteTo>
          </p>
        </section>
      </main>
    </SitePage>
  );
}
