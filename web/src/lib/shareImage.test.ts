import { describe, expect, it } from "vitest";
import { SHARE_HEADLINE, shareHeadline } from "./shareImage";
import { SITE_TAGLINE } from "./site";

describe("the share image's headline", () => {
  it("is the tagline, one sentence per line (launch audit: it said “Cleo edits.”)", () => {
    expect(SHARE_HEADLINE).toEqual(["YOU TALK.", "CLEO CUTS."]);
    expect(SHARE_HEADLINE.join(" ")).toBe(SITE_TAGLINE.toUpperCase());
  });
});

describe("the German share image's headline (/de)", () => {
  it("is the German landing's hero, one sentence per line", () => {
    expect(shareHeadline("de")).toEqual(["DU REDEST.", "CLEO SCHNEIDET."]);
  });
});
