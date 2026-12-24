"use client";
/**
 * One case of the contracts' list: what it says (../cases), its buttons, the
 * question before money moves in the case's own place, and what came of it.
 * A tap that only ticks off or tries again goes at once; whatever ends a
 * contract, pays back or pays nothing back is asked first, with the amount
 * the server will send, to the cent.
 */
import { useEffect, useId, useLayoutEffect, useRef, useState, type KeyboardEvent } from "react";
import { CircleCheck } from "lucide-react";
import { Unbroken } from "@/components/billing/Unbroken";
import { Choices } from "@/components/ui/Choices";
import { cx } from "@/components/ui/cx";
import { Icon } from "@/components/ui/Icon";
import { TextField } from "@/components/ui/TextField";
import r from "@/features/settings/settings.module.css";
import { outcomeUnknown, Refusal, refusedWith } from "@/lib/selling/ask";
import { fmtCents } from "@/lib/selling/format";
import s from "../admin.module.css";
import { doneOf, orderOf, parseCents, questionOf, sumOf, viewOf, type CaseButton, type Done, type Line, type Words } from "../cases";
import f from "../contracts.module.css";
import { act, caseNow } from "../contracts";
import { Answer, Failed, PLAIN_BUTTON } from "../forms";
import { Facts, focusSection, intoView, TINT_BUTTON, useDashboard, useStrings } from "../parts";
import type { Case, CaseAction } from "../types";
import { GiveMinutes } from "./AccountActions";

/** What a tap ran into: a sentence, or one about the field that is asked. */
type Trouble = { failed?: string; wrong?: string };

/** A sentence, its amounts standing out. */
function Sentence({ line }: { line: Line }) {
  return line.text.split(/(\{\w+\})/).map((part, i) => {
    const amount = line.bold?.[part.slice(1, -1)];
    return amount === undefined ? <Unbroken key={i}>{part}</Unbroken> : <b key={i}>{amount}</b>;
  });
}

/** Opens the mail program. (Made at the tap: no address stands in the page's
 *  attributes.) */
function writeTo(email: string) {
  const link = document.createElement("a");
  link.href = `mailto:${encodeURIComponent(email).replace("%40", "@")}`;
  link.click();
}

const buttonId = (c: Case, does: CaseButton["does"]) => `admin-case-${c.id}-${does}`;

