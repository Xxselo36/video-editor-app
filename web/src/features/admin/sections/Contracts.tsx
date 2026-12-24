"use client";
/**
 * The contracts, while billing is on: what waits for the owner first, a case
 * each (./ContractCase); then what fits nobody we know, what was dealt with
 * in the last 90 days, and a way to enter a letter. The list loads with the
 * page and every minute, but never while a question or a form in it is open.
 */
import { useEffect, useRef, useState } from "react";
import { CircleCheck, Plus } from "lucide-react";
import { Unbroken } from "@/components/billing/Unbroken";
import { cx } from "@/components/ui/cx";
import { Icon } from "@/components/ui/Icon";
import r from "@/features/settings/settings.module.css";
import { plural } from "@/lib/i18n/plural";
import { refusedWith } from "@/lib/selling/ask";
import s from "../admin.module.css";
import { recentOf, type CaseButton } from "../cases";
import f from "../contracts.module.css";
import { act, isStranger } from "../contracts";
import { day, ms } from "../format";
import { Failed } from "../forms";
import type { AdminKey } from "../messages";
import { Facts, focusSection, Load, More, Section, ShowAll, TINT_BUTTON, useDashboard, useReload, useSnapshot, useStrings } from "../parts";
import { SkeletonContracts, SkeletonRows } from "../Skeleton";
import { partOf } from "../store";
import type { Case, Cases } from "../types";
import { ContractCase } from "./ContractCase";
import { EnterForm } from "./EnterForm";

/** Rows of what fits nobody and of what was, before "Show all". */
const FIRST = 8;

export function Contracts() {
  const { t, lang } = useStrings();
  const { store } = useDashboard();
  const part = partOf(useSnapshot(store.contracts));
  const open = part.data?.open ?? 0;
  return (
    <Section
      id="contracts"
      title={t("contracts.title")}
      meta={open ? t(plural<AdminKey>(lang, open, { one: "contracts.open.one", other: "contracts.open.other" }), { count: open }) : undefined}
      className={s.wide}
    >
      <Load part={part} retry={store.contracts.load} skeleton={<SkeletonContracts />}>
        {(list, now) => <List list={list} now={now} />}
      </Load>
    </Section>
  );
}

function List({ list, now }: { list: Cases; now: number }) {
  const { t } = useStrings();
  const { store, tell } = useDashboard();
  const [asked, setAsked] = useState<{ id: string; button: CaseButton } | null>(null);
  // Below the cases: one of them open at a time.
  const [open, setOpen] = useState<"strangers" | "recent" | "enter" | null>(null);
  const reload = useReload(store.contracts.load);
  const cases = list.cases.filter((c) => !isStranger(c));
  const strangers = list.cases.filter(isStranger);
  const toggle = (what: "strangers" | "recent") => setOpen(open === what ? null : what);
  const gone = (why: string) => {
    tell(why);
    setAsked(null);
    focusSection("contracts");
    reload();
  };

  return (
    <div className={r.card} data-testid="admin-contracts-list">
      {cases.length ? (
        <ul className={s.list} role="list">
          {cases.map((c) => (
            <ContractCase
              key={c.id}
              c={c}
              now={now}
              asked={asked?.id === c.id ? asked.button : null}
              onAsk={(button) => setAsked(button && { id: c.id, button })}
              onGone={gone}
            />
          ))}
        </ul>
      ) : (
        <div className={f.case} data-testid="admin-contracts-none">
          <span className={r.tile} data-tone="done" aria-hidden="true">
            <Icon icon={CircleCheck} />
          </span>
          <div className={f.text}>
            <h3 className={f.title}>{t("contracts.none")}</h3>
            <p className={f.body}>
              <Unbroken>{t("contracts.noneBody")}</Unbroken>
            </p>
          </div>
        </div>
      )}
      {strangers.length > 0 && (
        <div>
          <More open={open === "strangers"} expanded={open === "strangers"} onToggle={() => toggle("strangers")} testId="admin-strangers">
            <span className={f.line}>
              {t("contracts.strangers")} <span className={s.count}>{list.strangers}</span>
            </span>
          </More>
          {open === "strangers" && <Strangers cases={strangers} onGone={gone} />}
        </div>
      )}
      <div>
        <More open={open === "recent"} expanded={open === "recent"} onToggle={() => toggle("recent")} testId="admin-recent">
          {t("contracts.recent")}
        </More>
        {open === "recent" && <Recent since={list} />}
      </div>
      {open === "enter" ? (
        <EnterForm
          onClose={() => {
            setOpen(null);
            requestAnimationFrame(() => document.getElementById("admin-enter")?.focus({ preventScroll: true }));
          }}
          onEntered={() => {
            tell(t("enter.done"));
            setOpen(null);
            focusSection("contracts");
            reload();
          }}
        />
      ) : (
        <button type="button" id="admin-enter" className={cx(s.more, f.lead)} onClick={() => setOpen("enter")} data-testid="admin-enter">
          <Icon icon={Plus} size={18} />
          {t("enter.open")}
        </button>
      )}
    </div>
  );
}

