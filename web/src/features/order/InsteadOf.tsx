"use client";
/**
 * What stands there when nothing can be ordered or changed: why, what holds
 * meanwhile, and one way on.
 */
import Link from "next/link";
import { ArrowLeftRight, CalendarClock, CircleAlert, CirclePause } from "lucide-react";
import { ActionButton, actionClass, Message, Say } from "@/components/billing/Message";
import { WriteTo } from "@/components/billing/WriteTo";
import { translate } from "@/i18n";
import { useMe } from "@/lib/account";
import { describeError } from "@/lib/errors";
import { refusedWith } from "@/lib/selling/ask";
import { contractDay } from "@/lib/selling/format";
import { CantChange, ToAccount } from "./CantChange";
import { useSay } from "./messages";
import type { Instead } from "./refusals";

/** `change`: of a running contract, else a new order. */
export function InsteadOf({
  what,
  change,
  onRetry,
}: {
  what: Exclude<Instead, { kind: "off" | "go" }>;
  change: boolean;
  onRetry: () => void;
}) {
  const { say, lang } = useSay();
  const plan = useMe().me?.contract?.plan_name;
  switch (what.kind) {
    case "blocked":
      return <CantChange reason={what.reason} />;
    case "closed":
      return change && plan ? (
        <Message icon={ArrowLeftRight} tone="calm" title={say("blocked.title")} lang={lang}>
          <Say>{say("blocked.closed", { plan })}</Say>
          <ToAccount />
        </Message>
      ) : (
        <Message icon={CirclePause} tone="calm" title={say("closed.title")} lang={lang}>
          <Say>{say("closed.text")}</Say>
          <Link href="/pricing" className={actionClass("tint")}>
            {say("closed.button")}
          </Link>
        </Message>
      );
    case "haveOne":
      return (
        <Message icon={CirclePause} tone="calm" title={say("closed.title")} lang={lang}>
          <Say>{say("haveOne")}</Say>
          <ToAccount />
        </Message>
      );
    case "pause":
      return (
        <Message
          icon={CalendarClock}
          tone="calm"
          title={say("pause.title", { date: contractDay(what.until, lang) })}
          lang={lang}
        >
          <Say>
            <WriteTo>{say("pause.text")}</WriteTo>
          </Say>
          <ToAccount />
        </Message>
      );
    case "failed":
      return (
        <Message icon={CircleAlert} tone="bad" title={translate(lang, "common.error.title")} lang={lang}>
          <Say>
            {refusedWith(what.error, "change_failed") && plan
              ? say("changeFailed", { plan })
              : describeError(what.error, (key, vars) => translate(lang, key, vars), { lang })}
          </Say>
          <ActionButton variant="tint" onClick={onRetry}>
            {translate(lang, "app.errors.tryAgain")}
          </ActionButton>
        </Message>
      );
  }
}
