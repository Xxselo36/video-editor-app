// The addresses of the selling pages are the server's too: its mails, the
// printed contracts and Stripe lead there. And what search engines hear.
import { readFileSync } from "node:fs";
import { afterEach, describe, expect, it, vi } from "vitest";
import nextConfig from "../../next.config";
import { BUDGETS } from "../../scripts/bundle-budget.mjs";
import { PLAN_ORDER } from "./account";
import * as paths from "./paths";
import { SITE_URL } from "./site";

const backend = (file: string) => readFileSync(new URL(`../../../backend/${file}`, import.meta.url), "utf8");
const server = backend("operator_data.py");

describe("the selling pages' addresses", () => {
  it("are the ones the server names", () => {
    for (const name of ["ORDER_PATH", "CANCEL_PATH", "WITHDRAW_PATH", "ACCOUNT_PATH"] as const) {
      expect(new RegExp(`^${name} = "(.+)"$`, "m").exec(server)?.[1], name).toBe(paths[name]);
    }
    // The terms point to the page about the data.
    expect(/^DATA_PAGE = "(.+)"$/m.exec(backend("terms_text.py"))?.[1]).toBe(paths.DATA_PATH);
  });

  it("every plan has its own page to order it and to change to it, and one order its own to take it back", () => {
    expect(paths.PLAN_PAGES).toEqual(PLAN_ORDER.map((plan) => ({ plan })));
    expect(paths.orderHref("pro")).toBe("/pricing/order/pro");
    expect(paths.changeHref("studio")).toBe("/app/account/plan/studio");
    expect(paths.withdrawHref("o_1")).toBe("/withdraw/change?order=o_1");
  });

  it("have a budget each", () => {
    const { ORDER_PATH, CANCEL_PATH, WITHDRAW_PATH, ACCOUNT_PATH, PLAN_PATH, DATA_PATH } = paths;
    for (const route of [
      ORDER_PATH,
      `${ORDER_PATH}/[plan]`,
      CANCEL_PATH,
      WITHDRAW_PATH,
      `${WITHDRAW_PATH}/change`,
      ACCOUNT_PATH,
      PLAN_PATH,
      `${PLAN_PATH}/[plan]`,
      DATA_PATH,
      "/pricing",
    ]) {
      expect(BUDGETS, route).toHaveProperty([route]);
    }
  });
});

describe("search engines", () => {
  afterEach(() => vi.unstubAllEnvs());

  it("hear noindex with every order page and form, and with nothing else", async () => {
    const said = (await nextConfig.headers!()).filter((r) => r.headers.some((h) => h.key === "X-Robots-Tag"));
    expect(said.map((r) => r.source)).toEqual(paths.NOINDEX_PATHS.map((path) => `${path}/:path*`));
    for (const r of said) expect(r.headers).toEqual([{ key: "X-Robots-Tag", value: "noindex" }]);
  });

  it("find none of them in the sitemap; the page about the data once plans are for sale", async () => {
    const listed = async (plans: string) => {
      vi.resetModules();
      vi.stubEnv("NEXT_PUBLIC_AUTH_TEST", "1");
      vi.stubEnv("NEXT_PUBLIC_BILLING_ENABLED", plans);
      return (await import("@/app/sitemap")).default().map((e) => e.url.slice(SITE_URL.length));
    };
    expect(await listed("")).toEqual(["/", "/de", "/terms", "/privacy", "/imprint"]);
    const selling = await listed("1");
    expect(selling).toEqual(["/", "/de", "/pricing", "/data", "/terms", "/privacy", "/imprint"]);
    for (const path of [...paths.NOINDEX_PATHS, paths.PLAN_PATH]) expect(selling).not.toContain(path);
  });
});
