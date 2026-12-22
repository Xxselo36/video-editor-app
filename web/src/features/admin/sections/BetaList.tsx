"use client";
/**
 * The beta list: who may upload. Adding addresses (one or several, as they
 * are pasted) and taking one off; one that is off it is back with a tap, or
 * deleted for good, as the privacy policy promises who asks for it. Both are
 * asked for in the address's own row. An address is visible text only: in the
 * page's ids a number stands for it (numberOf), and the input is read when
 * sent, never mirrored into the page's HTML.
 */
import { useCallback, useEffect, useRef, useState, type FormEvent, type KeyboardEvent } from "react";
import { X } from "lucide-react";
import { Button } from "@/components/ui/Button";
import { cx } from "@/components/ui/cx";
import { Icon } from "@/components/ui/Icon";
import { TextField } from "@/components/ui/TextField";
import r from "@/features/settings/settings.module.css";
import { plural } from "@/lib/i18n/plural";
import s from "../admin.module.css";
import { approve, forgetAddress, removeFromBeta } from "../api";
import type { DashLang } from "../entry";
import { day, dayYear, ms } from "../format";
import type { AdminKey, Say } from "../messages";
import { MAX_EMAILS, parseEmails } from "../parseEmails";
import { Facts, focusSection, Load, More, numberOf, Section, ShowAll, SMALL_BUTTON, TINT_BUTTON, useDashboard, useSnapshot, useStrings } from "../parts";
import { SkeletonRows } from "../Skeleton";
import { blockOf, partOf } from "../store";
import type { ApproveResult, BetaEmail, BetaList as List } from "../types";

/** Rows before "Show all": the newest. */
const FIRST = 4;
const isOn = (e: BetaEmail) => e.status === "active" || e.status === "pending";
/** The fold of a removed row (admin.module.css .fold). */
const FOLD_MS = 180;

/** "2 addresses approved. 1 was on the list already." */
export function useApprovedText() {
  const { t, lang } = useStrings();
  return useCallback(
    (results: ApproveResult[]) => {
      const approved = results.filter((x) => x === "added" || x === "reactivated").length;
      const already = results.filter((x) => x === "already").length;
      return [
        approved > 0 && t(plural<AdminKey>(lang, approved, { one: "beta.approved.one", other: "beta.approved.other" }), { count: approved }),
        already > 0 && t(plural<AdminKey>(lang, already, { one: "beta.already.one", other: "beta.already.other" }), { count: already }),
      ]
        .filter(Boolean)
        .join(" ");
    },
    [t, lang],
  );
}

function AddForm() {
  const { t, lang } = useStrings();
  const { store, tell } = useDashboard();
  const approvedText = useApprovedText();
  const input = useRef<HTMLInputElement>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const wrong = (list: string[]) =>
    t(plural<AdminKey>(lang, list.length, { one: "beta.add.invalid.one", other: "beta.add.invalid.other" }), { list: list.join(", ") });

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    const field = input.current;
    if (!field || busy) return;
    // Whatever comes of it, the next thing to do is in the field.
    field.focus();
    const { valid, invalid } = parseEmails(field.value);
    if (invalid.length) return setError(wrong(invalid));
    if (!valid.length) return setError(t("beta.add.empty"));
    if (valid.length > MAX_EMAILS) return setError(t("beta.add.tooMany", { max: MAX_EMAILS }));
    setError(null);
    setBusy(true);
    try {
      const results = await approve(valid);
      // What the server itself doesn't take stays in the field.
      const refused = valid.filter((_, i) => results[i] === "invalid");
      field.value = refused.join(", ");
      if (refused.length) setError(wrong(refused));
      const done = approvedText(results);
      if (done) tell(done);
      store.betaChanged();
    } catch {
      setError(t("actionFailed"));
    } finally {
      setBusy(false);
    }
  };

  return (
    <form className={cx(r.card, s.add)} noValidate onSubmit={(e) => void submit(e)} data-testid="admin-beta-add">
      <TextField
        ref={input}
        label={t("beta.add")}
        hint={t("beta.add.hint")}
        error={error}
        onInput={() => error && setError(null)}
        name="emails"
        type="email"
        multiple
        inputMode="email"
        enterKeyHint="done"
        autoComplete="off"
        autoCapitalize="none"
        autoCorrect="off"
        spellCheck={false}
        placeholder={t("beta.add.placeholder")}
        action={
          <Button type="submit" className={cx(SMALL_BUTTON, "min-h-11")} aria-disabled={busy || undefined}>
            {busy ? t("wait") : t("beta.add.button")}
          </Button>
        }
      />
    </form>
  );
}

