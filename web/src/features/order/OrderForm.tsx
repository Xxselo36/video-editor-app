"use client";
/**
 * The order page as the server wrote it (backend/contract_texts.py), the same
 * for a new contract, a bigger and a smaller plan. Its words come as they are
 * and in this order: what the law wants said right above the button stands
 * there, and nothing between the two (§ 312j BGB). German for everybody, as
 * the contract is; only what we say ourselves (a click that didn't work) is
 * in the page's language.
 *
 * What was shown is what is ordered: the page's `version` goes back with the
 * click, and so does one token for this view of it, however often the button
 * is tapped. It is ordered with that button and with nothing else: a return
 * key in one of the boxes is no order.
 */
import { useEffect, useId, useRef, useState, type MouseEvent } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { Check, ChevronLeft, Info } from "lucide-react";
import { ClickFailed, LINK } from "@/components/billing/Message";
import { Price, Unbroken } from "@/components/billing/Unbroken";
import { CONTROL_TOUCH } from "@/components/EmptyState";
import { BusyButton } from "@/components/ui/BusyButton";
import { cx } from "@/components/ui/cx";
import { FieldError } from "@/components/ui/FieldError";
import { Icon } from "@/components/ui/Icon";
import { translate } from "@/i18n";
import { refreshMe, useBillingConfig, useMe } from "@/lib/account";
import { describeError } from "@/lib/errors";
import { ACCOUNT_PATH, PAID_HREF } from "@/lib/paths";
import { newToken } from "@/lib/selling/ask";
import { fetchDocument, hrefOf, placeOrder, saveFile } from "@/lib/selling/orders";
import type { OrderPage, TextPart, TickKey } from "@/lib/selling/types";
import { GermanOnly } from "./GermanOnly";
import { useSay } from "./messages";
import { afterClick, type Refused } from "./refusals";
import s from "./order.module.css";

/** Why this isn't the page that was there a moment ago: its words have
 *  changed, or the order that waited here has ended. */
export type Notice = "changed" | "late";

export function OrderForm({
  page,
  back,
  notice,
  onChanged,
}: {
  page: OrderPage;
  /** "Zurück": the list this plan was picked from. */
  back: string;
  notice?: Notice;
  /** It can't be ordered from this page any more: look again. The button
   *  waits meanwhile. */
  onChanged: () => void;
}) {
  const router = useRouter();
  const id = useId();
  const { say, lang } = useSay();
  const { me } = useMe();
  const testers = useBillingConfig()?.testers_only === true;
  // Never ticked beforehand, nor by the browser.
  const [ticks, setTicks] = useState<Partial<Record<TickKey, boolean>>>({});
  const [missing, setMissing] = useState<TickKey[]>([]);
  const [busy, setBusy] = useState(false);
  const [said, setSaid] = useState<string | null>(null);
  const sending = useRef(false);
  const token = useRef<string | null>(null);
  const boxes = useRef(new Map<TickKey, HTMLInputElement>());

  const inWords = (e: unknown) => describeError(e, (key, vars) => translate(lang, key, vars), { lang });

  const mark = (keys: TickKey[]) => {
    setMissing(keys);
    const first = keys[0] && boxes.current.get(keys[0]);
    if (!first) return;
    first.focus({ preventScroll: true });
    first.scrollIntoView({ block: "center" });
  };

  const refused = (what: Refused) => {
    if (what.kind === "changed") return onChanged();
    sending.current = false;
    setBusy(false);
    switch (what.kind) {
      case "tick":
        return mark([what.tick]);
      case "say":
        if (what.anew) token.current = null;
        return setSaid(say(what.key, { plan: me?.contract?.plan_name ?? "" }));
      case "error":
        return setSaid(inWords(what.error));
    }
  };

  const order = async () => {
    if (sending.current) return;
    setSaid(null);
    const open = page.ticks.map((t) => t.key).filter((key) => !ticks[key]);
    mark(open);
    if (open.length) return;
    sending.current = true;
    setBusy(true);
    token.current ??= newToken();
    try {
      const { order, url } = await placeOrder(page, ticks, token.current);
      // (A second tap on a click that failed finds it closed.)
      if (order.state === "closed") return refused({ kind: "say", key: "changeFailed", anew: true });
      // Both ways lead off this page: the button stays busy.
      if (url) return window.location.assign(url);
      await refreshMe();
      // (A smaller plan is booked: there was nothing to pay.)
      router.replace(order.state === "booked" ? ACCOUNT_PATH : PAID_HREF);
    } catch (e) {
      refused(afterClick(e));
    }
  };

  return (
    <main lang="de" className={cx("phase-fade", s.page)}>
      <Link href={back} className={cx(CONTROL_TOUCH, s.back)}>
        <Icon icon={ChevronLeft} size={18} />
        Zurück
      </Link>
      {notice && <Noticed notice={notice} />}
      <GermanOnly className={s.germanOnly} />
      <h1 className={s.title}>
        <Price>{page.title}</Price>
      </h1>
      <div className={s.cols}>
        <div>
          <p className={s.steps}>
            <b>{page.steps.lead}</b> <Unbroken>{page.steps.text}</Unbroken>
          </p>
          <section className={s.facts} aria-label="Angaben">
            <dl>
              {page.facts.map(
                ({ key, label, parts }) =>
                  label && (
                    <div key={key}>
                      <dt>{label}</dt>
                      <dd>
                        <Parts parts={parts} testers={testers} onError={(e) => setSaid(inWords(e))} />
                      </dd>
                    </div>
                  ),
              )}
            </dl>
          </section>
          {page.facts.map(
            ({ key, label, parts }) =>
              !label && (
                <p key={key} className={s.legal}>
                  <Parts parts={parts} testers={testers} onError={(e) => setSaid(inWords(e))} />
                </p>
              ),
          )}
        </div>
        <form className={s.act} onSubmit={(e) => e.preventDefault()} noValidate autoComplete="off" aria-busy={busy}>
          {page.ticks.map((tick) => {
            const wrong = missing.includes(tick.key) && !ticks[tick.key];
            const errorId = `${id}-${tick.key}`;
            return (
              <div key={tick.key}>
                <label className={s.tick} data-wrong={wrong || undefined}>
                  <input
                    ref={(el) => {
                      if (el) boxes.current.set(tick.key, el);
                    }}
                    type="checkbox"
                    name={tick.key}
                    required
                    autoComplete="off"
                    checked={ticks[tick.key] === true}
                    onChange={(e) => setTicks({ ...ticks, [tick.key]: e.target.checked })}
                    aria-invalid={wrong || undefined}
                    aria-describedby={wrong ? errorId : undefined}
                  />
                  <span className={s.box} aria-hidden="true">
                    <Check size={16} strokeWidth={3} />
                  </span>
                  <span className={s.what}>
                    <b>{tick.title}</b>{" "}
                    <span>
                      <Unbroken>{tick.text}</Unbroken>
                    </span>
                  </span>
                </label>
                {wrong && (
                  <FieldError id={errorId} className={s.wrong}>
                    {page.tick_missing}
                  </FieldError>
                )}
                {/* No part of what is agreed to: outside the label. */}
                {tick.note && (
                  <p className={s.note}>
                    <Unbroken>{tick.note}</Unbroken>
                  </p>
                )}
              </div>
            );
          })}
          <div className={s.final}>
            <section className={s.buy} aria-labelledby={`${id}-box`}>
              <h2 id={`${id}-box`}>{page.box.title}</h2>
              {page.box.lines.map((line) => (
                <p key={line}>
                  <Unbroken>{line}</Unbroken>
                </p>
              ))}
              <div className={s.prices}>
                {page.box.prices.map((line) => (
                  <PriceLine key={line}>{line}</PriceLine>
                ))}
              </div>
            </section>
            {/* Only the law's words on it; busy, it keeps them. */}
            <BusyButton type="button" size="lg" busy={busy} className={s.go} onClick={() => void order()}>
              {page.button}
            </BusyButton>
            <span role="status" className="sr-only" lang={lang}>
              {busy && say("busy")}
            </span>
            {said && <ClickFailed lang={lang}>{said}</ClickFailed>}
            <p className={s.under}>{page.under}</p>
          </div>
        </form>
      </div>
    </main>
  );
}

