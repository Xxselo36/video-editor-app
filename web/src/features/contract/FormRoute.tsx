"use client";
/**
 * What /cancel and /withdraw share before their form is there: is there
 * anything to end, who is asking, and in which language.
 *
 * Both open for anybody, signed in or not, while the server sells; without
 * plans there is no such page, and while only testers can buy nobody else
 * finds one (lib/account useForSale). A sign-in or a GET /me that doesn't come
 * only leaves the fields empty: after PATIENCE_MS the form is there all the
 * same.
 * Where the build itself says that plans are sold, it is there even when
 * the server can't be asked: a contract must always be easy to end.
 *
 * A form is about one account's contract: when another one signs in (in
 * another tab, say) it begins anew.
 */
import { notFound } from "next/navigation";
import { Fragment, useEffect, useState, useSyncExternalStore, type ReactNode } from "react";
import { cx } from "@/components/ui/cx";
import { EMPTY_TINT } from "@/components/EmptyState";
import { RouteLang, useLang, useT } from "@/i18n";
import {
  BILLING_COPY,
  loadBillingConfig,
  refreshMe,
  useAuthState,
  useBillingLoadFailed,
  useForSale,
  useMe,
} from "@/lib/account";
import { getAuthState } from "@/lib/auth";
import { deEn, type DeEn } from "@/lib/i18n/deEn";
import { BarePage } from "./frame";
import s from "./contract.module.css";

const PATIENCE_MS = 4_000;

const never = () => () => {};
const askedLang = (): DeEn | null => {
  const lang = new URLSearchParams(window.location.search).get("lang");
  return lang === "de" || lang === "en" ? lang : null;
};

/** The language of the page before: a page whose address fixes its language
 *  (/de) hands it on (components/site/ContractLinks), else the app's. */
function useFormLang(): DeEn {
  const asked = useSyncExternalStore(never, askedLang, () => null);
  const app = useLang();
  return asked ?? deEn(app);
}

type Gate = "wait" | "unreachable" | "open";

function useFormGate(): Gate {
  const forSale = useForSale();
  const failed = useBillingLoadFailed();
  const auth = useAuthState();
  const { me, status } = useMe();
  const [patient, setPatient] = useState(true);
  const [open, setOpen] = useState(false);
  useEffect(() => {
    const id = setTimeout(() => setPatient(false), PATIENCE_MS);
    return () => clearTimeout(id);
  }, []);

  if (forSale === false) notFound();
  const sells = forSale ?? (BILLING_COPY && (failed || !patient));
  const known = auth.signedIn ? me !== null || status === "error" : auth.loaded || auth.failed;
  // Once there, a form stays: something may be typed in it.
  if (!open && sells && (known || !patient)) setOpen(true);
  // (Only the account knows whether it is a tester's.)
  return open ? "open" : failed || (forSale === null && status === "error") ? "unreachable" : "wait";
}

/** Another number for every account that follows another one. (Somebody who
 *  signs in or out stays who they were: what is typed stays, too.) */
function useAccountTurn(): number {
  const { signedIn, userId } = useAuthState();
  const [last, setLast] = useState<{ userId: string | null; turn: number }>({ userId: null, turn: 0 });
  if (signedIn && userId !== last.userId) setLast({ userId, turn: last.userId === null ? last.turn : last.turn + 1 });
  return last.turn;
}

export function FormRoute({ children }: { children: ReactNode }) {
  return (
    <RouteLang lang={useFormLang()}>
      <Gated>{children}</Gated>
    </RouteLang>
  );
}

function Gated({ children }: { children: ReactNode }) {
  const t = useT();
  const gate = useFormGate();
  const turn = useAccountTurn();
  if (gate === "open") return <Fragment key={turn}>{children}</Fragment>;
  return (
    <BarePage>
      {gate === "unreachable" ? (
        <div role="alert">
          <h1 className={s.title}>{t("common.error.title")}</h1>
          <p className={s.say}>{t("app.notice.offline")}</p>
          <button
            type="button"
            className={cx(EMPTY_TINT, "mt-5")}
            onClick={() => {
              void loadBillingConfig();
              // (Signed out it would lead away, to the sign-in page.)
              if (getAuthState().signedIn) void refreshMe();
            }}
          >
            {t("common.error.retry")}
          </button>
        </div>
      ) : (
        <FormSkeleton />
      )}
    </BarePage>
  );
}

/** The form's shape while it isn't known whether there is one: it says
 *  nothing of plans or contracts. */
function FormSkeleton() {
  return (
    <div aria-busy="true" data-testid="form-loading">
      <div className={cx("skeleton", s.titleSkeleton)} />
      <div className={s.fields} aria-hidden="true">
        {[56, 96, 48, 48, 52].map((height, i) => (
          <div key={i} className="skeleton" style={{ height }} />
        ))}
      </div>
    </div>
  );
}
