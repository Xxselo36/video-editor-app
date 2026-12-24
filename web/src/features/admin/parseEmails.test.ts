import { describe, expect, it } from "vitest";
import { MAX_EMAILS, parseEmails } from "./parseEmails";

const valid = (text: string) => parseEmails(text).valid;

describe("parseEmails", () => {
  it("takes one address", () => {
    expect(parseEmails("lena@example.com")).toEqual({ valid: ["lena@example.com"], invalid: [] });
  });

  it("takes several, however they are separated", () => {
    const all = ["a@example.com", "b@example.com", "c@example.com"];
    for (const text of [
      "a@example.com, b@example.com, c@example.com",
      "a@example.com,b@example.com,c@example.com",
      "a@example.com; b@example.com;c@example.com",
      "a@example.com b@example.com\tc@example.com",
      "a@example.com\nb@example.com\r\nc@example.com\n",
      " ,; a@example.com ,, b@example.com\n\n;c@example.com ; ",
    ])
      expect(valid(text), JSON.stringify(text)).toEqual(all);
  });

  it("takes them out of names and brackets, as mail apps copy them", () => {
    expect(valid('Lena Example <lena@example.com>, "Lee, Tom" <tom@example.com>')).toEqual(["lena@example.com", "tom@example.com"]);
    expect(valid("<lena@example.com>")).toEqual(["lena@example.com"]);
    expect(valid("mailto:lena@example.com")).toEqual(["lena@example.com"]);
    expect(valid("(lena@example.com).")).toEqual(["lena@example.com"]);
    expect(valid("“lena@example.com”".replace(/[“”]/g, '"'))).toEqual(["lena@example.com"]);
  });

  it("loses no address that stands before a name", () => {
    expect(valid("a@example.com Tom <tom@example.com>")).toEqual(["a@example.com", "tom@example.com"]);
  });

  it("drops what a web page copies along invisibly", () => {
    expect(valid("\uFEFFlena@example.com\u200B")).toEqual(["lena@example.com"]);
    // (A contacts app's direction marks, a soft hyphen.)
    expect(valid("\u202Alena@example.com\u202C, \u2068tom@exam\u00ADple.com\u2069 \u200Emia@example.com")).toEqual([
      "lena@example.com",
      "tom@example.com",
      "mia@example.com",
    ]);
  });

  it("takes an apostrophe for what it is", () => {
    expect(valid("jane.o'neil@example.com, Sean <sean.o\u2019neil@example.com>")).toEqual(["jane.o'neil@example.com", "sean.o'neil@example.com"]);
  });

  it("takes each address once, whatever its capitals, as first written", () => {
    expect(valid("Lena@Example.com, lena@example.com LENA@EXAMPLE.COM")).toEqual(["Lena@Example.com"]);
  });

  it("names what isn't an address", () => {
    expect(parseEmails("lena@example.com, tom.example.com, @example.com, x@localhost, a@@example.com, b@example..com")).toEqual({
      valid: ["lena@example.com"],
      invalid: ["tom.example.com", "@example.com", "x@localhost", "a@@example.com", "b@example..com"],
    });
    expect(parseEmails(`${"x".repeat(320)}@example.com`).valid).toEqual([]);
  });

  it("finds nothing in nothing", () => {
    for (const text of ["", "   ", ",;\n"]) expect(parseEmails(text)).toEqual({ valid: [], invalid: [] });
  });

  it("asks for no more at once than the server takes", async () => {
    const { readFileSync } = await import("node:fs");
    const py = readFileSync(new URL("../../../../backend/admin_api.py", import.meta.url), "utf8");
    expect(py).toMatch(new RegExp(`^MAX_EMAILS = ${MAX_EMAILS}\\b`, "m"));
  });
});
