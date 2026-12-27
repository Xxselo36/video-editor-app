"use client";
/**
 * "Posten": the platform row, the last step after an export, and the hint
 * under it (platforms.ts). On a computer each tile is a link to the
 * platform's upload page in a new tab (the browser opens it: a user's
 * navigation, no popup); on a phone or tablet a link the app takes, in
 * this tab (a tab of its own would stay behind, empty). The whole cell is
 * the control; the ring of focus is on the circle.
 */
import type { CSSProperties } from "react";
import { PRESS } from "@/components/ui/Button";
import { cx } from "@/components/ui/cx";
import { useT } from "@/i18n";
import { PlatformGlyph } from "./PlatformGlyph";
import { appLink, PLATFORMS, type Platform } from "./platforms";
import s from "../preview.module.css";

export function PlatformRow({
  hint,
  handheld,
  text,
  next,
  onTile,
}: {
  /** The hint's text, "" for none. */
  hint: string;
  /** A phone or tablet: the apps. */
  handheld: boolean;
  /** The post text (WhatsApp's link takes it along). */
  text: string;
  /** Posting is the step that is next. */
  next: boolean;
  /** A tile's click (the link opens the tab itself). */
  onTile: (platform: Platform) => void;
}) {
  const t = useT();
  return (
    <div>
      <div
        role="group"
        aria-label={t("app.done.shareTo")}
        className={s.tiles}
        data-next={next || undefined}
        style={{ "--n": PLATFORMS.length } as CSSProperties}
        data-testid="done-platforms"
      >
        {PLATFORMS.map((p) => (
          <a
            key={p.id}
            href={handheld ? appLink(p, text) : p.uploadUrl}
            target={handheld ? undefined : "_blank"}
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
