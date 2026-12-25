// Where the Content-Security-Policy (next.config.ts) lets the browser load
// media from and send uploads to: our backend and our own storage.
import { afterEach, describe, expect, it, vi } from "vitest";

/** The policy of a build with these settings, by directive. */
async function policy(env: Record<string, string>): Promise<Record<string, string[]>> {
  vi.resetModules();
  for (const name of ["R2_ACCOUNT_ID", "CSP_MEDIA_ORIGINS", "NEXT_PUBLIC_CLERK_PUBLISHABLE_KEY"]) vi.stubEnv(name, "");
  vi.stubEnv("NEXT_PUBLIC_BACKEND_URL", "https://api.example.com");
  for (const [name, value] of Object.entries(env)) vi.stubEnv(name, value);
  const { default: config } = await import("../../next.config");
  const all = (await config.headers!()).find((r) => r.source === "/:path*")!.headers;
  const csp = all.find((h) => h.key === "Content-Security-Policy")!.value;
  return Object.fromEntries(csp.split("; ").map((d) => [d.split(" ")[0], d.split(" ").slice(1)]));
}

const MEDIA = ["img-src", "media-src", "connect-src"];
const ACCOUNT = "0123456789abcdef0123456789abcdef";
const storage = (sources: string[]) => sources.filter((s) => s.includes("cloudflarestorage"));

afterEach(() => vi.unstubAllEnvs());

describe("the Content-Security-Policy", () => {
  it("names our own storage when the build knows its account", async () => {
    for (const id of [ACCOUNT, ` ${ACCOUNT}\n`]) {
      const csp = await policy({ R2_ACCOUNT_ID: id });
      for (const d of MEDIA) expect(storage(csp[d]), d).toEqual([`https://${ACCOUNT}.r2.cloudflarestorage.com`]);
    }
  });

  it("without it (a preview, a test) Cloudflare's, and nothing else is lost", async () => {
    const known = await policy({ R2_ACCOUNT_ID: ACCOUNT, CSP_MEDIA_ORIGINS: "media.example.com" });
    const unknown = await policy({ CSP_MEDIA_ORIGINS: "media.example.com" });
    for (const d of MEDIA) expect(storage(unknown[d]), d).toEqual(["https://*.r2.cloudflarestorage.com"]);
    const rest = (csp: Record<string, string[]>) => Object.entries(csp).map(([d, sources]) => [d, sources.filter((s) => !storage([s]).length)]);
    expect(rest(known)).toEqual(rest(unknown));
    for (const d of MEDIA) expect(known[d], d).toEqual(expect.arrayContaining(["https://api.example.com", "https://media.example.com"]));
  });

  it("a build with something else in its place stops, and says what belongs there", async () => {
    for (const id of ["https://x.r2.cloudflarestorage.com", "cleocuts-media", ACCOUNT.slice(1)]) {
      await expect(policy({ R2_ACCOUNT_ID: id })).rejects.toThrow("32 characters of the Cloudflare Account ID");
    }
  });
});
