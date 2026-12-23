/** What both forms end with: who declares it, the button, and what went
 *  wrong when it was pressed. */
import type { ReactNode } from "react";
import { CircleAlert, LoaderCircle } from "lucide-react";
import { Button } from "@/components/ui/Button";
import { Icon } from "@/components/ui/Icon";
import { useBillingConfig } from "@/lib/account";
import { OPERATOR, mailto } from "@/lib/legal";
import { NAME_MAX } from "@/lib/selling/forms";
import { TextInput } from "./fields";
import { useSay } from "./messages";
import type { Wrong } from "./useDeclaration";
import type { Who } from "./useWho";
import s from "./contract.module.css";

export function WhoFields({ who, wrong, emailLabel }: { who: Who; wrong: Wrong; emailLabel: string }) {
  const { say } = useSay();
  return (
    <>
      {who.nameless ? (
        <p className={s.signedIn}>{say("signedInAs", { email: who.email })}</p>
      ) : (
        <TextInput
          label={say("name")}
          name="name"
          autoComplete="name"
          spellCheck={false}
          maxLength={NAME_MAX}
          defaultValue={who.name}
          error={wrong.name}
        />
      )}
      <TextInput
        label={emailLabel}
        name="email"
        type="email"
        autoComplete="email"
        autoCapitalize="none"
        spellCheck={false}
        defaultValue={who.email}
        error={wrong.email}
      />
    </>
  );
}

/** The law gives its words and wants no others on it: while it works a ring
 *  turns beside them. */
export function Declare({ busy, children }: { busy: boolean; children: ReactNode }) {
  return (
    <Button type="submit" size="lg" className={s.go} aria-disabled={busy || undefined}>
      {busy && <Icon icon={LoaderCircle} size={18} className={s.spin} />}
      {children}
    </Button>
  );
}

/** Not sent: how else to declare it, too (an e-mail counts as well). */
export function NotSent({ why }: { why: "failed" | "tooMany" }) {
  const { say } = useSay();
  const address = useBillingConfig()?.operator?.email ?? OPERATOR.email;
  const [before, after] = say(why).split("{email}");
  return (
    <p role="alert" className={s.failed} data-testid="form-failed">
      <Icon icon={CircleAlert} size={16} />
      <span>
        {before}
        <a href={mailto(address)}>{address}</a>
        {after}
      </span>
    </p>
  );
}
