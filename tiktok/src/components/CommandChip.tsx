import { C, FONT } from "../theme";

/** A voice command, always in its fixed color and curly quotes. */
export const CommandChip: React.FC<{
  readonly command: string;
  readonly color: string;
  readonly fontSize?: number;
  readonly style?: React.CSSProperties;
}> = ({ command, color, fontSize = 84, style }) => (
  <div
    style={{
      display: "inline-flex",
      alignItems: "center",
      gap: fontSize * 0.3,
      padding: `${fontSize * 0.28}px ${fontSize * 0.55}px`,
      borderRadius: 999,
      backgroundColor: C.surface1,
      border: `${Math.max(3, fontSize * 0.05)}px solid ${color}`,
      boxShadow: `0 0 ${fontSize * 0.9}px ${color}66`,
      color,
      fontFamily: FONT,
      fontWeight: 700,
      fontSize,
      letterSpacing: "-0.02em",
      whiteSpace: "nowrap",
      ...style,
    }}
  >
    <span
      style={{
        width: fontSize * 0.26,
        height: fontSize * 0.26,
        borderRadius: 999,
        backgroundColor: color,
      }}
    />
    “{command}”
  </div>
);
