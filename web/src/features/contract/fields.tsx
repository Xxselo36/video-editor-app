/**
 * The fields of both forms: a label above, the browser's own control (its
 * select and its date picker work on every phone), below it what is wrong.
 * They keep what is typed themselves (defaultValue, read from the form when
 * it is sent). `data-wrong` marks the control that takes the focus.
 */
import { useId, type ComponentProps, type ReactNode } from "react";
import { ChevronDown, CircleAlert } from "lucide-react";
import { Icon } from "@/components/ui/Icon";
import s from "./contract.module.css";

type FieldProps = { label: string; error?: string | null; hidden?: boolean };

function Wrong({ id, children }: { id: string; children: ReactNode }) {
  return (
    <p id={id} className={s.wrong}>
      <Icon icon={CircleAlert} size={15} />
      <span>{children}</span>
    </p>
  );
}

/** What ties a control to its error. */
const wrongProps = (id: string, error?: string | null) =>
  error ? { "aria-invalid": true, "aria-describedby": `${id}-wrong`, "data-wrong": "" } : {};

function Field({ id, label, error, hidden, children }: FieldProps & { id: string; children: ReactNode }) {
  return (
    <div className={s.field} hidden={hidden}>
      <label htmlFor={id} className={s.label}>
        {label}
      </label>
      {children}
      {error && <Wrong id={`${id}-wrong`}>{error}</Wrong>}
    </div>
  );
}

export function TextInput({ label, error, hidden, ...input }: FieldProps & ComponentProps<"input">) {
  const id = useId();
  return (
    <Field id={id} label={label} error={error} hidden={hidden}>
      <input id={id} className={s.input} {...wrongProps(id, error)} {...input} />
    </Field>
  );
}

export function TextArea({ label, error, hidden, ...area }: FieldProps & ComponentProps<"textarea">) {
  const id = useId();
  return (
    <Field id={id} label={label} error={error} hidden={hidden}>
      <textarea id={id} className={s.input} rows={2} {...wrongProps(id, error)} {...area} />
    </Field>
  );
}

export function Select({ label, error, hidden, ...select }: FieldProps & ComponentProps<"select">) {
  const id = useId();
  return (
    <Field id={id} label={label} error={error} hidden={hidden}>
      <span className={s.select}>
        <select id={id} className={s.input} {...wrongProps(id, error)} {...select} />
        <ChevronDown aria-hidden />
      </span>
    </Field>
  );
}

/** Something the form says and nobody types. */
export function Fixed({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className={s.field}>
      <span className={s.label}>{label}</span>
      <p className={s.fixed}>{children}</p>
    </div>
  );
}

/** One of several; `text` says what a choice means. Named by its own label,
 *  or by what already stands above it (`labelledBy`). */
export function Choices({
  label,
  labelledBy,
  name,
  options,
  error,
  ...radio
}: {
  label?: string;
  labelledBy?: string;
  name: string;
  options: { value: string; label: string; text?: string }[];
  error?: string | null;
} & Pick<ComponentProps<"input">, "defaultValue" | "onChange">) {
  const id = useId();
  return (
    <fieldset
      className={s.field}
      role="radiogroup"
      aria-labelledby={labelledBy}
      aria-invalid={error ? true : undefined}
      aria-describedby={error ? `${id}-wrong` : undefined}
    >
      {label && <legend className={s.label}>{label}</legend>}
      <div className={s.choices} data-wrong={error ? "" : undefined}>
        {options.map((o, i) => (
          <label key={o.value} className={s.choice} data-tall={o.text ? "" : undefined}>
            <input
              type="radio"
              name={name}
              value={o.value}
              defaultChecked={o.value === radio.defaultValue}
              onChange={radio.onChange}
              data-wrong={error && i === 0 ? "" : undefined}
            />
            <span>
              {o.text ? <b>{o.label}</b> : o.label}
              {o.text && <small>{o.text}</small>}
            </span>
          </label>
        ))}
      </div>
      {error && <Wrong id={`${id}-wrong`}>{error}</Wrong>}
    </fieldset>
  );
}
