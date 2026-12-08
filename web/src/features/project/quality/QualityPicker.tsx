"use client";
/**
 * "Qualität: 720p | 1080p | 4K" before an export (the Vorschau's
 * Exportieren and the editor's export sheet): one radio per quality the
 * job offers (quality.ts; up to the video's own). Nothing when there is
 * nothing to choose (one quality, or a server without the choice). The
 * arrows move the choice, as in any radio group.
 */
import { useId, type KeyboardEvent } from "react";
import { cx } from "@/components/ui/cx";
import { useT } from "@/i18n";
import { qualityLabel, type Quality } from "./quality";
import s from "./quality.module.css";

export function QualityPicker({
  offered,
  value,
  onChange,
  disabled,
  hideLabel,
  className,
}: {
  offered: Quality[];
  value: Quality | null;
  onChange: (q: Quality) => void;
  disabled?: boolean;
  /** "Qualität" for screen readers only (beside Exportieren, where
   *  "720p · 1080p" says it). */
  hideLabel?: boolean;
  className?: string;
}) {
  const t = useT();
  const id = useId();
  if (offered.length < 2 || !value) return null;
  const optionId = (q: Quality) => `${id}-q${q}`;
  const onKey = (e: KeyboardEvent<HTMLDivElement>) => {
    const d = { ArrowRight: 1, ArrowDown: 1, ArrowLeft: -1, ArrowUp: -1 }[e.key];
    if (!d || disabled) return;
    e.preventDefault();
    const i = offered.indexOf(value);
    const to = offered[(i + d + offered.length) % offered.length];
    document.getElementById(optionId(to))?.focus();
    onChange(to);
  };
  return (
    <div className={cx(s.quality, className)} data-testid="export-quality">
      <span id={`${id}-label`} className={hideLabel ? "sr-only" : s.label}>
        {t("app.export.quality")}
      </span>
      <div role="radiogroup" aria-labelledby={`${id}-label`} className={s.options} onKeyDown={onKey}>
        {offered.map((q) => {
          const on = q === value;
          return (
            <button
              key={q}
              id={optionId(q)}
              type="button"
              role="radio"
              aria-checked={on}
              aria-disabled={disabled || undefined}
              tabIndex={on ? 0 : -1}
              className={s.option}
              onClick={disabled ? undefined : () => onChange(q)}
              data-testid={`export-quality-${q}`}
              translate="no"
            >
              {t(qualityLabel(q))}
            </button>
          );
        })}
      </div>
    </div>
  );
}
