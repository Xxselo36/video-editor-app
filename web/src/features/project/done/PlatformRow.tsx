"use client";
/**
 * "Teilen auf": the platform row of the screen after an export on a
 * computer, and the hint under it (platforms.ts). Each tile is a link to
 * the platform's upload page in a new tab (the browser opens it: a
 * user's navigation, no popup). Phones and tablets have no row. The
 * whole cell is the control; the ring of focus is on the circle.
 */
import type { CSSProperties } from "react";
import { PRESS } from "@/components/ui/Button";
import { cx } from "@/components/ui/cx";
import { useT } from "@/i18n";
import { PlatformGlyph } from "./PlatformGlyph";
import { PLATFORMS, type Platform } from "./platforms";
import s from "../preview.module.css";

const LABEL_ID = "done-share-to";

export function PlatformRow({
  hint,
  onTile,
}: {
  /** The hint's text, "" for none. */
  hint: string;
  /** A tile's click (the link opens the tab itself). */
  onTile: (platform: Platform) => void;
}) {
  const t = useT();
  return (
    <div className={s.platforms}>
      <p id={LABEL_ID} className={s.shareTo}>
        {t("app.done.shareTo")}
      </p>
      <div
        role="group"
        aria-labelledby={LABEL_ID}
        className={s.tiles}
        data-mode="desktop"
        style={{ "--n": PLATFORMS.length } as CSSProperties}
        data-testid="done-platforms"
      >
        {PLATFORMS.map((p) => (
          <a
            key={p.id}
            href={p.uploadUrl}
            target="_blank"
            rel="noopener noreferrer"
            className={cx(s.tile, PRESS)}
            aria-label={t("app.done.shareOn", { platform: p.ariaName })}
            data-testid="done-platform"
            data-platform={p.id}
            onClick={() => onTile(p.id)}
          >
            <span className={s.circle}>
              <PlatformGlyph platform={p.id} size={30} className={s.glyph} />
            </span>
            {/* (a brand name stays as it is in a translated page) */}
            <span className={s.tileLabel} translate="no">
              {p.label}
            </span>
          </a>
        ))}
      </div>
      <p className={s.hint} role="status" data-testid="done-hint">
        {hint}
      </p>
    </div>
  );
}
