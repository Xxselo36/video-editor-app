import { AbsoluteFill } from "remotion";
import { C } from "../theme";

export const Background: React.FC = () => (
  <AbsoluteFill
    style={{
      backgroundColor: C.surface0,
      backgroundImage:
        "radial-gradient(900px 900px at 15% 12%, rgba(139,92,246,0.28), transparent 70%), radial-gradient(900px 900px at 90% 88%, rgba(236,72,153,0.16), transparent 70%)",
    }}
  />
);
