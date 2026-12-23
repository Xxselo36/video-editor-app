// What the selling pages send, to where, and what they make of the answers;
// and that the words of our types are the server's.
import { createHash } from "node:crypto";
import { readFileSync } from "node:fs";
import { afterEach, describe, expect, it, vi } from "vitest";
import { cancelContract, NAME_MAX, REASON_MAX, receiptUrl, withdrawContract } from "./forms";
import { contractSaved, currentOrder, fetchContract, getChangePage, getOrderPage, getTerms, hrefOf, payAgain, placeOrder } from "./orders";
import { BLOCKED, EFFECTS, type OrderPage } from "./types";

type Sent = { url: string; method: string; body: unknown };
let sent: Sent[] = [];

function server(answer: (path: string) => Response | unknown) {
  vi.stubEnv("NEXT_PUBLIC_BACKEND_URL", "https://api.example.com");
  sent = [];
  vi.stubGlobal("fetch", async (url: string, init: RequestInit = {}) => {
    sent.push({ url, method: init.method ?? "GET", body: init.body ? JSON.parse(init.body as string) : undefined });
    const got = answer(url.replace("https://api.example.com", ""));
    return got instanceof Response ? got : new Response(JSON.stringify(got));
  });
}
afterEach(() => {
  vi.unstubAllGlobals();
  vi.unstubAllEnvs();
});

const page = (over: Partial<OrderPage> = {}): OrderPage => ({
  kind: "new", plan: "pro", lang: "de", title: "CleoCuts Pro, 29,99 € im Monat", steps: { lead: "", text: "" }, facts: [],
  ticks: [{ key: "start_now", title: "Sofort starten", text: "…" }], tick_missing: "", box: { title: "", lines: [], prices: [] },
  button: "Zahlungspflichtig bestellen", under: "", version: "ab80a9928254f436", ...over,
});

describe("ordering", () => {
  it("loads the page of a plan, or of a change", async () => {
    server(() => page());
    expect((await getOrderPage("pro")).version).toBe("ab80a9928254f436");
    await getChangePage("studio");
    expect(sent.map((s) => s.url)).toEqual([
      "https://api.example.com/billing/order?plan=pro",
      "https://api.example.com/billing/change?plan=studio",
    ]);
  });

  it("sends back what was shown, a new contract and a change each to their own route", async () => {
    server(() => ({ order: { id: "o_1" }, url: null }));
    await placeOrder(page(), { start_now: true }, "a".repeat(32));
    await placeOrder(page({ kind: "upgrade", plan: "studio" }), {}, "b".repeat(32));
    await placeOrder(page({ kind: "downgrade", plan: "starter" }), {}, "c".repeat(32));
    expect(sent).toEqual([
      {
        url: "https://api.example.com/billing/orders",
        method: "POST",
        body: { plan: "pro", version: "ab80a9928254f436", ticks: { start_now: true }, token: "a".repeat(32) },
      },
      expect.objectContaining({ url: "https://api.example.com/billing/change", body: expect.objectContaining({ plan: "studio" }) }),
      expect.objectContaining({ url: "https://api.example.com/billing/change", body: expect.objectContaining({ plan: "starter" }) }),
    ]);
  });

  it("asks for the open order and its payment page", async () => {
    server((path) => (path.endsWith("/pay") ? { url: "https://checkout.stripe.com/c/pay/x" } : { order: null }));
    expect(await currentOrder()).toBeNull();
    expect(await payAgain()).toBe("https://checkout.stripe.com/c/pay/x");
    expect(sent[1]).toMatchObject({ method: "POST" });
  });
});

describe("the contract as a file", () => {
  const bytes = new TextEncoder().encode("%PDF-1.7 a contract");
  const sha256 = createHash("sha256").update(bytes).digest("hex");
  const pdf = (etag: string) => new Response(bytes, { headers: { ETag: etag } });

  it("is whole when its hash is the server's, which then hears of it", async () => {
    server((path) => (path.endsWith(".pdf") ? pdf(`"${sha256}"`) : { order: { id: "o_1", state: "done" } }));
    const got = await fetchContract("o_1");
    expect(got.sha256).toBe(sha256);
    expect([got.blob.type, await got.blob.text()]).toEqual(["application/pdf", "%PDF-1.7 a contract"]);
    expect((await contractSaved("o_1", got.sha256)).state).toBe("done");
    expect(sent[1]).toMatchObject({ url: "https://api.example.com/billing/orders/o_1/saved", body: { sha256 } });
  });

  it("is refused when a part is missing, and nobody says it was saved", async () => {
    server(() => pdf(`"${"0".repeat(64)}"`));
    await expect(fetchContract("o_1")).rejects.toMatchObject({ code: "file_mismatch" });
    expect(sent).toHaveLength(1);
  });
});

describe("the terms", () => {
  it("are null while they aren't public, and an error stays one", async () => {
    server(() => ({ version: "2026-12-22", sections: [] }));
    expect(await getTerms()).toEqual({ version: "2026-12-22", sections: [] });
    server(() => new Response(JSON.stringify({ detail: "not_available", code: "not_available", params: {} }), { status: 404 }));
    expect(await getTerms()).toBeNull();
    server(() => new Response("", { status: 503 }));
    await expect(getTerms()).rejects.toMatchObject({ status: 503 });
  });

  it("links: a page of ours, or a file of the server's", () => {
    vi.stubEnv("NEXT_PUBLIC_BACKEND_URL", "https://api.example.com");
    expect(["/terms#widerruf", "/billing/documents/terms.pdf"].map(hrefOf)).toEqual([
      "/terms#widerruf",
      "https://api.example.com/billing/documents/terms.pdf",
    ]);
  });
});

describe("the forms", () => {
  it("send names and addresses in the body only; the receipt is a plain link", async () => {
    server(() => ({ kind: "cancel", receipt: "d_1.abc" }));
    const who = { name: "Lena Beispiel", email: "lena@example.com", lang: "de", token: "a".repeat(32) } as const;
    const got = await cancelContract({ ...who, type: "ordinary", end: "soon" });
    await withdrawContract({ ...who, order: "o_1" });
    expect(sent.map((s) => [s.method, s.url])).toEqual([
      ["POST", "https://api.example.com/contract/cancel"],
      ["POST", "https://api.example.com/contract/withdraw"],
    ]);
    expect(sent[0].body).toEqual({ ...who, type: "ordinary", end: "soon" });
    expect(sent[1].body).toEqual({ ...who, order: "o_1" });
    expect(receiptUrl(got)).toBe("https://api.example.com/contract/receipt?t=d_1.abc");
  });
});

describe("our words for the server's", () => {
  const python = (file: string) => readFileSync(new URL(`../../../../backend/${file}`, import.meta.url), "utf8");
  /** The strings of a tuple in a Python file. */
  const tuple = (file: string, name: string) =>
    [...(new RegExp(`^${name} = \\(([\\s\\S]*?)^\\S|^${name} = \\(([\\s\\S]*?)\\)$`, "m").exec(python(file))?.[0] ?? "").matchAll(/^[^#]*?"([a-z_]+)"/gm)].map((m) => m[1]);

  it("every effect of a declaration, every reason a change is blocked", () => {
    expect(tuple("declarations.py", "EFFECTS")).toEqual([...EFFECTS]);
    expect(tuple("plan_change.py", "BLOCKED")).toEqual([...BLOCKED]);
  });

  it("how long a name and a reason may be", () => {
    expect(/^NAME_MAX, REASON_MAX = (\d+), (\d+)$/m.exec(python("declarations.py"))?.slice(1).map(Number)).toEqual([NAME_MAX, REASON_MAX]);
  });
});
