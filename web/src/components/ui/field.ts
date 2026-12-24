import { cx } from "./cx";

/**
 * What the fields of the app's forms share (./TextField, TextArea, Select,
 * Choices): a label above, the browser's own control in one frame, below it
 * what is wrong with it (./FieldError). 44 px tall, their text 16 px (an
 * iPhone zooms the page into smaller ones), their edge 3:1 against a card; a
 * page that is a form and nothing else makes both stronger, by --field-height
 * and --field-edge.
 */
export const FIELD_LABEL = "block p-0 text-[13px]/[1.35] font-semibold text-[var(--text-strong)]";

const EDGE = "border-[var(--field-edge,color-mix(in_srgb,var(--border-strong)_60%,var(--text-faint)))]";

export const fieldFrame = (wrong: boolean): string =>
  cx(
    "rounded-xl border bg-[var(--surface-0)] text-[var(--text-strong)]",
    "focus-visible:outline-2 focus-visible:outline-offset-1 focus-visible:outline-[var(--brand-hover)] disabled:opacity-60",
    wrong ? "border-[var(--danger)]" : EDGE,
  );

/** What ties a control to the error below it (`id`-error) and its hint. */
export const described = (id: string, error: unknown, hint?: unknown) => ({
  "aria-invalid": Boolean(error) || undefined,
  "aria-describedby": cx(Boolean(error) && `${id}-error`, Boolean(hint) && `${id}-hint`) || undefined,
});

/** The first control of a form that is wrong takes the focus. (A choice is
 *  wrong as a whole: ./Choices marks where it begins.) false: there is none
 *  to be seen. */
export function focusWrong(form: HTMLElement | null): boolean {
  const control = form?.querySelector<HTMLElement>(":is(input, select, textarea):is([aria-invalid], [data-wrong])");
  control?.focus();
  return Boolean(control) && control === document.activeElement;
}
