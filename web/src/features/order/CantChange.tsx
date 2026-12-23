"use client";
/**
 * Why the plan can't be changed now: on the page of a change, and where a plan
 * is picked for it. What the customer can do about it is done in Stripe's
 * portal; the rest passes by itself.
 */
import { useState } from "react";
import Link from "next/link";
import { ArrowLeftRight } from "lucide-react";
import { translate } from "@/i18n";
import type { MessageKey } from "@/i18n/messages/en";
import { openPortal, refreshMe, useMe } from "@/lib/account";
import { ACCOUNT_PATH } from "@/lib/paths";
import { contractDayShort } from "@/lib/selling/format";
import type { Blocked } from "@/lib/selling/types";
import { ActionButton, actionClass, ClickFailed, Message, OTHER, Say } from "./Message";
import { useSay } from "./messages";
import { useCameBack } from "./useCameBack";

export function CantChange({ reason }: { reason: Blocked }) {
  const { say, lang } = useSay();
  const contract = useMe().me?.contract;
  const [busy, setBusy] = useState(false);
  const [said, setSaid] = useState<string | null>(null);
  // Back from the portal, where it may have been put right.
  useCameBack(() => {
    setBusy(false);
    void refreshMe();
  });
  const portal = reason === "ending" || reason === "unpaid";
  // The day two of the sentences name: the last one, or the next payment's.
  // Without it (GET /me couldn't be read) the title has to do.
  const date = contractDayShort(reason === "ending" ? contract?.ends_at : contract?.next_payment_at, lang);
  const whole = date || (reason !== "ending" && reason !== "credited");
  // (Account words, in the language of the sentence that names the button.)
  const t = (key: MessageKey) => translate(lang, key);

  const manage = async () => {
    setBusy(true);
    setSaid(null);
    try {
      await openPortal();
    } catch {
      setBusy(false);
      setSaid(t("app.account.portalFailed"));
    }
  };

  return (
    <Message icon={ArrowLeftRight} tone="calm" title={say("blocked.title")} lang={lang}>
      {whole && <Say>{say(`blocked.${reason}`, { date })}</Say>}
      {portal ? (
        <>
          <ActionButton variant="tint" busy={busy} onClick={() => void manage()}>
            {t("app.account.manage")}
          </ActionButton>
          <ClickFailed said={said} lang={lang} />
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
