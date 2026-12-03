// Safari's symbols in the iOS steps (./InstallGroup withIcons): each one
// stays on the line of its word — the word before it, the space between
// made unbreakable, the punctuation after it, and in Japanese or Korean the
// particle after it go into one run that never breaks (review UI-1: a
// symbol alone with its full stop, or at a line's start away from its word).
import { isValidElement, type ReactElement, type ReactNode } from "react";
import { Ellipsis, Share, SquarePlus } from "lucide-react";
import { describe, expect, it } from "vitest";
import { withIcons } from "./InstallGroup";

type Part = string | { run: (string | "ICON")[] };

/** The parts as text and runs (an icon as "ICON"). */
function shape(nodes: ReactNode): Part[] {
  return (nodes as ReactNode[]).flatMap((n): Part[] => {
    if (typeof n === "string") return n ? [n] : [];
    if (!isValidElement(n)) return [];
    const kids = (n as ReactElement<{ children: ReactNode[] }>).props.children;
    return [{ run: kids.flatMap((k) => (typeof k === "string" ? (k ? [k] : []) : isValidElement(k) ? ["ICON" as const] : [])) }];
  });
}

describe("withIcons", () => {
  it("English: the word before, an unbreakable space, the symbol and its full stop in one run", () => {
    expect(shape(withIcons("Tap “Share” {share}. Don't see it? Tap the three dots {more} first.", { share: Share, more: Ellipsis }))).toEqual([
      "Tap ",
      { run: ["“Share”", "\u00a0", "ICON", "."] },
      " Don't see it? Tap the three ",
      { run: ["dots", "\u00a0", "ICON"] },
      " first.",
    ]);
    expect(shape(withIcons("Scroll down and tap “Add to Home Screen” {add}. Not there?", { add: SquarePlus }))).toEqual([
      "Scroll down and tap “Add to Home ",
      { run: ["Screen”", "\u00a0", "ICON", "."] },
      " Not there?",
    ]);
  });

  it("Japanese and Korean: the particle after the symbol stays with it; a long run without spaces gives only its end", () => {
    expect(shape(withIcons("「共有」{share}をタップします。", { share: Share }))).toEqual([{ run: ["「共有」", "ICON", "を"] }, "タップします。"]);
    expect(shape(withIcons("아래로 스크롤해 ‘홈 화면에 추가’ {add}를 탭하세요.", { add: SquarePlus }))).toEqual([
      "아래로 스크롤해 ‘홈 화면에 ",
      { run: ["추가’", "\u00a0", "ICON", "를"] },
      " 탭하세요.",
    ]);
    expect(shape(withIcons("下にスクロールして「ホーム画面に追加」{add}をタップします。", { add: SquarePlus }))).toEqual([
      "下にスクロールして「ホーム画面に追",
      { run: ["加」", "ICON", "を"] },
      "タップします。",
    ]);
  });

  it("a placeholder without an icon stays text; no symbol, no run", () => {
    expect(shape(withIcons("Tap “Add”.", {}))).toEqual(["Tap “Add”."]);
    expect(shape(withIcons("Open {x} now", {}))).toEqual(["Open ", "{x}", " now"]);
  });
});
