"use client";
/**
 * Deine Daten: "Konto löschen" and its dialog. A chunk of its own, as the row
 * above it (./DeleteAll).
 *
 * The dialog says what is gone then; in the closed beta that only we can let
 * the address in again; with a running plan first that it ends at once,
 * without money back, and the ways out that cost nobody anything: cancelling
 * to the end of the paid month and, while there is time, withdrawing. (Of one
 * that hasn't started everything goes back.) The plan is the page's own
 * knowledge (GET /me) or the server's, which refuses without a clear yes to
 * it.
 *
 * As the dialog above: the focus starts on Cancel, one request however often
 * the button is tapped, and while it runs nothing closes it. What didn't work
 * is said with what to do then. Once the account is gone the dialog stays as
 * it is until the page changes (./leaveAccount).
 */
import Link from "next/link";
import { useEffect, useId, useRef, useState } from "react";
import { UserX } from "lucide-react";
import { LINK } from "@/components/billing/Message";
import { WriteTo } from "@/components/billing/WriteTo";
import { Button, PRESS, buttonClass } from "@/components/ui/Button";
import { cx } from "@/components/ui/cx";
import { Dialog } from "@/components/ui/Dialog";
import { Icon } from "@/components/ui/Icon";
import { WAYS_OUT } from "@/features/contract/entry";
import { registerEnglish, useLang, useT } from "@/i18n";
import { enDeleting } from "@/i18n/messages/en/deleting";
import { useMe } from "@/lib/account";
import { isGone } from "@/lib/accountGone";
import { useDeEn } from "@/lib/i18n/deEn";
import { sentences } from "@/lib/i18n/sentences";
import { CANCEL_PATH, WITHDRAW_PATH } from "@/lib/paths";
import { contractDay, contractUntil } from "@/lib/selling/format";
import { dayToWithdraw, deleteAccount, losesBeta, runningPlan, type Asked, type RunningPlan } from "./deleteAccount";
import { leaveAccount, planEndsToo } from "./leaveAccount";
import { Label } from "./parts";
import s from "./settings.module.css";

registerEnglish(enDeleting);

const ACTION = cx(PRESS, "pointer-coarse:min-h-11 touch-manipulation select-none");

export function DeleteAccountRow() {
  const t = useT();
  const [open, setOpen] = useState(false);
  return (
    <>
      <button type="button" className={s.row} data-tone="danger" onClick={() => setOpen(true)} data-testid="settings-delete-account">
        <span className={s.tile} data-tone="danger" aria-hidden="true">
          <Icon icon={UserX} />
        </span>
        <Label name={t("app.settings.deleteAccount")} />
      </button>
      {open && <DeleteAccountDialog onClose={() => setOpen(false)} />}
    </>
  );
}

