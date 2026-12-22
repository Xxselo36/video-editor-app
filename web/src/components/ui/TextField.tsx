import { useId, type ComponentPropsWithRef, type ReactNode } from "react";
import { CircleAlert } from "lucide-react";
import { cx } from "./cx";
import { Icon } from "./Icon";

/**
 * A one-line input with its label above it, and below it what is wrong
 * (`error`, an alert) and a `hint`; a screen reader reads both with the
 * input. 44 px tall, its text 16 px (an iPhone zooms the page into smaller
 * ones), its edge 3:1 against a card. `action` is a control in the input's
 * row (the form's button): it goes under the input where both don't fit.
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
  const hintId = `${field}-hint`;
  const errorId = `${field}-error`;
  const wrong = Boolean(error);
  return (
    <div className={className}>
      <label htmlFor={field} className="block text-[13px]/[1.35] font-semibold text-[var(--text-strong)]">
        {label}
      </label>
      <div className="mt-2 flex flex-wrap gap-2">
        <input
          id={field}
          aria-invalid={wrong || undefined}
          aria-describedby={cx(wrong && errorId, hint ? hintId : null) || undefined}
          className={cx(
            "h-11 min-w-0 grow-[999] basis-44 rounded-xl border bg-[var(--surface-0)] px-3.5 text-base text-[var(--text-strong)] placeholder:text-[var(--text-muted)]",
            "focus-visible:outline-2 focus-visible:outline-offset-1 focus-visible:outline-[var(--brand-hover)] disabled:opacity-60",
            wrong ? "border-[var(--danger)]" : "border-[color-mix(in_srgb,var(--border-strong)_60%,var(--text-faint))]",
          )}
          {...input}
        />
        {action && <div className="grow *:w-full">{action}</div>}
      </div>
      {wrong && (
        <p id={errorId} role="alert" className="mt-2 flex gap-1.5 text-[13px]/[1.45] font-medium text-[var(--danger)]">
          <Icon icon={CircleAlert} size={15} className="mt-0.5" />
          <span className="min-w-0 [overflow-wrap:anywhere]">{error}</span>
        </p>
      )}
      {hint && (
        <p id={hintId} className="mt-2 text-[12.5px]/[1.45] text-pretty text-[var(--text-muted)]">
          {hint}
        </p>
      )}
    </div>
  );
}
