import { useId } from "react";
import { AbsoluteFill, useCurrentFrame } from "remotion";

/**
 * The stand-in for "a creator filming themselves": an original, generic
 * head-and-shoulders silhouette in a dim room. No footage and no photo of
 * a real person appears in these videos, so nobody is shown using or
 * recommending the product. Fills its parent (a phone screen).
 */
export const Creator: React.FC<{
  /** Moves like someone talking; otherwise only breathes. */
  readonly talking?: boolean;
  /** "raw": flat and cool, as filmed. "graded": warmer, the finished video. */
  readonly tone?: "raw" | "graded";
}> = ({ talking = true, tone = "raw" }) => {
  const frame = useCurrentFrame();
  const id = useId().replace(/[^a-zA-Z0-9]/g, "");
  const graded = tone === "graded";

  // Continuous idle motion; a sine is the honest tool for it.
  const speed = talking ? 1 : 0.35;
  const amount = talking ? 1 : 0.4;
  const bob = Math.sin((frame * speed) / 5.5) * 7 * amount;
  const tilt = Math.sin((frame * speed) / 9) * 1.6 * amount;
  const sway = Math.sin((frame * speed) / 13) * 5 * amount;
  const breathe = Math.sin(frame / 22) * 3;

  return (
    <AbsoluteFill
      style={{
        backgroundColor: graded ? "#2a2140" : "#1f1e27",
        backgroundImage: graded
          ? "radial-gradient(70% 45% at 82% 12%, rgba(245,181,77,0.34), transparent 70%), radial-gradient(80% 60% at 10% 85%, rgba(139,92,246,0.35), transparent 70%)"
          : "radial-gradient(70% 45% at 82% 12%, rgba(196,192,208,0.16), transparent 70%), radial-gradient(80% 60% at 10% 85%, rgba(84,82,103,0.3), transparent 70%)",
      }}
    >
      <svg
        viewBox="0 0 600 1067"
        preserveAspectRatio="xMidYMax slice"
        style={{ position: "absolute", width: "100%", height: "100%" }}
      >
        <defs>
          <linearGradient id={`${id}f`} x1="0" y1="0" x2="1" y2="1">
            <stop offset="0%" stopColor={graded ? "#b9a3f5" : "#8f8ba3"} />
            <stop offset="100%" stopColor={graded ? "#6d4fd0" : "#55526a"} />
          </linearGradient>
        </defs>
        {/* The room: a shelf and two frames on the wall, barely there. */}
        <rect x="40" y="250" width="150" height="190" rx="14" fill="rgba(255,255,255,0.045)" />
        <rect x="420" y="330" width="120" height="120" rx="14" fill="rgba(255,255,255,0.04)" />
        <rect x="0" y="600" width="600" height="8" fill="rgba(255,255,255,0.035)" />
        {/* Shoulders */}
        <path
          d="M36 1067 C36 842 168 770 300 770 C432 770 564 842 564 1067 Z"
          fill={`url(#${id}f)`}
          transform={`translate(${sway * 0.4} ${breathe})`}
        />
        {/* Neck and head */}
        <g transform={`translate(${sway} ${bob}) rotate(${tilt} 300 760)`}>
          <rect x="250" y="690" width="100" height="120" rx="40" fill={`url(#${id}f)`} />
          <ellipse cx="300" cy="588" rx="128" ry="140" fill={`url(#${id}f)`} />
        </g>
      </svg>
    </AbsoluteFill>
  );
};