/** What fits nobody we know: who typed it, when, and "seen". */
function Strangers({ cases, onGone }: { cases: Case[]; onGone: (why: string) => void }) {
  const { t, lang } = useStrings();
  const { store } = useDashboard();
  const [all, setAll] = useState(false);
  const [busy, setBusy] = useState<string | null>(null);
  const [failed, setFailed] = useState<string | null>(null);
  const list = useRef<HTMLUListElement>(null);

  const seen = async (c: Case) => {
    if (busy) return;
    setBusy(c.id);
    setFailed(null);
    const release = store.contracts.hold();
    try {
      await act(c.id, "dismiss");
      const at = cases.indexOf(c);
      store.caseDone(c);
      // Its row is gone: the focus to the one that took its place.
      requestAnimationFrame(() => {
        const buttons = list.current?.querySelectorAll("button") ?? [];
        const next = buttons[Math.min(at, buttons.length - 1)];
        if (next) next.focus({ preventScroll: true });
        else focusSection("contracts");
      });
    } catch (e) {
      if (refusedWith(e, "conflict") || refusedWith(e, "not_found")) onGone(t("c.fail.gone"));
      else setFailed(c.id);
    } finally {
      release();
      setBusy(null);
    }
  };

  return (
    <>
      <p className={f.explain}>
        <Unbroken>{t("contracts.strangersBody")}</Unbroken>
      </p>
      <ul ref={list} className={cx(s.list, f.under)} role="list">
        {(all ? cases : cases.slice(0, FIRST)).map((c) => {
          const at = ms(c.received_at);
          const id = `admin-stranger-${c.id}`;
          return (
            <li key={c.id} className={r.row} data-testid="admin-stranger">
              <span className={f.rowText}>
                <span id={id} className={cx(r.name, f.name)}>
                  {c.name || c.email}
                </span>
                <span className={cx(s.facts, f.who)}>
                  <Facts items={[c.name ? c.email : null, t(c.kind === "withdraw" ? "contracts.withdrawal" : "contracts.cancellation"), at !== null && day(at, lang)]} />
                </span>
                {failed === c.id && <Failed>{t("actionFailed")}</Failed>}
              </span>
              <button type="button" className={TINT_BUTTON} aria-describedby={id} aria-disabled={busy !== null || undefined} onClick={() => void seen(c)}>
                {busy === c.id ? t("wait") : t("c.do.seen")}
              </button>
            </li>
          );
        })}
      </ul>
      {cases.length > FIRST && <ShowAll open={all} count={cases.length} onToggle={() => setAll(!all)} />}
    </>
  );
}

/** The last 90 days, without what still waits above. `since`: the list above;
 *  whenever it is another one, this is asked again. */
function Recent({ since }: { since: Cases }) {
  const { t, lang } = useStrings();
  const { store } = useDashboard();
  const [all, setAll] = useState(false);
  const part = partOf(useSnapshot(store.recent));
  useEffect(() => void store.recent.load(), [store, since]);
  return (
    <div className={f.under} data-testid="admin-recent-list">
      <Load part={part} retry={store.recent.load} skeleton={<SkeletonRows count={3} />}>
        {(list, now) => {
          const cases = list.cases.filter((c) => !c.actions.length);
          if (!cases.length) return <p className={s.quiet}>{t("contracts.recentEmpty")}</p>;
          return (
            <>
              <ul className={s.list} role="list">
                {(all ? cases : cases.slice(0, FIRST)).map((c) => {
                  const line = recentOf(c, { t, lang, now });
                  return (
                    <li key={c.id} className={r.row}>
                      <span className={f.rowText}>
                        <span className={cx(r.name, f.name)}>{line.title}</span>
                        <span className={cx(s.facts, f.who)}>
                          <Facts items={line.facts} />
                        </span>
                        {line.note && <span className={r.sub}>{t("r.note", { note: line.note })}</span>}
                      </span>
                    </li>
                  );
                })}
              </ul>
              {cases.length > FIRST && <ShowAll open={all} count={cases.length} onToggle={() => setAll(!all)} />}
            </>
          );
        }}
      </Load>
    </div>
  );
}
