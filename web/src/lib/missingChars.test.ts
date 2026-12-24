// Characters and words of any script inside our own sentences (missingChars).
import { describe, expect, it } from "vitest";
import { charList, quotedWord } from "./missingChars";

const inside = (s: string) => {
  // one isolated piece: a Hebrew word doesn't pull the sentence's marks to its side
  expect(s.at(0)).toBe("\u2068");
  expect(s.at(-1)).toBe("\u2069");
  return s.slice(1, -1);
};

describe("charList", () => {
  it("each character once, apart from each other", () => {
    expect(inside(charList("שלוםש"))).toBe("ש ל ו ם");
    expect(inside(charList(["ก"]))).toBe("ก");
  });

  it("a long list is cut", () => {
    expect(inside(charList("אבגדהו"))).toBe("א ב ג ד ה ו");
    expect(inside(charList("אבגדהוז"))).toBe("א ב ג ד ה …");
  });

  it("a character of two code units stays whole", () => {
    expect(inside(charList("𐤀𐤁"))).toBe("𐤀 𐤁");
  });
});

describe("quotedWord", () => {
  it("as typed; a word without an end is cut", () => {
    expect(inside(quotedWord("שלום,"))).toBe("שלום,");
    expect([...inside(quotedWord("ก".repeat(200)))]).toHaveLength(24);
    expect(inside(quotedWord("ก".repeat(200))).endsWith("…")).toBe(true);
  });
});
