import { Audio } from "@remotion/media";
import { staticFile, useVideoConfig } from "remotion";

// Every file is CC0, see public/sfx/LICENSES.md. Music is never baked in:
// it is added in the TikTok app from the Commercial Music Library.
const FILES = {
  pop: "sfx/pop.wav",
  "pop-soft": "sfx/pop-soft.wav",
  click: "sfx/click.wav",
  tick: "sfx/tick.wav",
  select: "sfx/select.wav",
  confirm: "sfx/confirm.wav",
  error: "sfx/error.wav",
  toggle: "sfx/toggle.wav",
  open: "sfx/open.wav",
  close: "sfx/close.wav",
  swipe: "sfx/swipe.wav",
  place: "sfx/place.wav",
  page: "sfx/page.wav",
  "switch-on": "sfx/switch-on.wav",
  "switch-off": "sfx/switch-off.wav",
  bong: "sfx/bong.wav",
  question: "sfx/question.wav",
  whoosh: "sfx/whoosh.wav",
  whip: "sfx/whip.wav",
  "mouse-click": "sfx/mouse-click.wav",
  shutter: "sfx/shutter.wav",
  "page-turn": "sfx/page-turn.wav",
  switch: "sfx/switch.wav",
} as const;

export type SfxName = keyof typeof FILES;

/** One sound effect at a frame. Keep them quiet: they sit under a music track. */
export const Sfx: React.FC<{
  readonly name: SfxName;
  readonly at: number;
  readonly volume?: number;
}> = ({ name, at, volume = 0.5 }) => {
  const { fps } = useVideoConfig();

  return (
    <Audio
      name={`sfx: ${name}`}
      src={staticFile(FILES[name])}
      from={at}
      premountFor={fps}
      volume={volume}
    />
  );
};