/** The page was loaded anew under somebody's eyes: said at its very top, where
 *  reading begins again. */
function Noticed({ notice }: { notice: Notice }) {
  const { say, lang } = useSay();
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => {
    ref.current?.focus({ preventScroll: true });
    window.scrollTo({ top: 0, behavior: "instant" });
  }, []);
  return (
    <div ref={ref} role="alert" tabIndex={-1} lang={lang} className={s.notice}>
      <Icon icon={Info} size={20} />
      <div>
        <b>{say(`${notice}.title`)}</b>
        <p>{say(`${notice}.text`)}</p>
      </div>
    </div>
  );
}

/** "Heute 46,77 € (69,99 € minus …)": what is paid stands out, how it comes
 *  about stands below it. */
function PriceLine({ children }: { children: string }) {
  const at = children.indexOf(" (");
  const [paid, why] = at < 0 ? [children, ""] : [children.slice(0, at), children.slice(at + 1)];
  return (
    <p>
      <b>
        <Price>{paid}</Price>
      </b>{" "}
      {why && (
        <span>
          <Unbroken>{why}</Unbroken>
        </span>
      )}
    </p>
  );
}

/** Words with links in them. They open beside the page: leaving it would lose
 *  the ticks. */
function Parts({
  parts,
  testers,
  onError,
}: {
  parts: TextPart[];
  testers: boolean;
  onError: (e: unknown) => void;
}) {
  // While only testers can buy the plain link answers nobody: they get the
  // file with the sign-in.
  const withSignIn = async (e: MouseEvent, href: string) => {
    e.preventDefault();
    try {
      saveFile((await fetchDocument(href)).blob, href.split("/").at(-1)!);
    } catch (e) {
      onError(e);
    }
  };
  return parts.map((part, i) =>
    typeof part === "string" ? (
      <Unbroken key={i}>{part}</Unbroken>
    ) : (
      <a
        key={i}
        href={hrefOf(part.href)}
        target="_blank"
        rel="noopener"
        className={LINK}
        onClick={testers && part.href.startsWith("/billing/") ? (e) => void withSignIn(e, part.href) : undefined}
      >
        {part.text}
      </a>
    ),
  );
}
