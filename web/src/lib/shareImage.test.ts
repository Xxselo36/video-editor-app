import { describe, expect, it } from "vitest";
import { SHARE_HEADLINE } from "./shareImage";
import { SITE_TAGLINE } from "./site";

describe("the share image's headline", () => {
  it("is the tagline, one sentence per line (launch audit: it said “Cleo edits.”)", () => {
    expect(SHARE_HEADLINE).toEqual(["YOU TALK.", "CLEO CUTS."]);
    expect(SHARE_HEADLINE.join(" ")).toBe(SITE_TAGLINE.toUpperCase());
  });
});
