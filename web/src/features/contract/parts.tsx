/** What both forms are made of besides ./CancelFields: something that is only
 *  said, who declares it, the button, and what went wrong when it was
 *  pressed. */
import type { ReactNode } from "react";
import { ClickFailed } from "@/components/billing/Message";
import { WriteTo } from "@/components/billing/WriteTo";
import { BusyButton } from "@/components/ui/BusyButton";
import { FIELD_LABEL } from "@/components/ui/field";
import { TextField } from "@/components/ui/TextField";
import { refusedWith } from "@/lib/selling/ask";
import { NAME_MAX } from "@/lib/selling/forms";
import { useSay } from "./messages";
import type { Who } from "./useWho";
import s from "./contract.module.css";

/** Something the form says and nobody types. */
export function Fixed({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div>
      <span className={FIELD_LABEL}>{label}</span>
      <p className={s.fixed}>{children}</p>
    </div>
  );
}

export function WhoFields({ who, wrong, emailLabel }: { who: Who; wrong: { name?: string; email?: string }; emailLabel: string }) {
  const { say } = useSay();
  return (
    <>
      {who.nameless ? (
        <p className={s.signedIn}>{say("signedInAs", { email: who.email })}</p>
      ) : (
        <TextField
          label={say("name")}
          name="name"
          autoComplete="name"
          spellCheck={false}
          maxLength={NAME_MAX}
          defaultValue={who.name}
          error={wrong.name}
        />
      )}
      <TextField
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

/** The law gives its words and wants no others on it. */
export const Declare = ({ busy, children }: { busy: boolean; children: ReactNode }) => (
  <BusyButton type="submit" size="lg" busy={busy} className={s.go}>
    {children}
  </BusyButton>
);

/** Not sent: how else to declare it, too (an e-mail counts as well). */
export function NotSent({ why }: { why: unknown }) {
  const { say } = useSay();
  return (
    <ClickFailed data-testid="form-failed">
      <WriteTo>{say(refusedWith(why, "too_many_requests") ? "tooMany" : "failed")}</WriteTo>
    </ClickFailed>
  );
}
