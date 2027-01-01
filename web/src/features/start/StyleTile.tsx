"use client";
/**
 * One caption style on "Untertitel wählen" (D8): "Hallo zusammen" in the
 * style on a dark stage, drawn by the real caption engine and spoken once
 * it is picked (captions-ui/useCaptionTile, shared with the editor's
 * Style tab). A soft light runs over the stage while its fonts load. A
 * style that can't write the UI language's script shows the English
 * sample.
 */
import { memo, useId, useMemo } from "react";
import { sampleWords } from "@/features/captions-ui/snapshot";
import { useCaptionTile } from "@/features/captions-ui/useCaptionTile";
import { loadEngine } from "@/features/landing/captions/engine";
import { translate, useLang, useT } from "@/i18n";
import type { MessageKey } from "@/i18n/messages/en";
import { DOC_VERSION } from "@/lib/captions/presetIds";
import { presetSupport } from "@/lib/captions/scripts";
import type { PresetId } from "@/lib/captions/types";
import type { StyleChoice } from "./choices";
import { useStartActions } from "./pendingStart";
import s from "./start.module.css";

type TileProps = {
  presetId: PresetId;
  /** What the tile draws and a tap picks ("Dein Standard" with its look). */
  look: StyleChoice;
  selected: boolean;
  /** The group's one Tab stop (roving tabindex). */
  tabbable: boolean;
  tag: MessageKey | undefined;
  /** POST /jobs is out: the choice can't change any more. */
  locked: boolean;
};

export const StyleTile = memo(function StyleTile({ presetId, look, selected, tabbable, tag, locked }: TileProps) {
  const t = useT();
  const lang = useLang();
  const { setChoices } = useStartActions();
  const tagId = useId();
  const own = presetSupport(presetId, lang, DOC_VERSION).level !== "unavailable";
  const sample = own ? t("app.start.styleSample") : translate("en", "app.start.styleSample");
  const words = useMemo(() => sampleWords(sample.split(" ")), [sample]);
  const { canvas, state, play, hover } = useCaptionTile({
    load: loadEngine,
    selected,
    presetId,
    overrides: look.overrides,
    words,
    lang: own ? lang : "en",
    // the upload makes a new doc: its rules
    docVersion: DOC_VERSION,
  });

  return (
    <button
      type="button"
      role="radio"
      aria-checked={selected}
      aria-disabled={locked || undefined}
      aria-describedby={tag ? tagId : undefined}
      tabIndex={tabbable ? 0 : -1}
      className={s.tile}
      data-testid={`start-style-${presetId}`}
      data-style={presetId}
      data-state={state}
      onClick={() => {
        if (selected) play();
        else if (!locked) setChoices((c) => ({ ...c, style: look }));
      }}
      {...hover}
    >
      <span className={s.band} aria-hidden>
        <canvas ref={canvas} />
        {state === "loading" && <span className={s.shimmer} />}
      </span>
      <span className={s.tname}>{t(`editor.style.preset.${presetId}` as MessageKey)}</span>
      {tag && (
        <span id={tagId} className={s.tag} aria-hidden data-testid="start-style-tag">
          {t(tag)}
        </span>
      )}
    </button>
  );
});
