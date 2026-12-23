import { useId, type ReactNode } from "react";
import { cx } from "./cx";
import { FIELD_LABEL } from "./field";
import { FieldError } from "./FieldError";
import s from "./choices.module.css";

/**
 * One of several, below each other; `under` says what a choice means or comes
 * to. The whole line is the target. It is named by its `label`; where the
 * text above it asks already, by that (`aria-labelledby`) or without a word on
 * the page (`aria-label`). With `value` it shows what the page decides,
 * without it the form keeps what is picked (`name`, `defaultValue`).
 */
export function Choices<T extends string>({
  label,
  name,
  options,
  value,
  defaultValue,
  onChange,
  error,
  className,
  ...called
}: {
  label?: ReactNode;
  "aria-labelledby"?: string;
  "aria-label"?: string;
  /** Its own when nobody reads the form. */
  name?: string;
  options: readonly { value: T; text: ReactNode; under?: ReactNode }[];
  value?: T;
  defaultValue?: T;
  onChange?: (value: T) => void;
  error?: ReactNode;
  className?: string;
}) {
  const id = useId();
  return (
    <fieldset
      role="radiogroup"
      {...called}
      aria-invalid={error ? true : undefined}
      aria-describedby={error ? `${id}-error` : undefined}
      className={cx("m-0 min-w-0 border-0 p-0", className)}
    >
      {/* (Floated: in a flex column Safari counts a legend twice until the
          form is touched, and everything below it jumps.) */}
      {label && <legend className={cx(FIELD_LABEL, "float-left mb-2 w-full")}>{label}</legend>}
      <div className={cx(s.choices, "clear-both")} data-wrong={error ? "" : undefined}>
        {options.map((o, i) => (
          <label key={o.value} className={s.choice} data-tall={o.under ? "" : undefined}>
            <input
              type="radio"
              name={name ?? id}
              value={o.value}
              checked={value === undefined ? undefined : o.value === value}
              defaultChecked={value === undefined && defaultValue !== undefined ? o.value === defaultValue : undefined}
              onChange={onChange && (() => onChange(o.value))}
              data-wrong={error && i === 0 ? "" : undefined}
            />
            <span>
              {o.under ? <b>{o.text}</b> : o.text}
              {o.under && <small>{o.under}</small>}
            </span>
          </label>
        ))}
      </div>
      {error && (
        <FieldError id={`${id}-error`} role="alert" className="mt-2">
          {error}
        </FieldError>
      )}
    </fieldset>
  );
}
