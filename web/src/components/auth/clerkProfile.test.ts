// Clerk's own menu must not offer to delete the account (that would leave the
// plan and the videos) nor a password (nothing asks for one). Both are hidden
// by the names Clerk gives its sections: here is what notices when it changes
// them.
import { readFileSync } from "node:fs";
import { createRequire } from "node:module";
import { createElement } from "react";
import { renderToString } from "react-dom/server";
import { describe, expect, it, vi } from "vitest";
import { NOT_IN_PROFILE } from "./clerkProfile";

const seen = vi.hoisted(() => ({ appearance: null as null | { elements: Record<string, unknown> } }));
vi.mock("@clerk/nextjs", () => ({
  ClerkProvider: ({ appearance }: { appearance: typeof seen.appearance }) => {
    seen.appearance = appearance;
    return null;
  },
  ClerkFailed: () => null,
  useAuth: () => ({}),
  useClerk: () => ({}),
  useUser: () => ({}),
}));

describe("Clerk's own profile", () => {
  it("offers neither to delete the account nor a password", async () => {
    const { default: ClerkShell } = await import("./ClerkShell");
    renderToString(createElement(ClerkShell, null, null));
    expect(seen.appearance!.elements).toMatchObject({
      profileSection__danger: { display: "none" },
      profileSection__password: { display: "none" },
    });
  });

  it("still calls these sections what we hide", () => {
    // The names in the package that is installed, as text: a type that has
    // become `string` would take any name.
    const types = createRequire(import.meta.url).resolve("@clerk/shared/types").replace(/\.\w+$/, ".d.ts").replace("index.d.ts", "elementIds.d.ts");
    const names = /type ProfileSectionId = ([^;]+);/.exec(readFileSync(types, "utf8"))?.[1] ?? "";
    for (const id of NOT_IN_PROFILE) expect(names).toContain(`'${id}'`);
  });
});