function DeleteAccountDialog({ onClose }: { onClose: () => void }) {
  const t = useT();
  const lang = useLang();
  const { me } = useMe();
  const titleId = useId();
  const cancelRef = useRef<HTMLButtonElement>(null);
  const planRef = useRef<HTMLDivElement>(null);
  const statusRef = useRef<HTMLParagraphElement>(null);
  const errorRef = useRef<HTMLParagraphElement>(null);
  const [running, setRunning] = useState(false);
  const [asked, setAsked] = useState<Asked | null>(null);
  // Set within the tap, before React draws the disabled button: a second
  // tap of the same moment finds it.
  const runningRef = useRef(false);

  const told = typeof asked === "object" ? asked : null;
  const failed = typeof asked === "string" && asked !== "gone" ? asked : null;
  const plan = told ?? runningPlan(me?.contract);

  useEffect(() => {
    const at = running ? statusRef : failed ? errorRef : told ? planRef : null;
    at?.current?.focus(); // (and into view, where the dialog scrolls)
  }, [running, failed, told]);

  const confirm = async () => {
    if (runningRef.current) return;
    runningRef.current = true;
    setAsked(null);
    setRunning(true);
    planEndsToo(plan !== null);
    const answer = await deleteAccount({ plan, lang });
    if (answer === "gone") return void leaveAccount();
    // Something else on the page was told first, and it is going already:
    // that alone can cost this request its answer (Safari).
    if (isGone()) return;
    planEndsToo(false);
    runningRef.current = false;
    setAsked(answer);
    setRunning(false);
  };

  return (
    <Dialog
      // Nothing to cancel once it runs: the dialog stays until it is done.
      onClose={() => !runningRef.current && onClose()}
      labelledBy={titleId}
      testId="dialog-delete-account"
      initialFocus={cancelRef}
      panelClassName={cx("flex max-h-[calc(100dvh-2rem)] w-full max-w-sm flex-col rounded-2xl", s.dialog)}
      panelStyle={{ background: "var(--surface-1)", border: "1px solid var(--border-hover)" }}
    >
      {/* With a plan it is higher than a phone that lies on its side: then the
          text scrolls, and the buttons stay in sight. */}
      <div className={cx("flex min-h-0 flex-col gap-3 overflow-y-auto overscroll-contain p-5 pb-0 text-pretty", s.more)}>
        <h2 id={titleId} className="text-base font-semibold" style={{ color: "var(--text-strong)" }}>
          {t("app.settings.deleteAccount.title")}
        </h2>
        {plan && (
          <div ref={planRef} tabIndex={-1} inert={running} className="flex flex-col gap-3 outline-none" data-testid="delete-account-plan">
            <p className="text-balance text-sm font-semibold" style={{ color: "var(--text-strong)" }}>
              {t(plan.started ? "app.settings.deleteAccount.plan" : "app.settings.deleteAccount.planWaits")}
            </p>
            {plan.started && <OtherWays plan={plan} />}
          </div>
        )}
        <p className="text-sm" style={{ color: "var(--text-body)" }} data-testid="delete-account-body">
          {sentences(lang, t("app.settings.deleteAccount.body"), !plan && losesBeta(me) ? t("app.settings.deleteAccount.beta") : null)}
        </p>
        {running && (
          <p
            ref={statusRef}
            tabIndex={-1}
            role="status"
            className="text-sm outline-none"
            style={{ color: "var(--text-muted)" }}
            data-testid="delete-account-progress"
          >
            {t("app.settings.deleteAccount.running")}
          </p>
        )}
        {failed && (
          <p
            ref={errorRef}
            tabIndex={-1}
            role="alert"
            className="text-sm outline-none"
            style={{ color: "var(--danger)" }}
            data-testid="delete-account-error"
          >
            {failed === "notNow" ? t("app.settings.deleteAccount.notNow") : <WriteTo>{t(`app.settings.deleteAccount.${failed}`)}</WriteTo>}
          </p>
        )}
      </div>
      {/* (The long one leaves no room for the other beside it.) */}
      <div className={cx("flex gap-2 p-5 pt-4", plan ? "flex-col" : "flex-wrap justify-end")}>
        <button
          ref={cancelRef}
          type="button"
          className={cx(buttonClass("tint", "sm"), "disabled:opacity-60", ACTION)}
          disabled={running}
          onClick={onClose}
        >
          {t("app.projects.cancel")}
        </button>
        <Button
          variant="danger"
          size="sm"
          disabled={running}
          onClick={() => void confirm()}
          data-testid="delete-account-confirm"
          className={ACTION}
        >
          {t(plan ? "app.settings.deleteAccount.confirmPlan" : "app.settings.deleteAccount")}
        </Button>
      </div>
    </Dialog>
  );
}

/** What else can be done about a running plan: it is cancelled (or was), or
 *  withdrawn. The links hold their label and nothing else (features/
 *  contract/entry), in the two languages of the pages behind them. */
function OtherWays({ plan }: { plan: RunningPlan }) {
  const t = useT();
  const lang = useLang();
  const page = useDeEn();
  const end = contractUntil(plan.ends_at, lang, t);
  const until = contractDay(dayToWithdraw(plan), lang);
  return (
    <ul role="list" className="flex list-none flex-col gap-3 p-0 text-sm pointer-coarse:gap-1" style={{ color: "var(--text-body)" }}>
      <li>
        {plan.cancelled ? (
          t("app.settings.deleteAccount.cancelled", { date: end })
        ) : (
          <>
            {plan.unpaid
              ? t("app.settings.deleteAccount.cancelUnpaid")
              : end
                ? t("app.settings.deleteAccount.cancel", { date: end })
                : t("app.settings.deleteAccount.cancelOpen")}
            <WayOut href={CANCEL_PATH} lang={page}>
              {WAYS_OUT[page].cancel}
            </WayOut>
          </>
        )}
      </li>
      {plan.withdraw && (
        <li>
          {until ? t("app.settings.deleteAccount.withdraw", { date: until }) : t("app.settings.deleteAccount.withdrawOpen")}
          <WayOut href={WITHDRAW_PATH} lang={page}>
            {WAYS_OUT[page].withdraw}
          </WayOut>
        </li>
      )}
    </ul>
  );
}

/** On a line of its own, as high as a finger needs it. */
function WayOut({ href, lang, children }: { href: string; lang: string; children: string }) {
  return (
    <span className="block">
      <Link href={href} lang={lang} className={cx(LINK, "inline-flex items-center pointer-coarse:min-h-11")}>
        {children}
      </Link>
    </span>
  );
}