export function ContractCase({
  c,
  now,
  asked,
  onAsk,
  onGone,
}: {
  c: Case;
  now: number;
  /** Its button whose question (or form) is open. */
  asked: CaseButton | null;
  onAsk: (button: CaseButton | null) => void;
  /** It isn't as the page has it (any more): say so and load again. */
  onGone: (why: string) => void;
}) {
  const { t, lang } = useStrings();
  const { store } = useDashboard();
  const words: Words = { t, lang, now };
  const [picked, setPicked] = useState<string>();
  const [done, setDone] = useState<Done | null>(null);
  const [busy, setBusy] = useState<CaseButton["does"] | null>(null);
  const [failed, setFailed] = useState<string | null>(null);
  const running = useRef(false);
  const row = useRef<HTMLLIElement>(null);

  // Gone with the next list while the focus was in it: to the heading.
  useLayoutEffect(() => {
    const li = row.current;
    return () => {
      if (li?.contains(document.activeElement)) requestAnimationFrame(() => focusSection("contracts"));
    };
  }, []);

  /** Does it. Null: it is settled, one way or the other. */
  const run = async (button: CaseButton, more: { amount?: number; note?: string } = {}): Promise<Trouble | null> => {
    if (running.current) return null;
    running.current = true;
    const action = button.does as CaseAction;
    const sum = sumOf(c, action, picked);
    const order = action === "withdraw_now" || action === "assign" ? orderOf(c, picked) : undefined;
    const settle = (after: Case) => {
      if (action === "assign") {
        // It goes on as a case of its own, or as none: the new list says it.
        onGone(t(c.kind === "withdraw" ? "c.done.assign.withdraw" : "c.done.assign.cancel"));
        return null;
      }
      const back = action === "dismiss" || action === "retry" ? 0 : (more.amount ?? after.refund?.amount ?? sum?.back ?? 0);
      setDone(doneOf(c, button, after, back, words));
      store.caseDone(c);
      onAsk(null);
      return null;
    };
    // (The list must not take the row away before it can say what came of it.)
    const release = store.contracts.hold();
    try {
      const after = await act(c.id, action, { ...more, ...(order && { order_id: order.order_id }) });
      if (action === "retry" && !after.handled_at) return { failed: t("c.fail.again") };
      return settle(after);
    } catch (e) {
      if (refusedWith(e, "bad_gateway")) return { failed: t("c.fail.stripe") };
      if (refusedWith(e, "conflict") || refusedWith(e, "not_found")) onGone(t("c.fail.gone"));
      else if (refusedWith(e, "invalid_payload") && e.params.field === "amount") {
        return { wrong: e.params.max === undefined ? t("c.ask.end.wrong") : t("c.ask.end.tooMuch", { amount: fmtCents(Number(e.params.max), lang) }) };
      } else if (e instanceof Refusal && e.status === 400) onGone(t("c.fail.changed"));
      else if (outcomeUnknown(e)) {
        // The money can be on its way all the same.
        const now = await caseNow(c.id);
        return now?.handled_at ? settle(now) : { failed: t(now ? "c.fail.notYet" : "c.fail.unsure") };
      } else return { failed: t("actionFailed") };
      return null;
    } finally {
      release();
      running.current = false;
    }
  };

  const tap = async (button: CaseButton) => {
    if (running.current) return;
    setFailed(null);
    if (button.does === "write") return writeTo(c.email ?? "");
    if (button.asks || button.does === "minutes") return onAsk(button);
    setBusy(button.does);
    const trouble = await run(button);
    setBusy(null);
    setFailed(trouble?.failed ?? trouble?.wrong ?? null);
  };
  /** The button that asked is back, and the focus with it. */
  const close = () => {
    const from = asked;
    onAsk(null);
    if (from) requestAnimationFrame(() => document.getElementById(buttonId(c, from.does))?.focus({ preventScroll: true }));
  };

  const view = viewOf(c, words, picked);
  const id = `admin-case-${c.id}`;
  return (
    <li ref={row} data-testid="admin-case">
      {done ? (
        <Settled done={done} email={c.email} />
      ) : asked && asked.does !== "minutes" ? (
        <Ask c={c} button={asked} picked={picked} words={words} onCancel={close} run={(more) => run(asked, more)} />
      ) : (
        <div className={f.case}>
          <span className={r.tile} data-tone={view.tone === "plain" ? undefined : view.tone} aria-hidden="true">
            <Icon icon={view.icon} />
          </span>
          <div className={f.text}>
            <h3 id={id} className={f.title}>
              {view.title}
            </h3>
            <p className={cx(s.facts, f.who)}>
              <Facts items={view.facts} />
            </p>
            {view.quote && <blockquote className={f.quote}>{t("c.quote", { text: view.quote })}</blockquote>}
            {view.lines.map((line, i) => (
              <p key={i} className={f.body}>
                <Sentence line={line} />
                {view.deadline && i === view.lines.length - 1 && (
                  <>
                    {" "}
                    <span className={f.deadline} data-soon={view.deadline.soon || undefined}>
                      {view.deadline.text}
                    </span>
                  </>
                )}
              </p>
            ))}
            {view.choices.length > 0 && (
              <Choices
                className={f.pick}
                aria-label={t("c.several.pick")}
                value={orderOf(c, picked)?.order_id ?? ""}
                options={view.choices.map((o) => ({ value: o.id, text: o.label, under: o.amount }))}
                onChange={setPicked}
              />
            )}
          </div>
          {view.buttons.length > 0 && (
            <div className={f.acts}>
              {view.buttons.map((button, i) => (
                <button
                  key={button.does}
                  type="button"
                  id={buttonId(c, button.does)}
                  className={i === 0 && view.recommended ? TINT_BUTTON : PLAIN_BUTTON}
                  // (Whose button it is: the case's title.)
                  aria-describedby={id}
                  aria-disabled={busy !== null || undefined}
                  onClick={() => void tap(button)}
                >
                  {busy === button.does ? t("wait") : button.label}
                </button>
              ))}
            </div>
          )}
          <Failed>{failed}</Failed>
        </div>
      )}
      {asked?.does === "minutes" && c.user_id && <GiveMinutes userId={c.user_id} still={store.contracts} onClose={close} />}
    </li>
  );
}

