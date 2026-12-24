import { useId, type ComponentPropsWithRef, type ReactNode } from "react";
import { cx } from "./cx";
import { described, FIELD_LABEL, fieldFrame } from "./field";
import { FieldError } from "./FieldError";

/** A day: Safari centres it, and would give it the look of a button. Chrome's
 *  has a button of its own for the calendar: the ring stays while that has
 *  the focus. */
const DAY = cx(
  "appearance-none text-left leading-[calc(var(--field-height,2.75rem)-2px)]",
  "focus-within:outline-2 focus-within:outline-offset-1 focus-within:outline-[var(--brand-hover)]",
  "[&::-webkit-calendar-picker-indicator]:cursor-pointer [&::-webkit-date-and-time-value]:m-0 [&::-webkit-date-and-time-value]:text-left",
);

/**
 * A one-line input with its label above it, and below it what is wrong
 * (`error`, an alert) and a `hint`; a screen reader reads both with the
 * input. What it has in common with the other fields: ./field. `action` is a
 * control in the input's row (the form's button): it goes under the input
 * where both don't fit.
 *
 * Every other prop is the input's, `ref` included. Prefer `defaultValue`
 * and reading the form over `value`: React mirrors `value` into the page's
 * HTML at every key.
 */
export function TextField({
  label,
  hint,
  error,
  action,
  id,
  className,
  ...input
}: Omit<ComponentPropsWithRef<"input">, "aria-invalid" | "aria-describedby"> & {
  label: ReactNode;
  hint?: ReactNode;
  error?: ReactNode;
  action?: ReactNode;
  /** Layout of the whole field (width, margins). */
  className?: string;
}) {
  const own = useId();
  const field = id ?? own;
  return (
    <div className={className}>
      <label htmlFor={field} className={FIELD_LABEL}>
        {label}
      </label>
      <div className="mt-2 flex flex-wrap gap-2">
        <input
          id={field}
          {...described(field, error, hint)}
          className={cx(
            fieldFrame(Boolean(error)),
            "h-[var(--field-height,2.75rem)] min-w-0 grow-[999] basis-44 px-3.5 text-base placeholder:text-[var(--text-muted)]",
            input.type === "date" && DAY,
          )}
          {...input}
        />
        {action && <div className="grow *:w-full">{action}</div>}
      </div>
      {error && (
        <FieldError id={`${field}-error`} role="alert" className="mt-2">
          {error}
        </FieldError>
      )}
      {hint && (
        <p id={`${field}-hint`} className="mt-2 text-[13px]/[1.45] text-pretty text-[var(--text-muted)]">
          {hint}
        </p>
      )}
    </div>
  );
}
