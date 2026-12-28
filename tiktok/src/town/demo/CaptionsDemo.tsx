import { Audio } from "@remotion/media";
import { AbsoluteFill, staticFile, useVideoConfig } from "remotion";
import narration from "../../../public/voice/demo/narration.json";
import { C } from "../../theme";
import { type CaptionMark, Captions } from "../Captions";
import { indexOfWord, type Narration } from "../narration";
import { Foundations } from "./Foundations";

/** Frame of the demo on which the narration starts. */
export const DEMO_START = 15;
export const DEMO_FRAMES = DEMO_START + Math.ceil(narration.duration * 30) + 15;

// The voice command is one caption, in its colour and in curly quotes.
const MARKS: Record<number, CaptionMark> = {
  [indexOfWord(narration, "l5", 0)]: { color: C.cmdCut, text: "“Cleo cut”", join: 1 },
};

/**
 * Test scene for the captions: the demo narration (public/voice/demo, made
 * by scripts/narrate.py) over the Foundations scene, one word at a time.
 */
export const CaptionsDemo: React.FC = () => {
  const { fps } = useVideoConfig();

  return (
    <AbsoluteFill>
      <Foundations />
      <Audio
        name="Narration"
        src={staticFile("voice/demo/narration.wav")}
        from={DEMO_START}
        premountFor={fps}
      />
      <Captions narration={narration} offset={DEMO_START} marks={MARKS} />
    </AbsoluteFill>
  );
};

const SPECIMEN: readonly (CaptionMark & { text: string })[] = [
  { text: "in" },
  { text: "glow" },
  { text: "everyone's" },
  { text: "uncomfortably" },
  { text: "CleoCuts:" },
  { text: "“Cleo cut”", color: C.cmdCut },
  { text: "“Cleo keep”", color: C.cmdKeep },
  { text: "“Cleo start”", color: C.cmdStart },
  { text: "“Cleo finish”", color: C.cmdFinish },
  { text: "“Cleo stop”", color: C.cmdStopGo },
];

/** A narration of one word that began a second ago and lasts, to hold a caption still at full size. */
const still = (text: string): Narration => ({
  voice: "",
  speed: 1,
  duration: 60,
  lines: [{ id: "l1", text, start: -1, end: 60 }],
  words: [{ text, start: -1, end: 60, line: "l1" }],
});

/**
 * Type specimen: short, long and too-long words and the command colours,
 * all at once, to judge the lettering against a bright and a dark picture.
 */
export const CaptionsType: React.FC = () => (
  <AbsoluteFill>
    <Foundations />
    {SPECIMEN.map(({ text, color }, i) => (
      <Captions
        key={text}
        narration={still(text)}
        y={0.08 + i * 0.094}
        marks={color ? { 0: { color, text } } : undefined}
      />
    ))}
  </AbsoluteFill>
);
