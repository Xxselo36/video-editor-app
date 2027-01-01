"use client";
/**
 * The caption styles (D4, D8): the live presets as tiles in sections by
 * what a caption is for, like the editor's Style tab, and "Ohne
 * Untertitel" under them, one radio group. The arrow keys move along the
 * rows and pick as they go (choices.ts arrowTo), Home and End go to the
 * ends. "Dein Standard" and "Zuletzt benutzt" are chips on their tiles
 * (on the "Ohne Untertitel" row, at its end).
 */
import { CaptionsOff } from "lucide-react";
import { useMemo, useRef, type KeyboardEvent } from "react";
import { Icon } from "@/components/ui/Icon";
import { useT } from "@/i18n";
import type { MessageKey } from "@/i18n/messages/en";
import { arrowTo, tileStyle, type StyleChoice } from "./choices";
import { useStartActions, useStartView } from "./pendingStart";
import { StyleTile } from "./StyleTile";
import s from "./start.module.css";

export function StylePicker({ labelledBy }: { labelledBy: string }) {
  const t = useT();
  const { start, groups, tags, standard } = useStartView();
  const { setChoices } = useStartActions();
  const group = useRef<HTMLDivElement>(null);
  const grid = useRef<HTMLDivElement>(null);
  const selected = start.choices.style.presetId;
  // POST /jobs has the choices (read when it went out): no changes.
  const locked = start.sent || start.starting;
  // What each radio picks, in their order: "Dein Standard" with its look,
  // the rest plain.
  const looks = useMemo(
    () => new Map<string, StyleChoice>([...groups.flatMap((g) => g.tiles), "none"].map((id) => [id, tileStyle(id, standard)])),
    [groups, standard],
  );
  // The group's one Tab stop: the picked style (or the first, should it
  // not be offered).
  const stop = looks.has(selected) ? selected : [...looks.keys()][0];
  const pick = (id: string) => {
    const look = looks.get(id);
    if (look && !locked && id !== selected) setChoices((c) => ({ ...c, style: look }));
  };

  const onKeyDown = (e: KeyboardEvent<HTMLDivElement>) => {
    const radios = [...(group.current?.querySelectorAll<HTMLElement>('[role="radio"]') ?? [])];
    const i = radios.indexOf(document.activeElement as HTMLElement);
    if (i < 0) return;
    const cols = grid.current ? getComputedStyle(grid.current).gridTemplateColumns.split(" ").length : 1;
    const to = arrowTo(
      e.key,
      i,
      groups.map((g) => g.tiles.length),
      cols,
    );
    if (to === null) return;
    e.preventDefault();
    radios[to].focus();
    pick(radios[to].dataset.style ?? "");
  };

  const noneTag = tags.none;
  return (
    <div ref={group} role="radiogroup" aria-labelledby={labelledBy} className={s.styles} onKeyDown={onKeyDown}>
      {groups.map((g, n) => (
        <div key={g.id} role="group" aria-labelledby={`start-group-${g.id}`} className={s.styleGroup}>
          <h2 id={`start-group-${g.id}`} className={s.groupName}>
            {t(`editor.style.group.${g.id}` as MessageKey)}
          </h2>
          <div ref={n === 0 ? grid : undefined} className={s.grid}>
            {g.tiles.map((id) => (
              <StyleTile
                key={id}
                presetId={id}
                look={looks.get(id)!}
                selected={selected === id}
                tabbable={stop === id}
                tag={tags[id]}
                locked={locked}
              />
            ))}
          </div>
        </div>
      ))}
      <button
        type="button"
        role="radio"
        aria-checked={selected === "none"}
        aria-disabled={locked || undefined}
        aria-describedby={noneTag ? "start-style-none-tag" : undefined}
        tabIndex={stop === "none" ? 0 : -1}
        className={s.off}
        data-testid="start-style-none"
        data-style="none"
        onClick={() => pick("none")}
      >
        <Icon icon={CaptionsOff} size={18} />
        {t("app.start.noCaptions")}
        {noneTag && (
          <span id="start-style-none-tag" className={s.offTag} aria-hidden data-testid="start-style-tag">
            {t(noneTag)}
          </span>
        )}
      </button>
    </div>
  );
}
