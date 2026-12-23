"use client";
/**
 * The two ways out of a contract, one click away wherever there is a legal
 * footer: "Verträge hier kündigen" (§ 312k BGB) and "Vertrag widerrufen"
 * (§ 356a BGB, which wants it to stand out: a button with an edge, not one
 * more link beside the imprint). Who sees them: lib/selling/waysOut; while
 * nothing is sold, nobody. Their labels are there in German and English, as
 * the forms behind them (features/contract/entry), and a link holds its
 * label and nothing else.
 */
import Link from "next/link";
import { formLang, WAYS_OUT } from "@/features/contract/entry";
import { useLang, useRouteLang } from "@/i18n";
import { BILLING_COPY, useAuthState, useBillingConfig, useBillingLoadFailed, useMe } from "@/lib/account";
import { CANCEL_PATH, WITHDRAW_PATH } from "@/lib/paths";
import { useWaysOut, type WaysOut } from "@/lib/selling/waysOut";
import { PRESS } from "@/components/ui/Button";
import { cx } from "@/components/ui/cx";

const CONTROL =
  "touch-manipulation select-none [-webkit-touch-callout:none] focus-visible:outline-2 focus-visible:outline-offset-3 focus-visible:outline-[var(--brand-hover)]";
const BUTTON =
  "items-center justify-center gap-2 rounded-xl border border-[var(--brand)] bg-[color-mix(in_srgb,var(--brand)_16%,var(--surface-1))] font-semibold whitespace-nowrap text-[var(--text-strong)] hover:bg-[color-mix(in_srgb,var(--brand)_24%,var(--surface-1))]";
const SIZE = {
  /** In a line of links. */
  md: "inline-flex min-h-11 px-[18px] text-sm",
  /** A row of its own: as wide as the cards around it on phones. */
  row: "flex min-h-13 w-full px-[18px] text-[15px] min-[960px]:inline-flex min-[960px]:min-h-11 min-[960px]:w-auto min-[960px]:self-start",
} as const;
const LINK =
  "inline-flex min-h-11 items-center rounded-sm text-sm font-medium text-[var(--text-body)] underline decoration-[color-mix(in_srgb,currentColor_45%,transparent)] underline-offset-3 hover:text-[var(--text-strong)]";

/** A form's address from here: a page whose own address fixes its language
 *  (/de) hands it on, or the form would go by the browser's. */
function useFormHref(path: string): string {
  const route = useRouteLang();
  return route ? `${path}?lang=${formLang(route)}` : path;
}

/** "Vertrag widerrufen", the button: the same one everywhere. */
export function WithdrawButton({ size = "md" }: { size?: keyof typeof SIZE }) {
  const lang = formLang(useLang());
  return (
    <Link href={useFormHref(WITHDRAW_PATH)} prefetch={false} lang={lang} className={cx(SIZE[size], BUTTON, PRESS, CONTROL)}>
      {/* lucide "undo-2", inline: the footer is on every page, and
          lucide-react would weigh on each one's first load. */}
      <svg
        aria-hidden
        width={17}
        height={17}
        viewBox="0 0 24 24"
        fill="none"
        stroke="currentColor"
        strokeWidth={2}
        strokeLinecap="round"
        strokeLinejoin="round"
        className="shrink-0 text-[var(--brand-hover)]"
      >
        <path d="M9 14 4 9l5-5" />
        <path d="M4 9h10.5a5.5 5.5 0 0 1 5.5 5.5a5.5 5.5 0 0 1-5.5 5.5H11" />
      </svg>
      {WAYS_OUT[lang].withdraw}
    </Link>
  );
}

function WayOutLink({ way }: { way: "cancel" | "withdraw" }) {
  const lang = formLang(useLang());
  return (
    <Link
      href={useFormHref(way === "cancel" ? CANCEL_PATH : WITHDRAW_PATH)}
      prefetch={false}
      lang={lang}
      className={cx(LINK, CONTROL)}
    >
      {WAYS_OUT[lang][way]}
    </Link>
  );
}

/** What a footer shows of them: "wait" keeps their place, null: none. */
export type FooterWays = WaysOut | "wait" | null;

/** The answer takes a moment (is anything sold, who is signed in, have they
 *  ordered). A build that sells keeps the place meanwhile, so that nothing
 *  jumps when they come; any other says nothing. */
export function useFooterWays(): FooterWays {
  const ways = useWaysOut();
  const config = useBillingConfig();
  const failed = useBillingLoadFailed();
  const auth = useAuthState();
  const { me, status } = useMe();
  if (ways.cancel) return ways;
  if (!BILLING_COPY || failed || config?.enabled === false) return null;
  const answered = config && (auth.signedIn ? me !== null || status === "error" : auth.loaded || auth.failed);
  return answered ? null : "wait";
}

/** Both of them in a footer, the button above the link; `className` lays
 *  them beside each other where there is room (flex-row, min-h-11: the
 *  place that is kept for them is as high then). */
export function ContractLinks({ ways, className }: { ways: Exclude<FooterWays, null>; className?: string }) {
  if (ways === "wait") return <div aria-hidden className={cx("min-h-24", className)} />;
  return (
    <div className={cx("flex flex-col-reverse items-center gap-x-5 gap-y-2", className)} data-testid="contract-links">
      <WayOutLink way="cancel" />
      {ways.withdraw === "button" ? <WithdrawButton /> : <WayOutLink way="withdraw" />}
    </div>
  );
}

/** The same in a footer of its own making (the landing's). */
export function FooterContractLinks({ className }: { className?: string }) {
  const ways = useFooterWays();
  return ways && <ContractLinks ways={ways} className={className} />;
}
