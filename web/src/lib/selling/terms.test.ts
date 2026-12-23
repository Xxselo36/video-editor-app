// The terms as a page on the server asks for them.
import { afterEach, expect, it, vi } from "vitest";
import { getTerms } from "./terms";

function server(status: number, body = "") {
  vi.stubEnv("NEXT_PUBLIC_BACKEND_URL", "https://api.example.com");
  const fetched = vi.fn(async () => new Response(body, { status }));
  vi.stubGlobal("fetch", fetched);
  return fetched;
}
afterEach(() => {
  vi.unstubAllGlobals();
  vi.unstubAllEnvs();
});

it("are what the server says, kept for as long as the page wants", async () => {
  const fetched = server(200, JSON.stringify({ version: "2026-12-22", sections: [] }));
  expect(await getTerms({ next: { revalidate: 300 } })).toEqual({ version: "2026-12-22", sections: [] });
  expect(fetched).toHaveBeenCalledWith("https://api.example.com/billing/terms", { next: { revalidate: 300 } });
});

it("are null while they aren't public; no answer isn't that", async () => {
  server(404, JSON.stringify({ detail: "billing_disabled", code: "billing_disabled", params: {} }));
  expect(await getTerms()).toBeNull();
  server(503);
  await expect(getTerms()).rejects.toThrow("terms: 503");
});
