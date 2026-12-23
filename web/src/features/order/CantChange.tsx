"use client";
/**
 * Why the plan can't be changed now: on the page of a change, and where a plan
 * is picked for it. What the customer can do about it is done in Stripe's
 * portal; the rest passes by itself.
 */
import Link from "next/link";
import { ArrowLeftRight } from "lucide-react";
import { ActionButton, actionClass, ClickFailed, Message, OTHER, Say } from "@/components/billing/Message";
import { usePortal } from "@/components/billing/usePortal";
import { translate } from "@/i18n";
import { useMe } from "@/lib/account";
import { ACCOUNT_PATH } from "@/lib/paths";
import { contractUntil } from "@/lib/selling/format";
import type { Blocked } from "@/lib/selling/types";
import { useSay } from "./messages";

export function CantChange({ reason }: { reason: Blocked }) {
  const { say, lang } = useSay();
  const contract = useMe().me?.contract;
  const portal = usePortal();
  // Nobody has cancelled: there is nothing to take back in the portal.
  if (reason === "ending" && contract?.withdrawal?.ends) {
    return (
      <Message icon={ArrowLeftRight} tone="calm" title={say("blocked.title")} lang={lang}>
        <Say>{say("withdrawn")}</Say>
        <ToAccount />
      </Message>
    );
  }
  // When it ends, or from when on it goes again: two of the sentences name it.
  // Without it (GET /me couldn't be read) the title has to do.
  const date = contractUntil(reason === "ending" ? contract?.ends_at : contract?.next_payment_at, lang, (key, vars) =>
    translate(lang, key, vars),
  );
  const whole = date || (reason !== "ending" && reason !== "credited");

  return (
    <Message icon={ArrowLeftRight} tone="calm" title={say("blocked.title")} lang={lang}>
      {whole && <Say>{say(`blocked.${reason}`, { date })}</Say>}
      {reason === "ending" || reason === "unpaid" ? (
        <>
          {/* (The account's words, in the language of the sentence that names
              the button.) */}
          <ActionButton variant="tint" busy={portal.busy} onClick={portal.open}>
            {translate(lang, "app.account.manage")}
          </ActionButton>
          {portal.failed && <ClickFailed lang={lang}>{translate(lang, "app.account.portalFailed")}</ClickFailed>}
          <Link href={ACCOUNT_PATH} className={OTHER}>
            {say("toAccount")}
          </Link>
        </>
      ) : (
        <ToAccount />
      )}
    </Message>
  );
}

export function ToAccount() {
  const { say } = useSay();
  return (
    <Link href={ACCOUNT_PATH} className={actionClass("tint")}>
      {say("toAccount")}
    </Link>
  );
}
