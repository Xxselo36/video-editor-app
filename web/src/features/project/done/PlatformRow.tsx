"use client";
/**
 * "Teilen auf": the platform row of the screen after an export and the
 * hint under it (platforms.ts says what a tile does in each mode). On a
 * phone or tablet the tiles are buttons (the page copies, shares or
 * downloads in the tap); on a computer they are links to the upload page
 * in a new tab (the browser opens it: a user's navigation, no popup).
 * The whole cell is the control; the ring of focus is on the circle.
 */
import { Share, Share2 } from "lucide-react";
import { useEffect, useRef, type CSSProperties } from "react";
import { PRESS } from "@/components/ui/Button";
import { cx } from "@/components/ui/cx";
import { Icon } from "@/components/ui/Icon";
import { useT } from "@/i18n";
import { PlatformGlyph } from "./PlatformGlyph";
import { tilesFor, type Platform, type PlatformInfo, type TileMode } from "./platforms";
import s from "../preview.module.css";

const LABEL_ID = "done-share-to";

export function PlatformRow({
  mode,
  ios,
  pending,
  hint,
  onTile,
}: {
  mode: TileMode;
  /** "Andere": the share icon of the system (iOS) or of Android. */
  ios: boolean;
  /** The tile whose tap waits for the file (share mode). */
  pending: Platform | null;
  /** The hint's text, "" for none. */
  hint: string;
  /** A tile's tap (a click on a desktop link too: it opens the tab itself). */
  onTile: (platform: Platform) => void;
}) {
  const t = useT();
  const tiles = tilesFor(mode);
  // A new hint comes into view: on a phone the row ends just above the
  // tab bar, and what to do next ("then open Instagram") is under it.
  const said = useRef<HTMLParagraphElement>(null);
  useEffect(() => {
    if (!hint) return;
    const reduce = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    said.current?.scrollIntoView({ block: "nearest", behavior: reduce ? "auto" : "smooth" });
  }, [hint]);
  const tile = (p: PlatformInfo) => {
    const other = p.id === "other";
    const name = other ? t("app.done.otherAria") : t("app.done.shareOn", { platform: p.ariaName });
    const body = (
      <>
        <span className={s.circle}>
          {p.id === "other" ? (
            <Icon icon={ios ? Share : Share2} size={26} strokeWidth={1.75} className={s.glyph} />
          ) : (
            <PlatformGlyph platform={p.id} size={30} className={s.glyph} />
          )}
        </span>
        {/* (a brand name stays as it is in a translated page) */}
        <span className={s.tileLabel} translate={other ? undefined : "no"}>
          {other ? t("app.done.other") : p.label}
        </span>
      </>
    );
    const common = {
      className: cx(s.tile, PRESS),
      "aria-label": name,
      "data-testid": "done-platform",
      "data-platform": p.id,
      onClick: () => onTile(p.id),
    };
    if (mode === "desktop" && p.uploadUrl)
      return (
        <a key={p.id} href={p.uploadUrl} target="_blank" rel="noopener noreferrer" {...common}>
          {body}
        </a>
      );
    const waiting = pending === p.id;
    return (
      <button key={p.id} type="button" aria-busy={waiting || undefined} data-pending={waiting || undefined} {...common}>
        {body}
      </button>
    );
  };
  return (
    <div className={s.platforms}>
      <p id={LABEL_ID} className={s.shareTo}>
        {t("app.done.shareTo")}
      </p>
      <div
        role="group"
        aria-labelledby={LABEL_ID}
        className={s.tiles}
        data-mode={mode}
        style={{ "--n": tiles.length } as CSSProperties}
        data-testid="done-platforms"
      >
        {tiles.map(tile)}
      </div>
      <p ref={said} className={s.hint} role="status" data-testid="done-hint">
        {hint}
      </p>
    </div>
  );
}
