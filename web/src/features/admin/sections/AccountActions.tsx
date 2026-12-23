"use client";
/**
 * At a user's row, while billing is on: three dots that open what the owner
 * can do for this account, and in their place the form of the one picked:
 * minutes for a running plan, an export for one of its videos, or deleting
 * the account. The rows stand still while one is open.
 */
import { useEffect, useId, useRef, useState, type KeyboardEvent, type ReactNode } from "react";
import { ClockPlus, CopyPlus, Ellipsis, Trash2 } from "lucide-react";
import { Unbroken } from "@/components/billing/Unbroken";
import { cx } from "@/components/ui/cx";
import { Icon } from "@/components/ui/Icon";
import { TextField } from "@/components/ui/TextField";
import { plural } from "@/lib/i18n/plural";
import { newToken, outcomeUnknown, Refusal, refusedWith } from "@/lib/selling/ask";
import s from "../admin.module.css";
import f from "../contracts.module.css";
import { deleteAccount, giveExport, giveMinutes } from "../contracts";
import { Answer, Failed, PlaceForm, Segments } from "../forms";
import type { AdminKey } from "../messages";
import { intoView, useDashboard, useStrings } from "../parts";
import { minutesTyped, videoIn } from "../typed";
import type { MinuteCredit, UserRow } from "../types";

/** What is open at a row. */
export type Opened = "menu" | "minutes" | "export" | "delete";

const DOTS = "admin-more-";

export function Dots({ user, open, onToggle }: { user: UserRow; open: boolean; onToggle: () => void }) {
  const id = DOTS + user.id;
  return (
    <button
      type="button"
      id={id}
      className={cx(s.iconButton, f.dots)}
      // (Whose: the name in its row, by reference. The word stands above the list.)
      aria-labelledby={`admin-more-word admin-name-${user.id}`}
      aria-expanded={open}
      onClick={onToggle}
      data-testid="admin-user-more"
    >
      <Icon icon={Ellipsis} size={20} />
    </button>
  );
}

export function AccountActions({ user, open, onOpen }: { user: UserRow; open: Opened; onOpen: (open: Opened | null) => void }) {
  const { t } = useStrings();
  const { store } = useDashboard();
  const { sources } = user.access;
  useEffect(() => store.users.hold(), [store]);
  const close = () => {
    onOpen(null);
    requestAnimationFrame(() => document.getElementById(DOTS + user.id)?.focus({ preventScroll: true }));
  };
  switch (open) {
    case "minutes":
      return <GiveMinutes userId={user.id} still={store.users} onClose={close} />;
    case "export":
      return <GiveExport onClose={close} />;
    case "delete":
      return <DeleteQuestion user={user} onClose={close} />;
  }
  const line = (what: Opened, icon: ReactNode, key: AdminKey, danger = false) => (
    <button type="button" data-tone={danger ? "danger" : undefined} onClick={() => onOpen(what)}>
      {icon}
      {t(key)}
    </button>
  );
  return (
    <div ref={intoView} className={f.menu} data-testid="admin-user-menu">
      {/* Minutes count in a plan's month, exports for somebody who may upload. */}
      {sources.includes("plan") && line("minutes", <Icon icon={ClockPlus} size={18} />, "users.give")}
      {sources.length > 0 && line("export", <Icon icon={CopyPlus} size={18} />, "users.giveExport")}
      {line("delete", <Icon icon={Trash2} size={18} />, "users.delete", true)}
    </div>
  );
}

/** Minutes for an account with a plan, this month or the next. `still`: the
 *  list it stands in. */
export function GiveMinutes({ userId, still, onClose }: { userId: string; still: { hold: () => () => void }; onClose: () => void }) {
  const { t, lang } = useStrings();
  const { store, tell } = useDashboard();
  const form = useRef<HTMLFormElement>(null);
  const [token] = useState(newToken);
  const [minutes, setMinutes] = useState<number | null>(null);
  const [period, setPeriod] = useState<MinuteCredit["period"]>("now");
  const [wrong, setWrong] = useState<{ minutes?: AdminKey; reason?: AdminKey }>({});
  const [failed, setFailed] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  useEffect(() => still.hold(), [still]);

  const field = (name: "minutes" | "reason") => form.current?.querySelector<HTMLInputElement>(`[name="${name}"]`);
  const counted = (one: AdminKey, other: AdminKey, n: number) => t(plural<AdminKey>(lang, n, { one, other }), { n });
  const refuse = (fields: typeof wrong) => {
    setWrong(fields);
    const first = fields.minutes ? "minutes" : fields.reason ? "reason" : null;
    if (first) field(first)?.focus();
    return first !== null;
  };
  const send = async () => {
    const reason = field("reason")?.value.trim() ?? "";
    setFailed(null);
    if (refuse({ minutes: minutes === null ? "give.wrong" : undefined, reason: reason ? undefined : "give.noReason" }) || minutes === null) return;
    setBusy(true);
    try {
      await giveMinutes(userId, minutes, period, reason, token);
      tell(period === "now" ? counted("give.done.one", "give.done.other", minutes) : counted("give.doneNext.one", "give.doneNext.other", minutes));
      onClose();
    } catch (e) {
      setBusy(false);
      if (refusedWith(e, "no_contract")) setFailed(t("give.noPlan"));
      else if (refusedWith(e, "invalid_payload")) refuse(e.params.field === "reason" ? { reason: "give.noReason" } : { minutes: "give.wrong" });
      else setFailed(t(outcomeUnknown(e) ? "give.unsure" : "actionFailed"));
    }
    void store.users.ask(store.users.get().query);
  };

  return (
    <PlaceForm
      ref={form}
      title={t("users.give")}
      yes={minutes === null ? t("users.give") : counted("give.button.one", "give.button.other", minutes)}
      busy={busy}
      failed={failed}
      onSend={() => void send()}
      onCancel={onClose}
      testId="admin-give-minutes"
    >
      <TextField
        name="minutes"
        label={t("give.minutes")}
        inputMode="numeric"
        autoComplete="off"
        maxLength={4}
        error={wrong.minutes && t(wrong.minutes)}
        onInput={(e) => {
          setMinutes(minutesTyped(e.currentTarget.value));
          setWrong((w) => ({ ...w, minutes: undefined }));
        }}
      />
      <Segments
        label={t("give.month")}
        value={period}
        options={[
          ["now", t("give.now")],
          ["next", t("give.next")],
        ]}
        onChange={setPeriod}
      />
      <TextField name="reason" label={t("give.reason")} autoComplete="off" maxLength={REASON_MAX} error={wrong.reason && t(wrong.reason)} onInput={() => setWrong((w) => ({ ...w, reason: undefined }))} />
    </PlaceForm>
  );
}

