"use client";
/**
 * What the questions and forms that open in the dashboard's cards are made
 * of: a form in place with its two buttons, one of two, one of several, a
 * longer text. (One line of text is components/ui TextField.)
 */
import { useEffect, useId, type FormEvent, type ReactNode, type Ref, type RefObject } from "react";
import { CircleAlert } from "lucide-react";
import { Button } from "@/components/ui/Button";
import { cx } from "@/components/ui/cx";
import { Icon } from "@/components/ui/Icon";
import f from "./contracts.module.css";
import { SMALL_BUTTON, useStrings } from "./parts";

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

/** What went wrong, below the buttons. */
export function Failed({ children }: { children: ReactNode }) {
  return children ? (
    <p role="alert" className={f.failed}>
      {children}
    </p>
  ) : null;
}

/** A form in the card, in the place of the line that opened it: the focus
 *  goes to its first field, and all of it comes into view. */
export function PlaceForm({
  ref,
  title,
  yes,
  busy,
  failed,
  columns,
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
  onSend: () => void;
  onCancel: () => void;
  children: ReactNode;
  testId: string;
}) {
  const id = useId();
  useEffect(() => {
    ref.current?.querySelector("input")?.focus({ preventScroll: true });
    ref.current?.scrollIntoView({ block: "nearest" });
  }, [ref]);
  const send = (e: FormEvent) => {
    e.preventDefault();
    if (!busy) onSend();
  };
  return (
    <form ref={ref} className={f.form} data-columns={columns} noValidate aria-labelledby={id} onSubmit={send} data-testid={testId}>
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
export function Segments<T extends string>({ label, value, options, onChange }: { label: string; value: T; options: readonly (readonly [T, string])[]; onChange: (value: T) => void }) {
  const name = useId();
  return (
    <fieldset className={f.fields}>
      <legend className={f.label}>{label}</legend>
      <div className={f.segments}>
        {options.map(([option, text]) => (
          <label key={option}>
            <input type="radio" name={name} value={option} checked={option === value} onChange={() => onChange(option)} />
            <span>{text}</span>
          </label>
        ))}
      </div>
    </fieldset>
  );
}

/** One of several, below each other; `silent`: the text around it asks. */
export function Choices<T extends string>({
  label,
  silent = false,
  value,
  options,
  onChange,
  className,
}: {
  label: string;
  silent?: boolean;
  value: T;
  options: readonly { value: T; text: string; under?: string }[];
  onChange: (value: T) => void;
  className?: string;
}) {
  const name = useId();
  return (
    <fieldset className={cx(f.fields, className)}>
      <legend className={silent ? "sr-only" : f.label}>{label}</legend>
      <div className={f.choices}>
        {options.map((o) => (
          <label key={o.value} className={f.choice}>
            <input type="radio" name={name} value={o.value} checked={o.value === value} onChange={() => onChange(o.value)} />
            <span>
              {o.text}
              {o.under && <small>{o.under}</small>}
            </span>
          </label>
        ))}
      </div>
    </fieldset>
  );
}

/** A text of several lines; read when it is sent, as TextField's. */
export function TextArea({ label, error, name, maxLength, onInput }: { label: string; error: string | null; name: string; maxLength: number; onInput: () => void }) {
  const id = useId();
  return (
    <div>
      <label htmlFor={id} className={f.label}>
        {label}
      </label>
      <textarea id={id} name={name} rows={3} maxLength={maxLength} className={f.area} aria-invalid={error ? true : undefined} aria-describedby={error ? `${id}-error` : undefined} onInput={onInput} />
      {error && (
        <p id={`${id}-error`} role="alert" className="mt-2 flex gap-1.5 text-[13px]/[1.45] font-medium text-[var(--danger)]">
          <Icon icon={CircleAlert} size={15} className="mt-0.5" />
          {error}
        </p>
      )}
    </div>
  );
}