/** How an address stands: on the list (since when, how long), or off it. */
function stateFacts(e: BetaEmail, t: Say, lang: DashLang): string[] {
  const on = (iso: string | null, write = day) => {
    const at = ms(iso);
    return { date: at === null ? "–" : write(at, lang) };
  };
  switch (e.status) {
    case "active":
      return [t("beta.state.active", on(e.activated_at)), t("beta.state.until", on(e.until, dayYear))];
    case "pending":
      return [t("beta.state.pending"), t("beta.state.added", on(e.added_at))];
    case "expired":
      return [t("beta.state.expired", on(e.until, dayYear))];
    case "removed":
      return [t("beta.state.removed", on(e.removed_at))];
  }
}

/** The row as a question about its address (`ask`, with its {email}): Cancel
 *  first (Escape does it too), then the yes, which stays until it is done. */
function Question({ email, ask, yes, act, onCancel, onDone }: { email: string; ask: string; yes: string; act: (email: string) => Promise<void>; onCancel: () => void; onDone: () => void }) {
  const { t } = useStrings();
  const cancel = useRef<HTMLButtonElement>(null);
  const [state, setState] = useState<"ask" | "busy" | "failed">("ask");
  useEffect(() => cancel.current?.focus({ preventScroll: true }), []);
  const [before, after = ""] = ask.split("{email}");
  const id = `admin-ask-${numberOf(email)}`;
  const confirm = async () => {
    if (state === "busy") return;
    setState("busy");
    try {
      await act(email);
      onDone();
    } catch {
      setState("failed");
    }
  };
  const onKey = (e: KeyboardEvent) => {
    if (e.key !== "Escape" || state === "busy") return;
    e.preventDefault();
    onCancel();
  };
  return (
    <div className={s.question} role="group" aria-labelledby={id} onKeyDown={onKey} data-testid="admin-beta-question">
      <p id={id} className={s.questionText}>
        {before}
        <b>{email}</b>
        {after}
      </p>
      {state === "failed" && (
        <p role="alert" className={s.questionError}>
          {t("actionFailed")}
        </p>
      )}
      <div className={s.buttons}>
        <button ref={cancel} type="button" className={TINT_BUTTON} aria-disabled={state === "busy" || undefined} onClick={() => state !== "busy" && onCancel()}>
          {t("beta.cancel")}
        </button>
        <Button variant="danger" size="sm" className={SMALL_BUTTON} aria-disabled={state === "busy" || undefined} onClick={() => void confirm()}>
          {state === "busy" ? t("wait") : yes}
        </Button>
      </div>
    </div>
  );
}

type Asked = { email: string; onCancel: () => void; onDone: () => void };

/** Off the list? What a yes means for somebody who is in, for an address
 *  nobody has signed in with, or for nobody at all as long as the gate
 *  refuses no one. */
function RemoveQuestion({ pending, ...asked }: Asked & { pending: boolean }) {
  const { t } = useStrings();
  const { store } = useDashboard();
  const gate = blockOf(useSnapshot(store.overview), "switches").data?.access_gate ?? "on";
  const ask = t(gate !== "on" ? "beta.question.idle" : pending ? "beta.question.pending" : "beta.question");
  return <Question {...asked} ask={ask} yes={t("beta.remove")} act={removeFromBeta} />;
}

/** The entry of an address that is off the list, for good? */
function ForgetQuestion(asked: Asked) {
  const { t } = useStrings();
  return <Question {...asked} ask={t("beta.forget.question")} yes={t("beta.forget")} act={forgetAddress} />;
}

/** An address that is off the list or whose months are over: back on it. */
function Again({ email }: { email: string }) {
  const { t } = useStrings();
  const { store, tell } = useDashboard();
  const approvedText = useApprovedText();
  const [busy, setBusy] = useState(false);
  const again = async () => {
    if (busy) return;
    setBusy(true);
    try {
      const done = approvedText(await approve([email]));
      if (!done) throw new Error("not taken");
      tell(done);
      store.betaChanged();
      focusSection("beta");
    } catch {
      tell(t("actionFailed"));
    }
    setBusy(false);
  };
  const n = numberOf(email);
  return (
    <button
      type="button"
      id={`admin-again-${n}`}
      className={TINT_BUTTON}
      aria-labelledby={`admin-again-${n} admin-mail-${n}`}
      aria-disabled={busy || undefined}
      onClick={() => void again()}
    >
      {busy ? t("wait") : t("users.approve")}
    </button>
  );
}

