import { interpolate, useCurrentFrame } from "remotion";
import { C, FONT, LINEAR, SAFE } from "../theme";
import { LogoMark } from "./Logo";

/**
 * Who is speaking, from the first frame: logo mark plus name in the top
 * left. Every video carries it for its whole length except on the end
 * card, where the logo is the content. An advertisement has to be
 * recognisable as one at first glance, so a video never opens without it.
 */
export const BrandTag: React.FC<{
  /** Frame at which the tag has faded out (the end card's first frame). */
  readonly hideFrom?: number;
}> = ({ hideFrom }) => {
  const frame = useCurrentFrame();

  return (
    <div
      style={{
        position: "absolute",
        top: SAFE.top,
        left: SAFE.side,
        display: "flex",
        alignItems: "center",
        gap: 14,
        opacity:
          hideFrom === undefined
            ? 1
            : interpolate(frame, [hideFrom - 6, hideFrom], [1, 0], LINEAR),
      }}
    >
      <LogoMark size={56} />
      <span
        style={{
          color: C.textStrong,
          fontFamily: FONT,
          fontWeight: 700,
          fontSize: 46,
          letterSpacing: "-0.02em",
        }}
      >
        CleoCuts
      </span>
    </div>
  );
};
