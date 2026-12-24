"use client";
import dynamic from "next/dynamic";
import Link from "next/link";
import { useEffect } from "react";
import { ChevronRight, UserX } from "lucide-react";
import { useLang, useT } from "@/i18n";
import { BILLING_COPY, fmtDate, loadBillingConfig, refreshMe, useAuthState, useForSale, useMe, type Me } from "@/lib/account";
import { accessOf, exportsPerVideo, isClosedOut, isOwner, minutesOf } from "@/lib/access";
import { useConfig } from "@/lib/config";
import { inMinutes } from "@/lib/i18n/inMinutes";
import { fmtCount } from "@/lib/i18n/plural";
import { sentences } from "@/lib/i18n/sentences";
import { minimumCharge } from "@/lib/minutes";
import { AppPage } from "@/components/AppPage";
import { OtherAddress } from "@/components/auth/OtherAddress";
import { EMPTY_TINT } from "@/components/EmptyState";
import { PageTitle } from "@/components/PageTitle";
import { useInShell } from "@/components/shell/useShell";
import { cx } from "@/components/ui/cx";
import { Icon } from "@/components/ui/Icon";
import { PHRASES } from "@/components/ui/phrases";
import { DATA_TITLE_ID, DeleteAccountRow } from "@/features/settings/DeleteAllShell";
import { Label } from "@/features/settings/parts";
import s from "@/features/settings/settings.module.css";
import { BetaBlock } from "./BetaBlock";
import { MinutesBlock } from "./MinutesBlock";
import { SubpageHeader } from "./SubpageHeader";

/** The place of the plan's card and of "Dein Vertrag" below it, so that what
 *  comes after them stays off the screen meanwhile, however tall a phone. */
const PlanSkeleton = () => (
  <div aria-hidden="true" className="flex min-h-dvh flex-col gap-7 min-[960px]:min-h-0">
    <div className="skeleton h-[338px] rounded-2xl" />
    <div className="skeleton h-72 rounded-2xl" />
  </div>
);

// The order, the plan and the contract: only for an account that is sold
// plans, so nobody else loads their code.
const loadPlan = () => import("@/features/contract/AccountPlan").then((m) => m.AccountPlan);
const AccountPlan = dynamic(loadPlan, { ssr: false, loading: PlanSkeleton });

// The card of this page: its blocks under each other.
const CARD = cx(
  "flex flex-col gap-6 rounded-2xl border border-[var(--border)] bg-[var(--surface-1)] p-5 shadow-[var(--shadow-sm)] sm:p-6",
  PHRASES,
);
const HEADLINE = "text-balance text-2xl font-bold";

/** The account where no plan is needed or sold (the closed beta; the
 *  owner's): what lets it in, and its minutes. Nothing to choose or to buy
 *  here. */
function AccessCard({ me }: { me: Me }) {
  const t = useT();
  const lang = useLang();
  const config = useConfig();
  const who = accessOf(me);
  if (who === "owner") {
    // (No minutes to run out of, no plan to miss.)
    return (
      <div className={CARD} data-testid="account-access" data-access={who}>
        <div className={HEADLINE}>{t("app.account.owner")}</div>
      </div>
    );
  }
  if (isClosedOut(me)) {
    return (
      <div className={CARD} data-testid="account-access" data-access={who}>
        <div>
          <h2 className={HEADLINE}>{t("app.access.title")}</h2>
          <p className="mt-2 max-w-[65ch] text-pretty text-sm leading-relaxed text-[var(--text-body)]">{t("app.access.body")}</p>
          <OtherAddress />
        </div>
      </div>
    );
  }
  const beta = me.access?.beta?.active ? me.access.beta : null;
  const minutes = minutesOf(me);
  // The day new ones come (none in the beta's last month).
  const next = minutes && fmtDate(minutes.renewsAt, lang);
  // What counts, and how often a video can be exported: each only where
  // the server says it holds.
  const least = minimumCharge(config.limits);
  const exports = exportsPerVideo(me, config);
  const note = sentences(
    lang,
    least > 0 ? t("app.account.betaNoteMin", { min: inMinutes(least, lang) }) : t("app.account.betaNote"),
    exports === null ? null : t("app.account.betaNoteExports", { n: fmtCount(exports, lang) }),
  );
  return (
    <div className={CARD} data-testid="account-access" data-access={who}>
      {beta && <BetaBlock beta={beta} />}
      {minutes ? (
        <>
          <MinutesBlock
            minutes={minutes}
            label={t("app.account.usage")}
            note={next && t("app.account.betaNext", { date: next })}
          />
          <p className="text-pretty text-xs leading-normal text-[var(--text-muted)]" data-testid="account-access-note">
            {note}
          </p>
        </>
      ) : (
        !beta && <p className="text-sm text-[var(--text-body)]">{t("app.settings.closedBeta")}</p>
      )}
    </div>
  );
}

