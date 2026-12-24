import { describe, expect, it } from "vitest";
import { scrubBreadcrumb, scrubDeep, scrubEmails, scrubEvent } from "@/lib/errorReporting";

describe("e-mail addresses never leave the browser", () => {
  it("scrubs them from an error's message, wherever they stand in it", () => {
    const event = scrubEvent({
      message: "no account for lena@example.com",
      exception: { values: [{ type: "Error", value: "refused: <tom.lee+beta@mail.example.com>, ALI@EXAMPLE.COM" }] },
      extra: { note: { deep: ["mira@example.com"] } },
    });
    expect(event).toEqual({
      message: "no account for [email]",
      exception: { values: [{ type: "Error", value: "refused: <[email]>, [email]" }] },
      extra: { note: { deep: ["[email]"] } },
    });
  });

  it("scrubs them from breadcrumbs", () => {
    const crumb = scrubBreadcrumb({
      category: "ui.click",
      message: 'button "Remove lena@example.com"',
      data: { url: "https://api.example.com/x?email=lena@example.com", to: "/app/users/lena@example.com" },
    });
    expect(crumb).toEqual({
      category: "ui.click",
      message: 'button "Remove [email]"',
      data: { url: "https://api.example.com/x", to: "/app/users/[email]" },
    });
  });

  it("scrubs them from a path, the @ percent-encoded or not", () => {
    expect(scrubDeep("GET https://api.example.com/admin/beta/lena%40example.com 404")).toBe("GET https://api.example.com/admin/beta/[email] 404");
    expect(scrubDeep("/admin/beta/lena%2Bnew%40example.com/minutes")).toBe("/admin/beta/[email]/minutes");
    expect(scrubDeep("/admin/beta/tom@example.com")).toBe("/admin/beta/[email]");
  });

  it("knows addresses beyond ASCII", () => {
    expect(scrubEmails("jürgen.müller@bücher.example, иван@пример.example, a@example.xn--jxalpdlp")).toBe("[email], [email], [email]");
    // An apostrophe, also as a phone writes it: nothing of the name stays.
    expect(scrubEmails("sean.o'brien@example.com, sean.o\u2019brien@example.com")).toBe("[email], [email]");
  });

  it("leaves what only looks like one: versions and stack lines", () => {
    for (const line of [
      "node_modules/next@16.2.9/dist/client/app.js",
      "npm:react@19.2.4 lodash@4.17.21.min.js",
      "load@https://app.example.com/_next/static/chunks/12.js:1:2",
      "@media screen, user @ home, a@b",
    ])
      expect(scrubEmails(line)).toBe(line);
  });

  it("stays fast on a long run of letters", () => {
    const long = "x".repeat(200_000);
    const start = performance.now();
    expect(scrubEmails(long)).toBe(long);
    expect(performance.now() - start).toBeLessThan(1000);
  });

  it("still drops query strings and fragments with values", () => {
    expect(scrubDeep("https://r2.example.com/v.mp4?X-Amz-Signature=abc#t=1")).toBe("https://r2.example.com/v.mp4");
  });
});
