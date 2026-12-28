import { C } from "../theme";

export const PHONE = { width: 600, height: 1067 } as const;

export const Phone: React.FC<{
  readonly children: React.ReactNode;
  readonly glow?: string;
  readonly style?: React.CSSProperties;
}> = ({ children, glow, style }) => (
  <div
    style={{
      position: "absolute",
      left: (1080 - PHONE.width) / 2,
      width: PHONE.width,
      height: PHONE.height,
      borderRadius: 64,
      border: `10px solid ${glow ?? C.surface2}`,
      boxShadow: glow
        ? `0 0 90px ${glow}88, 0 30px 80px rgba(0,0,0,0.6)`
        : "0 0 120px rgba(139,92,246,0.25), 0 30px 80px rgba(0,0,0,0.6)",
      overflow: "hidden",
      backgroundColor: "#000",
      ...style,
    }}
  >
    {children}
  </div>
);
