// The owner's calls for contracts: what goes where, what a refusal keeps, and
// that our words for the list are the server's.
import { readFileSync } from "node:fs";
import { afterEach, describe, expect, it, vi } from "vitest";
import * as account from "@/lib/account";
import { act, caseNow, deleteAccount, enterDeclaration, getCases, giveExport, giveMinutes, setSale } from "./contracts";
import { CASE_ACTIONS, NEEDS, SALE_HINTS, SALE_MISSING } from "./types";

let sent: { path: string; method: string; body: unknown }[] = [];

function server(body: unknown, status = 200) {
  vi.stubEnv("NEXT_PUBLIC_BACKEND_URL", "https://api.example.com");
  sent = [];
  vi.stubGlobal("fetch", async (url: string, init: RequestInit = {}) => {
    sent.push({
      path: url.replace("https://api.example.com", ""),
      method: init.method ?? "GET",
      body: init.body ? JSON.parse(init.body as string) : undefined,
    });
    return new Response(JSON.stringify(body), { status });
  });
}
afterEach(() => {
  vi.unstubAllGlobals();
  vi.unstubAllEnvs();
});

describe("the owner's calls", () => {
  it("the list, with the time it is from", async () => {
    server({ cases: [], open: 2, strangers: 1 });
    const got = await getCases("open");
    expect(got).toMatchObject({ cases: [], open: 2, strangers: 1 });
    expect(Math.abs(Date.parse(got.as_of) - Date.now())).toBeLessThan(5000);
    server({ detail: "ok" });
    await expect(getCases("recent")).rejects.toThrow("unknown answer");
    expect(sent[0].path).toBe("/admin/contracts?view=recent");
  });

  it("a case, a letter, minutes, an export, an account: addresses in the body only", async () => {
    server({ credits: [], exports_left: 1, done: true });
    await act("d_1", "end_now", { amount: 2032, note: "angerufen" });
    await act("d_2", "dismiss");
    const who = { name: "Lena Beispiel", email: "lena@example.com", lang: "de", token: "a".repeat(32) } as const;
    await enterDeclaration({ kind: "withdraw", received_on: "2026-12-22", ...who });
    expect(await giveMinutes("user_1", 30, "now", "Ausfall", who.token)).toEqual([]);
    expect(await giveExport("job1", who.token)).toBe(1);
    expect((await deleteAccount("user_1")).done).toBe(true);
    await setSale(false);
    expect(sent.map((s) => [s.path, s.body])).toEqual([
      ["/admin/contracts/act", { id: "d_1", action: "end_now", amount: 2032, note: "angerufen" }],
      ["/admin/contracts/act", { id: "d_2", action: "dismiss" }],
      ["/admin/contracts/enter", { kind: "withdraw", received_on: "2026-12-22", ...who }],
      ["/admin/credits/minutes", { user_id: "user_1", minutes: 30, period: "now", reason: "Ausfall", token: who.token }],
      ["/admin/credits/export", { job_id: "job1", token: who.token }],
      ["/admin/accounts/delete", { user_id: "user_1", confirm: true }],
      ["/admin/sale", { open: false }],
    ]);
  });

  it("how a case stands now, null when nobody can say", async () => {
    const handled_at = "2026-12-23T10:00:00Z";
    server({ cases: [{ id: "d_1", handled_at }, { id: "d_2", handled_at: null }], open: 1, strangers: 0 });
    expect(await caseNow("d_1")).toMatchObject({ handled_at });
    expect(await caseNow("d_2")).toMatchObject({ handled_at: null });
    expect(await caseNow("d_3")).toBeNull();
    server({ detail: "server_error", code: "server_error", params: {} }, 500);
    expect(await caseNow("d_1")).toBeNull();
  });

  it("a refusal keeps its code and field; a 404 asks who this is", async () => {
    const asked = vi.spyOn(account, "refreshMe").mockResolvedValue(null);
    server({ detail: { code: "invalid_payload", field: "amount", max: 2999 }, code: "invalid_payload", params: { field: "amount", max: 2999 } }, 400);
    await expect(act("d_1", "end_now", { amount: 9999 })).rejects.toMatchObject({ code: "invalid_payload", params: { field: "amount", max: 2999 } });
    server({ detail: "conflict", code: "conflict", params: {} }, 409);
    await expect(act("d_1", "retry")).rejects.toMatchObject({ status: 409, code: "conflict" });
    expect(asked).not.toHaveBeenCalled();
    server({ detail: "not_found", code: "not_found", params: {} }, 404);
    await expect(getCases("open")).rejects.toMatchObject({ status: 404 });
    expect(asked).toHaveBeenCalledOnce();
  });
});

describe("the server's words", () => {
  const source = (file: string) => readFileSync(new URL(`../../../../backend/${file}`, import.meta.url), "utf8");
  const python = source("declarations.py");
  const strings = (source: string | undefined) => [...(source ?? "").matchAll(/"([a-z_]+)"/g)].map((m) => m[1]);

  it("every reason a case is on the list", () => {
    // (Read from backend/declarations.py, so a new one fails here first.)
    expect(strings(/^NEEDS = \(([\s\S]*?)\)$/m.exec(python)?.[1])).toEqual([...NEEDS]);
  });

  it("everything the sale can still lack", () => {
    expect(strings(/^SALE_MISSING = \(([\s\S]*?)\)$/m.exec(source("orders.py"))?.[1])).toEqual([...SALE_MISSING]);
  });

  it("everything that is worth doing beside it", () => {
    expect(strings(/^SALE_HINTS = \(([\s\S]*?)\)$/m.exec(source("orders.py"))?.[1])).toEqual([...SALE_HINTS]);
  });

  it("why nothing was ended for a customer who can sign in again", () => {
    expect(python).toContain('refuse(409, "sign_in_back")');
    expect(python).toContain('refuse(502, "clerk_unavailable")');
  });

  it("every button", () => {
    expect(strings(/^_ACT = \{([\s\S]*?)\}$/m.exec(python)?.[1]).sort()).toEqual([...CASE_ACTIONS].sort());
  });
});