/** "Konto löschen", last on the page: it leads to Einstellungen, where it is
 *  done; without the app's shell there are none, and it is done here. */
function DeleteAccount({ shell }: { shell: boolean }) {
  const t = useT();
  return (
    <div className={cx(s.card, "mt-7")}>
      {shell ? (
        <Link href={`/app/settings#${DATA_TITLE_ID}`} className={s.row} data-testid="account-delete">
          <span className={s.tile} aria-hidden="true">
            <Icon icon={UserX} />
          </span>
          <Label name={t("app.settings.deleteAccount")} />
          <Icon icon={ChevronRight} className={s.chev} />
        </Link>
      ) : (
        <DeleteAccountRow />
      )}
    </div>
  );
}

/**
 * /app/account — while plans are sold to this account the order that isn't
 * settled, its plan and its contract (features/contract/AccountPlan); in the
 * closed beta, where none are, what lets the account in and its minutes
 * (AccessCard).
 */
export function AccountView() {
  const t = useT();
  const shell = useInShell();
  const auth = useAuthState();
  const { status, me } = useMe();
  // (In a build that sells the plan has its place from the start.)
  const sells = useForSale() ?? BILLING_COPY;
  // Beside GET /me, not after it.
  useEffect(() => {
    if (sells) void loadPlan().catch(() => {});
  }, [sells]);

  const email = auth.email ?? me?.user?.email ?? null;
  // Plans, where they are sold; the owner needs none (his own, if he has one).
  const plans =
    Boolean(me?.billing?.enabled) &&
    (accessOf(me) !== "owner" || Boolean(me?.plan || me?.subscription || me?.contract || me?.order));

  const title = t("app.account.title");
  const content = (
    <>
      {email && (
        <p className={cx("break-words text-sm", sells ? "mb-4" : "mb-8")} style={{ color: "var(--text-muted)" }}>
          {t("app.account.signedInAs", { email })}
        </p>
      )}

      {!me ? (
        status === "error" ? (
          <>
            <p className="text-sm" style={{ color: "var(--text-body)" }}>
              {t("app.account.loadFailed")}
            </p>
            {sells && (
              <button
                type="button"
                className={cx(EMPTY_TINT, "mt-4")}
                onClick={() => {
                  void refreshMe();
                  void loadBillingConfig();
                }}
              >
                {t("app.errors.tryAgain")}
              </button>
            )}
          </>
        ) : sells ? (
          <PlanSkeleton />
        ) : (
          <div className="skeleton h-48 rounded-2xl" />
        )
      ) : plans ? (
        <AccountPlan me={me} />
      ) : (
        <AccessCard me={me} />
      )}

      {(me ? !isOwner(me) : status === "error") && <DeleteAccount shell={shell} />}
    </>
  );

  // In the app shell (reached from Einstellungen): its screen, the menu
  // is the way back.
  if (shell) {
    return (
      <AppPage width="2xl">
        <PageTitle bar={title}>{title}</PageTitle>
        <div className="min-[960px]:mt-2">{content}</div>
      </AppPage>
    );
  }
  return (
    <main className="relative flex min-h-screen flex-col" style={{ color: "var(--text-strong)" }}>
      <SubpageHeader homeHref="/app" title={title} />

      <div className="phase-fade relative z-10 mx-auto w-full max-w-2xl flex-1 px-5 py-10">
        <h1 className="mb-1 text-3xl font-bold tracking-tight">{title}</h1>
        {content}
      </div>
    </main>
  );
}
