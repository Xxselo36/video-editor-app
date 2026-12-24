import { useId, type ComponentPropsWithRef, type ReactNode } from "react";
import { cx } from "./cx";
import { described, FIELD_LABEL, fieldFrame } from "./field";
import { FieldError } from "./FieldError";

/** A text of several lines, with its label and what is wrong, as ./TextField. */
export function TextArea({
  label,
  error,
  ...area
}: Omit<ComponentPropsWithRef<"textarea">, "id" | "className" | "aria-invalid" | "aria-describedby"> & {
  label: ReactNode;
  error?: ReactNode;
}) {
  const id = useId();
  return (
    <div>
      <label htmlFor={id} className={FIELD_LABEL}>
        {label}
      </label>
      <textarea
        id={id}
        rows={3}
        {...described(id, error)}
        className={cx(fieldFrame(Boolean(error)), "mt-2 block min-h-[72px] w-full resize-y px-3.5 py-2.5 text-base/[1.4]")}
        {...area}
      />
      {error && (
        <FieldError id={`${id}-error`} role="alert" className="mt-2">
          {error}
        </FieldError>
      )}
    </div>
  );
}
