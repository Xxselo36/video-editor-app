"use client";
/**
 * What the questions and forms that open in the dashboard's cards are made
 * of besides the app's fields (components/ui): a form in place with its two
 * buttons, and one of two side by side.
 */
import { useEffect, useId, type ComponentProps, type FormEvent, type ReactNode, type Ref, type RefObject } from "react";
import { Button } from "@/components/ui/Button";
import { cx } from "@/components/ui/cx";
import { FIELD_LABEL } from "@/components/ui/field";
import { FieldError } from "@/components/ui/FieldError";
import f from "./contracts.module.css";
import { intoView, SMALL_BUTTON, useStrings } from "./parts";

/** Beside the recommended button: there, and no more. */
export const PLAIN_BUTTON = cx(SMALL_BUTTON, f.plainButton);

/** "Abbrechen", then the yes. While it is `busy` both stay and do nothing. */
export function Answer({
  yes,
  busy,
  danger = false,
  onYes,
  onCancel,
  cancelRef,
}: {
  yes: string;
  busy: boolean;
  danger?: boolean;
  /** Without it the yes sends the form around it. */
  onYes?: () => void;
  onCancel: () => void;
  cancelRef?: Ref<HTMLButtonElement>;
}) {
  const { t } = useStrings();
  return (
    <div className={cx(f.acts, f.answer)}>
      <button ref={cancelRef} type="button" className={PLAIN_BUTTON} aria-disabled={busy || undefined} onClick={() => busy || onCancel()} data-testid="admin-cancel">
        {t("c.cancel")}
      </button>
      <Button type={onYes ? "button" : "submit"} variant={danger ? "danger" : "primary"} size="sm" className={SMALL_BUTTON} aria-disabled={busy || undefined} onClick={onYes} data-testid="admin-yes">
        {busy ? t("wait") : yes}
      </Button>
    </div>
  );
}

/** What went wrong, below the buttons and in view: on a phone they can be the
 *  last thing above the tab bar. */
export const Failed = ({ children }: { children: ReactNode }) =>
  children && (
    <FieldError ref={intoView} role="alert" className={f.failed}>
      {children}
    </FieldError>
  );

/** A form in the card, in the place of the line that opened it: the focus
 *  goes to its first field, and all of it comes into view. */
export function PlaceForm({
  ref,
  title,
  yes,
  busy,
  failed,
  columns,
  onInput,
  onSend,
  onCancel,
  children,
  testId,
}: {
  ref: RefObject<HTMLFormElement | null>;
  title: string;
  yes: string;
  busy: boolean;
  failed: string | null;
  /** On a wide screen (default 3). */
  columns?: 4;
  onInput?: ComponentProps<"form">["onInput"];
  onSend: () => void;
  onCancel: () => void;
  children: ReactNode;
  testId: string;
}) {
  const id = useId();
  useEffect(() => {
    ref.current?.querySelector("input")?.focus({ preventScroll: true });
    intoView(ref.current);
  }, [ref]);
  const send = (e: FormEvent) => {
    e.preventDefault();
    if (!busy) onSend();
  };
  return (
    <form ref={ref} className={f.form} data-columns={columns} noValidate aria-labelledby={id} onInput={onInput} onSubmit={send} data-testid={testId}>
      <h3 id={id} className={f.askTitle}>
        {title}
      </h3>
      {children}
      <Answer yes={yes} busy={busy} onCancel={onCancel} />
      <Failed>{failed}</Failed>
    </form>
  );
}

/** One of two, side by side. */
export function Segments<T extends string>({
  label,
  name,
  value,
  options,
  onChange,
}: {
  label: string;
  /** Its own when nobody reads the form. */
  name?: string;
  value: T;
  options: readonly (readonly [T, string])[];
  onChange: (value: T) => void;
}) {
  const own = useId();
  return (
    <fieldset className={f.fields}>
      <legend className={FIELD_LABEL}>{label}</legend>
      <div className={f.segments}>
        {options.map(([option, text]) => (
          <label key={option}>
            <input type="radio" name={name ?? own} value={option} checked={option === value} onChange={() => onChange(option)} />
            <span>{text}</span>
          </label>
        ))}
      </div>
    </fieldset>
  );
}
