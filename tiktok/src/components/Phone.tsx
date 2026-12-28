import { C, VIDEO } from "../theme";

export const PHONE = { width: 600, height: 1067 } as const;

/** A generic phone frame (own design, no real device). 9:16 screen. */
export const Phone: React.FC<{
  readonly children: React.ReactNode;
  /** Border and glow in this colour, e.g. a voice-command colour. */
  readonly glow?: string;
  readonly width?: number;
  /** Defaults to horizontally centred. */
  readonly left?: number;
  readonly top?: number;
  readonly style?: React.CSSProperties;
}> = ({ children, glow, width = PHONE.width, left, top, style }) => (
  <div
    style={{
      position: "absolute",
      left: left ?? (VIDEO.width - width) / 2,
      top,
      width,
      height: Math.round((width * 16) / 9),
      borderRadius: width * 0.107,
      border: `${Math.round(width / 60)}px solid ${glow ?? C.surface2}`,
      boxShadow: glow
        ? `0 0 90px ${glow}88, 0 30px 80px rgba(0,0,0,0.6)`
        : "0 0 120px rgba(139,92,246,0.25), 0 30px 80px rgba(0,0,0,0.6)",
      overflow: "hidden",
      backgroundColor: "#000",
      boxSizing: "border-box",
      ...style,
    }}
  >
    {children}
  </div>
);