/** What the reason of a credit may hold (backend/admin_credits.py). */
const REASON_MAX = 200;

/** One export more for a video: a user's videos are listed nowhere, so the
 *  person sends its link. */
function GiveExport({ onClose }: { onClose: () => void }) {
  const { t, lang } = useStrings();
  const { tell } = useDashboard();
  const form = useRef<HTMLFormElement>(null);
  const input = useRef<HTMLInputElement>(null);
  const [token] = useState(newToken);
  const [wrong, setWrong] = useState<AdminKey | null>(null);
  const [failed, setFailed] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const refuse = (key: AdminKey) => {
    setWrong(key);
    input.current?.focus();
  };
  const send = async () => {
    const video = videoIn(input.current?.value ?? "");
    setFailed(null);
    if (!video) return refuse("export.wrong");
    setBusy(true);
    try {
      const left = await giveExport(video, token);
      tell(left === null ? t("export.noLimit") : t(plural<AdminKey>(lang, left, { one: "export.done.one", other: "export.done.other" }), { n: left }));
      onClose();
    } catch (e) {
      setBusy(false);
      if (refusedWith(e, "not_found")) refuse("export.gone");
      else if (refusedWith(e, "conflict")) refuse("export.enough");
      else setFailed(t(outcomeUnknown(e) ? "give.unsure" : "actionFailed"));
    }
  };

  return (
    <PlaceForm ref={form} title={t("users.giveExport")} yes={t("export.button")} busy={busy} failed={failed} onSend={() => void send()} onCancel={onClose} testId="admin-give-export">
      <TextField
        ref={input}
        className={f.wide}
        label={t("export.link")}
        hint={t("export.hint")}
        inputMode="url"
        autoComplete="off"
        autoCapitalize="none"
        autoCorrect="off"
        spellCheck={false}
        error={wrong && t(wrong)}
        onInput={() => setWrong(null)}
      />
    </PlaceForm>
  );
}

/** Delete the account? "Abbrechen" first, as wherever something goes for
 *  good. */
function DeleteQuestion({ user, onClose }: { user: UserRow; onClose: () => void }) {
  const { t } = useStrings();
  const { store, tell } = useDashboard();
  const id = useId();
  const box = useRef<HTMLDivElement>(null);
  const cancel = useRef<HTMLButtonElement>(null);
  const [failed, setFailed] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    cancel.current?.focus({ preventScroll: true });
    intoView(box.current);
  }, []);

  const remove = async () => {
    if (busy) return;
    setBusy(true);
    setFailed(null);
    try {
      const { done } = await deleteAccount(user.id);
      if (done) return gone("delete.done");
      setFailed(t("delete.running"));
    } catch (e) {
      if (refusedWith(e, "not_found")) return gone("delete.gone");
      if (refusedWith(e, "bad_gateway")) setFailed(t("delete.stripe"));
      else if (refusedWith(e, "clerk_unavailable")) setFailed(t(ended(e) ? "delete.clerkEnded" : "delete.clerk"));
      else if (refusedWith(e, "not_deletable")) setFailed(t("delete.notHere"));
      // (It may be gone: pressed again, the server says so.)
      else setFailed(t(outcomeUnknown(e) ? "c.fail.unsure" : "actionFailed"));
    }
    setBusy(false);
  };
  const gone = (key: AdminKey) => {
    tell(t(key));
    store.accountGone(user.id);
  };
  const onKey = (e: KeyboardEvent) => {
    if (e.key !== "Escape" || busy) return;
    e.preventDefault();
    onClose();
  };

  const [before, after = ""] = t("delete.ask").split("{email}");
  return (
    <div ref={box} className={f.form} data-tone="danger" role="group" aria-labelledby={id} aria-describedby={`${id}-text`} onKeyDown={onKey} data-testid="admin-delete-question">
      <h3 id={id} className={f.askTitle}>
        {user.email ? (
          <>
            {before}
            {user.email}
            {after}
          </>
        ) : (
          t("delete.askNoEmail")
        )}
      </h3>
      <p id={`${id}-text`} className={f.body}>
        <Unbroken>{t(user.access.sources.includes("plan") ? "delete.plan" : "delete.noPlan")}</Unbroken>
      </p>
      <p className={f.body}>{t("delete.signIn")}</p>
      <Answer yes={t("users.delete")} danger busy={busy} onYes={() => void remove()} onCancel={onClose} cancelRef={cancel} />
      <Failed>{failed}</Failed>
    </div>
  );
}

/** Clerk failed late: the plan is over, nothing is deleted yet. */
const ended = (e: Refusal) => Number((e.params as { subscriptions?: number }).subscriptions ?? 0) > 0;

