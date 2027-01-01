"use client";
/**
 * "Style" (UX7 placeholder): the names of the 12 shipped caption styles,
 * the job's style marked. Only the shipped twelve: this panel serves v1
 * docs (and the moment before the doc loads), whose exports cannot draw
 * the catalogue v2 looks. What each looks like, live switching, the
 * recommended row and "Customize" come with UT5 (features/captions-ui
 * StylePanel) into this tab.
 */
import { useLang, useT } from "@/i18n";
import { migratePresetId } from "@/lib/captions/migrate";
import { presetName } from "@/lib/captions/presetNames";
import { SHIPPED_PRESETS } from "@/lib/captions/presetIds";
import s from "../editor.module.css";

export function StylePanel({ captionPreset }: { captionPreset: string }) {
  const t = useT();
  const lang = useLang();
  const current = migratePresetId(captionPreset).presetId;
  return (
    <div className={`${s.scroll} ${s.styleScroll}`} data-testid="ed-style">
      <div className={s.label}>{t("editor.style.heading")}</div>
      <ul className={s.tiles}>
        {SHIPPED_PRESETS.map((id) => (
          <li key={id} className={s.tile} aria-current={id === current ? "true" : undefined} data-testid={`ed-tile-${id}`}>
            <span className={s.tileImg}>
              <span className={s.tileRing} />
            </span>
            <span className={s.tileName}>{presetName(id, lang).name}</span>
          </li>
        ))}
      </ul>
      <p className={s.note}>{t("editor.style.note")}</p>
    </div>
  );
}
