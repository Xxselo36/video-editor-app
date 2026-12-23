import { useId, type ComponentPropsWithRef, type ReactNode } from "react";
import { ChevronDown } from "lucide-react";
import { cx } from "./cx";
import { FIELD_LABEL, fieldFrame } from "./field";
import { Icon } from "./Icon";

/** One of a few, in the browser's own list: it works on every phone. Its
 *  label above it, as ./TextField. */
export function Select({
  label,
  children,
  ...select
}: Omit<ComponentPropsWithRef<"select">, "id" | "className"> & { label: ReactNode }) {
  const id = useId();
  return (
    <div>
      <label htmlFor={id} className={FIELD_LABEL}>
        {label}
      </label>
      <span className="relative mt-2 block">
        <select
          id={id}
          className={cx(
            fieldFrame(false),
            "h-[var(--field-height,2.75rem)] w-full cursor-pointer appearance-none pr-10 pl-3.5 text-base",
          )}
          {...select}
        >
          {children}
        </select>
        <span className="pointer-events-none absolute inset-y-0 right-3.5 grid place-items-center text-[var(--text-muted)]">
          <Icon icon={ChevronDown} size={18} />
        </span>
      </span>
    </div>
  );
}
