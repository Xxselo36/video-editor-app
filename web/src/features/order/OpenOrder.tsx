"use client";
/**
 * "Bestellt, noch nicht bezahlt" in the server's words (order.texts, in
 * German as the order page is): at the order page's address, and in the
 * account. Paying leads to Stripe's page of the same order; another plan is a
 * new order in its place.
 */
import Link from "next/link";
import { CalendarClock } from "lucide-react";
import { ActionButton, After, ClickFailed, Message, OTHER, Say } from "@/components/billing/Message";
import type { Order } from "@/lib/selling/types";
import { GermanOnly } from "./GermanOnly";
import { useSay } from "./messages";
import { usePay } from "./useOrder";

export function OpenOrder({
  texts,
  onOver,
}: {
  texts: NonNullable<Order["texts"]>;
  /** It has ended meanwhile: it can't be paid any more. */
  onOver: () => void;
}) {
  const { lang } = useSay();
  const { pay, busy, said } = usePay(onOver);
  return (
    <Message icon={CalendarClock} tone="warn" title={texts.title} lang="de">
      <Say>{texts.text}</Say>
      <ActionButton busy={busy} onClick={pay}>
        {texts.pay}
      </ActionButton>
      {said && <ClickFailed lang={lang}>{said}</ClickFailed>}
      <Link href="/pricing" className={OTHER}>
        {texts.other}
      </Link>
      <After>{texts.note}</After>
      <GermanOnly className="mt-2 text-center text-[13px]/[1.45] text-[var(--text-muted)]" />
    </Message>
  );
}
