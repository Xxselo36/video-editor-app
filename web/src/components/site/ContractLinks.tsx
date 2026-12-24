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
import type { ComponentProps, MouseEvent } from "react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { WAYS_OUT } from "@/features/contract/entry";
import { useRouteLang } from "@/i18n";
import { BILLING_COPY, useAuthState, useBillingConfig, useBillingLoadFailed, useMe } from "@/lib/account";
import { deEn, useDeEn } from "@/lib/i18n/deEn";
import { CANCEL_PATH, WITHDRAW_PATH } from "@/lib/paths";
import { useWaysOut, type WaysOut } from "@/lib/selling/waysOut";
import { cx } from "@/components/ui/cx";
import s from "./ContractLinks.module.css";

/** To a form. A page whose own address fixes its language (/de) hands it on,
 *  or the form would go by the browser's; and from a form's receipt to the
 *  same form (also from the page below it that takes one change back) the
 *  page is loaded anew: within the app the receipt would stay. */
function FormLink({ path, ...link }: { path: string } & Omit<ComponentProps<"a">, "href">) {
  const route = useRouteLang();
  const here = usePathname();
  const href = route ? `${path}?lang=${deEn(route)}` : path;
  return here === path || here.startsWith(`${path}/`) ? (
    <a href={href} onClick={startOver} {...link} />
  ) : (
    <Link href={href} prefetch={false} {...link} />
  );
}

/** To the very address it stands on, a browser keeps what it has of that page:
 *  the receipt (features/contract/useDeclaration) would come again. (Not when
 *  another tab opens: this one stays as it is.) */
function startOver(e: MouseEvent<HTMLAnchorElement>) {
  const here = e.currentTarget.href === window.location.href;
  if (here && !(e.metaKey || e.ctrlKey || e.shiftKey)) window.history.replaceState(null, "");
}

/** "Vertrag widerrufen", the button: the same one everywhere. "row": not in a
 *  line of links but in a row of its own. */
export function WithdrawButton({ size }: { size?: "row" }) {
  const lang = useDeEn();
  return (
    <FormLink path={WITHDRAW_PATH} lang={lang} className={cx(s.button, size && s.row)}>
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
      >
        <path d="M9 14 4 9l5-5" />
        <path d="M4 9h10.5a5.5 5.5 0 0 1 5.5 5.5a5.5 5.5 0 0 1-5.5 5.5H11" />
      </svg>
      {WAYS_OUT[lang].withdraw}
    </FormLink>
  );
}

function WayOutLink({ way }: { way: "cancel" | "withdraw" }) {
  const lang = useDeEn();
  return (
    <FormLink path={way === "cancel" ? CANCEL_PATH : WITHDRAW_PATH} lang={lang} className={s.link}>
      {WAYS_OUT[lang][way]}
    </FormLink>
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
  if (!BILLING_COPY || config?.enabled === false) return null;
  const answered = (config || failed) && (auth.signedIn ? me !== null || status === "error" : auth.loaded || auth.failed);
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
