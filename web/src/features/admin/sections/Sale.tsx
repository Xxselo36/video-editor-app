"use client";
/**
 * Can plans be ordered? What is still to be done before, the button that
 * starts the sale for everybody, and the one that pauses it (../sale). There
 * once the server has a key of Stripe's; it comes first, because until the
 * start it is the next step, and later one line.
 */
import { useEffect, useId, useRef, useState, type KeyboardEvent } from "react";
import { Icon } from "@/components/ui/Icon";
import r from "@/features/settings/settings.module.css";
import { BILLING_COPY, reloadBillingConfig } from "@/lib/account";
import { refusedWith } from "@/lib/selling/ask";
import s from "../admin.module.css";
import f from "../contracts.module.css";
import { setSale } from "../contracts";
import { Answer, Failed, PLAIN_BUTTON } from "../forms";
import { focusSection, Load, Section, TINT_BUTTON, useDashboard, useSnapshot, useStrings } from "../parts";
import { saleShown, saleView, type SaleView } from "../sale";
import { SkeletonSale } from "../Skeleton";
import { overviewOf } from "../store";
import type { Overview } from "../types";

export function Sale() {
  const { t } = useStrings();
  const { store } = useDashboard();
  const part = overviewOf(useSnapshot(store.overview));
  if (!saleShown(part.data, store.selling)) return null;
  return (
    <Section id="sale" title={t("sale.title")} className={s.wide}>
      <Load part={part} retry={store.overview.load} skeleton={<SkeletonSale />}>
        {({ sale }) => sale && <Card sale={sale} />}
      </Load>
    </Section>
  );
}

function Card({ sale }: { sale: NonNullable<Overview["sale"]> }) {
  const { t, lang } = useStrings();
  const { store, tell } = useDashboard();
  const [asked, setAsked] = useState(false);
  const [busy, setBusy] = useState(false);
  const [failed, setFailed] = useState<string | null>(null);
  const button = useRef<HTMLButtonElement>(null);
  const id = useId();
  const view = saleView(sale, { t, lang, siteReady: BILLING_COPY, sellsToMe: store.selling });

  const send = async (open: boolean) => {
    if (busy) return;
    setBusy(true);
    setFailed(null);
    try {
      store.saleIs(await setSale(open));
      tell(t(open ? "sale.done.open" : "sale.done.paused"));
      // (From now on everybody sees plans, or nobody can order.)
      void reloadBillingConfig();
      setAsked(false);
      focusSection("sale");
    } catch (e) {
      if (!refusedWith(e, "conflict")) return setFailed(t("actionFailed"));
      // Something came in between: the list says what.
      await store.overview.load();
      tell(t("sale.fail.missing"));
      setAsked(false);
      focusSection("sale");
    } finally {
      setBusy(false);
    }
  };
  const does = view.button;
  const close = () => {
    setAsked(false);
    setFailed(null);
    requestAnimationFrame(() => button.current?.focus({ preventScroll: true }));
  };

  if (asked && does?.asks) {
    return (
      <div className={r.card}>
        <Question ask={does.asks} busy={busy} failed={failed} onYes={() => void send(does.open)} onCancel={close} />
      </div>
    );
  }
  return (
    <div className={r.card}>
      <div className={f.case} data-testid="admin-sale-card" data-state={sale.state}>
        <span className={r.tile} data-tone={view.tone} aria-hidden="true">
          <Icon icon={view.icon} />
        </span>
        <div className={f.text}>
          <h3 id={id} className={f.title}>
            {view.title}
          </h3>
          {view.text && <p className={f.body}>{view.text}</p>}
          {view.needs.length > 0 && (
            <ul className={f.needs}>
              {view.needs.map((need) => (
                <li key={need}>{need}</li>
              ))}
            </ul>
          )}
          {view.hints.map((hint) => (
            <p key={hint} className={f.hint} data-testid="admin-sale-hint">
              {hint}
            </p>
          ))}
        </div>
        {does && (
          <div className={f.acts}>
            <button
              ref={button}
              type="button"
              className={does.strong ? TINT_BUTTON : PLAIN_BUTTON}
              aria-describedby={id}
              aria-disabled={busy || undefined}
              onClick={() => (does.asks ? setAsked(true) : void send(does.open))}
            >
              {busy ? t("wait") : does.label}
            </button>
          </div>
        )}
        <Failed>{failed}</Failed>
      </div>
    </div>
  );
}

/** In the card's place, as a case's question (./ContractCase). */
function Question({
  ask,
  busy,
  failed,
  onYes,
  onCancel,
}: {
  ask: NonNullable<NonNullable<SaleView["button"]>["asks"]>;
  busy: boolean;
  failed: string | null;
  onYes: () => void;
  onCancel: () => void;
}) {
  const id = useId();
  const cancel = useRef<HTMLButtonElement>(null);
  useEffect(() => cancel.current?.focus({ preventScroll: true }), []);
  const onKey = (e: KeyboardEvent) => {
    if (e.key !== "Escape" || busy) return;
    e.preventDefault();
    onCancel();
  };
  return (
    <div className={f.ask} role="group" aria-labelledby={id} onKeyDown={onKey} data-testid="admin-sale-question">
      <div className={f.text}>
        <h3 id={id} className={f.askTitle}>
          {ask.title}
        </h3>
        <p className={f.body}>{ask.text}</p>
      </div>
      <div className={f.askSide}>
        <Answer yes={ask.yes} busy={busy} onYes={onYes} onCancel={onCancel} cancelRef={cancel} />
        <Failed>{failed}</Failed>
      </div>
    </div>
  );
}