function Rows({ list }: { list: List }) {
  const { t, lang } = useStrings();
  const { store, tell } = useDashboard();
  const [all, setAll] = useState(false);
  const [former, setFormer] = useState(false);
  // Whose row is a question: off the list (`on`), or deleted for good. (Only
  // while the address still stands as it was asked about.)
  const [asking, setAsking] = useState<{ email: string; on: boolean } | null>(null);
  const [leaving, setLeaving] = useState<string | null>(null);

  // Who is on the list, the newest first (as the server sorts them); apart
  // from them who was.
  const current = list.emails.filter(isOn);
  const past = list.emails.filter((e) => !isOn(e));
  const whole = all || current.length <= FIRST;

  const close = (email: string) => {
    setAsking(null);
    // The button that asked is back: the focus with it.
    requestAnimationFrame(() => document.getElementById(`admin-ask-for-${numberOf(email)}`)?.focus({ preventScroll: true }));
  };
  // Its row folds away, then the list is without it (`change`), and asked anew.
  const leave = (email: string, said: AdminKey, change: (emails: BetaEmail[], now: string) => BetaEmail[]) => {
    tell(t(said));
    setLeaving(email);
    const still = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    setTimeout(
      () => {
        store.beta.patch((d) => ({ ...d, emails: change(d.emails, d.as_of) }));
        setAsking(null);
        setLeaving(null);
        focusSection("beta");
        store.betaChanged();
      },
      still ? 0 : FOLD_MS,
    );
  };
  const removed = (email: string) =>
    leave(email, "beta.removed", (emails, now) => emails.map((e) => (e.email === email ? { ...e, status: "removed", removed_at: now } : e)));
  const forgotten = (email: string) => leave(email, "beta.forgotten", (emails) => emails.filter((e) => e.email !== email));

  const row = (e: BetaEmail) => {
    const n = numberOf(e.email);
    const on = isOn(e);
    const ask = () => setAsking({ email: e.email, on });
    const asked = { email: e.email, onCancel: () => close(e.email) };
    return (
      <li key={n} className={s.fold} data-leaving={leaving === e.email || undefined} data-testid="admin-beta-row">
        {asking?.email !== e.email || asking.on !== on ? (
          <div className={cx(r.row, s.betaRow)} data-former={!on || undefined}>
            <span className={r.label}>
              <span id={`admin-mail-${n}`} className={r.name}>
                {e.email}
              </span>
              <span className={s.state} data-state={e.status}>
                <span className={s.facts}>
                  <Facts items={stateFacts(e, t, lang)} />
                </span>
              </span>
            </span>
            {on ? (
              <button
                type="button"
                id={`admin-ask-for-${n}`}
                className={s.iconButton}
                aria-labelledby={`admin-remove-word admin-mail-${n}`}
                onClick={ask}
                data-testid="admin-beta-remove"
              >
                <Icon icon={X} size={18} />
              </button>
            ) : (
              <span className={s.buttons}>
                <button
                  type="button"
                  id={`admin-ask-for-${n}`}
                  className={cx(SMALL_BUTTON, s.forget)}
                  aria-labelledby={`admin-ask-for-${n} admin-mail-${n}`}
                  onClick={ask}
                  data-testid="admin-beta-forget"
                >
                  {t("beta.forget")}
                </button>
                <Again email={e.email} />
              </span>
            )}
          </div>
        ) : on ? (
          <RemoveQuestion {...asked} pending={e.status === "pending"} onDone={() => removed(e.email)} />
        ) : (
          <ForgetQuestion {...asked} onDone={() => forgotten(e.email)} />
        )}
      </li>
    );
  };

  return (
    <>
      <span id="admin-remove-word" hidden>
        {t("beta.removeName")}
      </span>
      <div className={r.card}>
        {current.length ? (
          <ul className={s.list} role="list">
            {(whole ? current : current.slice(0, FIRST)).map(row)}
          </ul>
        ) : (
          <p className={s.quiet}>{t("beta.empty")}</p>
        )}
        {current.length > FIRST && <ShowAll open={all} count={current.length} onToggle={() => setAll(!all)} />}
        {past.length > 0 && whole && (
          <More open={former} expanded={former} onToggle={() => setFormer(!former)} testId="admin-beta-former">
            {t("beta.former", { count: past.length })}
          </More>
        )}
        {former && whole && past.length > 0 && (
          <ul className={s.list} role="list">
            {past.map(row)}
          </ul>
        )}
      </div>
    </>
  );
}

export function BetaList() {
  const { t, lang } = useStrings();
  const { store } = useDashboard();
  const part = partOf(useSnapshot(store.beta));
  const active = part.data?.counts.active ?? 0;
  const onList = active + (part.data?.counts.pending ?? 0);
  return (
    <Section
      id="beta"
      title={t("beta.title")}
      meta={onList ? t(plural<AdminKey>(lang, onList, { one: "beta.meta.one", other: "beta.meta.other" }), { count: onList, active }) : undefined}
    >
      <AddForm />
      <Load part={part} retry={store.beta.load} skeleton={<SkeletonRows count={FIRST} />}>
        {(list) => <Rows list={list} />}
      </Load>
    </Section>
  );
}
