/** What both forms are made of besides ./CancelFields: the form with its
 *  button, something that is only said, who declares it, and what went wrong
 *  when the button was pressed. */
import { useRef, type ComponentProps, type KeyboardEvent, type ReactNode } from "react";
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

/** The form around a declaration. It goes by its button (`go`: the law gives
 *  the words and wants no others on it) and by nothing else: the return key,
 *  on a phone the way to be done with a field, must not end a contract. */
export function DeclarationForm({
  go,
  busy,
  onDeclare,
  children,
  ...form
}: Pick<ComponentProps<"form">, "onInput" | "children"> & {
  go: string;
  busy: boolean;
  onDeclare: (form: HTMLFormElement) => void;
  "data-testid": string;
}) {
  const ref = useRef<HTMLFormElement>(null);
  return (
    <form
      ref={ref}
      className={s.fields}
      noValidate
      aria-busy={busy}
      onSubmit={(e) => e.preventDefault()}
      onKeyDown={putAway}
      {...form}
    >
      {children}
      <BusyButton type="button" size="lg" busy={busy} className={s.go} onClick={() => ref.current && onDeclare(ref.current)}>
        {go}
      </BusyButton>
    </form>
  );
}

/** The return key: a phone's keyboard goes. (Not while it picks a word of an
 *  input method.) */
function putAway(e: KeyboardEvent) {
  const { target } = e;
  if (e.key !== "Enter" || e.nativeEvent.isComposing || !(target instanceof HTMLInputElement)) return;
  e.preventDefault();
  if (target.type !== "radio" && window.matchMedia("(pointer: coarse)").matches) target.blur();
}

/** Something the form says and nobody types; `under`: what it comes to. */
export function Fixed({ label, under, children }: { label: string; under?: string; children: ReactNode }) {
  return (
    <div>
      <span className={FIELD_LABEL}>{label}</span>
      <p className={s.fixed}>{children}</p>
      {under && <p className={s.fixedUnder}>{under}</p>}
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
          enterKeyHint="done"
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
        enterKeyHint="done"
        autoCapitalize="none"
        spellCheck={false}
        defaultValue={who.email}
        error={wrong.email}
      />
    </>
  );
}

/** Not sent: how else to declare it, too (an e-mail counts as well). */
export function NotSent({ why }: { why: unknown }) {
  const { say } = useSay();
  return (
    <ClickFailed data-testid="form-failed">
      <WriteTo>{say(refusedWith(why, "too_many_requests") ? "tooMany" : "failed")}</WriteTo>
    </ClickFailed>
  );
}
