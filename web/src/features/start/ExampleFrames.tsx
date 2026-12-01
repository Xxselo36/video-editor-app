"use client";
/**
 * The example frames on "Neues Video"'s card: three 9:16 stills of the
 * landing's creator, stacked as the landing's caption ring stands at
 * rest (one in front, one each side behind it, turned outward, on a
 * soft violet floor), so the card shows what goes in and what comes out
 * instead of an empty frame. Look and motion: start.module.css
 * (.examples).
 *
 * - Stills, no video and no caption: the app's screens stay light (no
 *   clip, no caption engine, no caption font on this page), and a caption
 *   in a stand-in font would not be one of the real styles.
 * - Decorative: hidden from assistive tech; every tap and drop goes to
 *   the card's button under it.
 * - The ring's posters (public/landing/video/ring-*.webp, 540×960) and
 *   their half-size copies (ring-*-270.webp, 270×480, webp quality 75):
 *   the front frame takes the large one only on dense screens, the side
 *   frames, smaller and veiled, always the half-size one. The frames hold
 *   their size before a still arrives (no layout shift); it fades in.
 */
import type { SyntheticEvent } from "react";
import s from "./start.module.css";

const DIR = "/landing/video";

/** Back to front (the front one paints last): the ring at rest. */
const FRAMES = [
  { slot: "left", file: "ring-room" },
  { slot: "right", file: "ring-office" },
  { slot: "front", file: "ring-cafe" },
] as const;

/** The front frame's width (start.module.css .examples --w). */
const FRONT_SIZES = "(min-width: 960px) 120px, (min-height: 780px) 128px, (max-height: 600px) 72px, 104px";

/** A still shows once it has arrived (start.module.css). */
function loaded(e: SyntheticEvent<HTMLImageElement>) {
  e.currentTarget.dataset.loaded = "";
}

export function ExampleFrames() {
  return (
    <div className={s.examples} aria-hidden data-testid="start-examples">
      <div className={s.floor} />
      {FRAMES.map(({ slot, file }) => {
        const front = slot === "front";
        return (
          <div key={slot} className={s.example} data-slot={slot}>
            {/* eslint-disable-next-line @next/next/no-img-element -- pre-sized stills, no optimizer needed */}
            <img
              src={`${DIR}/${file}-270.webp`}
              srcSet={front ? `${DIR}/${file}-270.webp 270w, ${DIR}/${file}.webp 540w` : undefined}
              sizes={front ? FRONT_SIZES : undefined}
              width={270}
              height={480}
              alt=""
              draggable={false}
              decoding="async"
              fetchPriority={front ? "high" : "low"}
              onLoad={loaded}
            />
          </div>
        );
      })}
    </div>
  );
}