/** What came of it, in the case's place until the list is loaded again. */
function Settled({ done, email }: { done: Done; email: string | null }) {
  const { t } = useStrings();
  const title = useRef<HTMLHeadingElement>(null);
  useEffect(() => {
    title.current?.focus({ preventScroll: true });
    intoView(title.current);
  }, []);
  return (
    <div className={f.case} data-testid="admin-case-done">
      <span className={r.tile} data-tone="done" aria-hidden="true">
        <Icon icon={CircleCheck} />
      </span>
      <div className={f.text}>
        <h3 ref={title} tabIndex={-1} className={f.title}>
          {done.title}
        </h3>
        {done.text && (
          <p className={f.body}>
            <Unbroken>{done.text}</Unbroken>
          </p>
        )}
      </div>
      {done.write && email && (
        <div className={f.acts}>
          <button type="button" className={TINT_BUTTON} onClick={() => writeTo(email)}>
            {t("c.do.write")}
          </button>
        </div>
      )}
    </div>
  );
}

/** The question in the case's place: "Abbrechen" first (Escape does it too),
 *  then the yes, which names the amount again. */
function Ask({
  c,
  button,
  picked,
  words,
  onCancel,
  run,
}: {
  c: Case;
  button: CaseButton;
  picked: string | undefined;
  words: Words;
  onCancel: () => void;
  run: (more: { amount?: number; note?: string }) => Promise<Trouble | null>;
}) {
  const { t } = words;
  const { store } = useDashboard();
  const id = useId();
  const box = useRef<HTMLDivElement>(null);
  const cancel = useRef<HTMLButtonElement>(null);
  const input = useRef<HTMLInputElement>(null);
  const [question] = useState(() => questionOf(c, button.does as CaseAction, words, picked));
  const { field } = question;
  const [cents, setCents] = useState(() => (field?.kind === "amount" ? parseCents(field.start) : null));
  const [busy, setBusy] = useState(false);
  const [trouble, setTrouble] = useState<Trouble | null>(null);

  useEffect(() => store.contracts.hold(), [store]);
  useEffect(() => {
    cancel.current?.focus({ preventScroll: true });
    intoView(box.current);
  }, []);

  const yes = async () => {
    if (busy) return;
    if (field?.kind === "amount" && cents === null) {
      setTrouble({ wrong: t("c.ask.end.wrong") });
      input.current?.focus();
      return;
    }
    setBusy(true);
    setTrouble(null);
    const note = field?.kind === "note" ? input.current?.value.trim() : "";
    const got = await run({ ...(field?.kind === "amount" && cents !== null && { amount: cents }), ...(note && { note }) });
    // (Settled, the question is gone.)
    setBusy(false);
    setTrouble(got);
    if (got?.wrong) input.current?.focus();
  };
  const onKey = (e: KeyboardEvent) => {
    if (e.key === "Escape" && !busy) {
      e.preventDefault();
      onCancel();
    } else if (e.key === "Enter" && e.target === input.current) {
      // "Done" on a phone's keyboard only closes it: no money moves by it.
      e.preventDefault();
      input.current?.blur();
    }
  };

  return (
    <div ref={box} className={f.ask} role="group" aria-labelledby={id} aria-describedby={`${id}-text`} onKeyDown={onKey} data-testid="admin-case-question">
      <div className={f.text}>
        <h3 id={id} className={f.askTitle}>
          {question.title}
        </h3>
        <p className={cx(s.facts, f.who)}>
          <Facts items={question.facts} />
        </p>
        <p id={`${id}-text`} className={f.body}>
          <Unbroken>{question.text}</Unbroken>
        </p>
      </div>
      <div className={f.askSide}>
        {question.sum.length > 0 && (
          <dl className={f.sum}>
            {question.sum.map((row) => (
              <div key={row.label}>
                <dt>{row.label}</dt>
                <dd>{row.amount}</dd>
              </div>
            ))}
          </dl>
        )}
        {field?.kind === "amount" && (
          <TextField
            ref={input}
            className={f.euros}
            label={t("c.ask.end.amount")}
            hint={field.hint}
            error={trouble?.wrong}
            defaultValue={field.start}
            inputMode="decimal"
            enterKeyHint="done"
            autoComplete="off"
            onInput={(e) => {
              setCents(parseCents(e.currentTarget.value));
              setTrouble(null);
            }}
          />
        )}
        {field?.kind === "note" && <TextField ref={input} label={t("c.ask.note")} maxLength={NOTE_MAX} enterKeyHint="done" autoComplete="off" />}
        <Answer yes={question.yes(cents)} busy={busy} onYes={() => void yes()} onCancel={onCancel} cancelRef={cancel} />
        <Failed>{trouble?.failed}</Failed>
      </div>
    </div>
  );
}

/** What a note may hold (backend/declarations.py). */
const NOTE_MAX = 500;
