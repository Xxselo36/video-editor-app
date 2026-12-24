// English is in every page's first load, but for the parts that belong to a
// few screens (messages/en/index.ts). Their words have to be registered
// before anything shows them, or a visitor reads "editor.undo". So: from the
// pages on, every file that names such a word comes after one that registers
// its part.
import fs from "node:fs";
import path from "node:path";
import { describe, expect, it } from "vitest";
import { en } from "./messages/en";
import { enDeleting } from "./messages/en/deleting";
import { enEditor } from "./messages/en/editor";
import { enLanding } from "./messages/en/landing";

const SRC = path.resolve(__dirname, "..");
const PARTS = { enLanding, enEditor, enDeleting };

const files = new Map<string, string>();
(function read(dir: string) {
  for (const it of fs.readdirSync(dir, { withFileTypes: true })) {
    const at = path.join(dir, it.name);
    if (it.isDirectory()) {
      if (it.name !== "__tests__" && at !== path.join(SRC, "i18n", "messages")) read(at);
    } else if (/\.tsx?$/.test(it.name) && !/\.test\./.test(it.name)) files.set(at, fs.readFileSync(at, "utf8"));
  }
})(SRC);

/** What a file loads, at once or later; not what it only knows the types of. */
const values = (file: string) => files.get(file)!.replace(/import type [^;]*;/g, "");
function loads(file: string): string[] {
  const code = values(file);
  return [...code.matchAll(/(?:from|import\(|import)\s*"([^"]+)"/g)].flatMap(([, to]) => {
    const at = to.startsWith("@/") ? path.join(SRC, to.slice(2)) : to.startsWith(".") ? path.resolve(path.dirname(file), to) : null;
    return at === null ? [] : [at, `${at}.ts`, `${at}.tsx`, path.join(at, "index.ts"), path.join(at, "index.tsx")].filter((f) => files.has(f));
  });
}

/** The files that come before their part's words: reached from a page without
 *  passing one that registers it. */
function tooEarly(part: keyof typeof PARTS): string[] {
  const keys = Object.keys(PARTS[part]);
  const seen = new Set<string>();
  const next = [...files.keys()].filter((f) => f.startsWith(path.join(SRC, "app") + path.sep));
  const found: string[] = [];
  while (next.length) {
    const file = next.pop()!;
    if (seen.has(file)) continue;
    seen.add(file);
    const code = files.get(file)!;
    if (new RegExp(`^registerEnglish\\(${part}\\);`, "m").test(code)) continue;
    // (One that reads the messages' file itself doesn't ask useT.)
    const key = keys.find((k) => code.includes(`"${k}"`));
    const own = !code.includes("useT") && new RegExp(`/messages/../${part.slice(2).toLowerCase()}"`).test(values(file));
    if (key && !own) found.push(`${path.relative(SRC, file)}: ${key}`);
    next.push(...loads(file));
  }
  expect(seen.size, "the pages were not found").toBeGreaterThan(100);
  return found;
}

describe("English words that aren't in every page", () => {
  it.each(Object.keys(PARTS) as (keyof typeof PARTS)[])("%s is registered before anything shows it", (part) => {
    expect(tooEarly(part)).toEqual([]);
  });

  it("are in one place only", () => {
    const all = [en, ...Object.values(PARTS)].flatMap((part) => Object.keys(part));
    expect(all.length).toBe(new Set(all).size);
  });
});
