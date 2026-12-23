/**
 * Fail fast when the stub on API runs another flavour than E2E_MODE —
 * e.g. an anonymous stub left running (webServer reuses it locally)
 * under an auth run. A stub left with the closed beta's settings, or selling
 * (an interrupted run: Stub.config puts it back after each test), is reset, so
 * every run starts with them off.
 */
import { ACCOUNTS, API, MODE } from "./env";
import type { StubInfo } from "./fixtures";

export default async function globalSetup(): Promise<void> {
  const r = await fetch(`${API}/_test/info`);
  if (!r.ok) throw new Error(`${API}/_test/info answered ${r.status}: is ${API} the stub backend?`);
  const info = (await r.json()) as StubInfo;
  if (info.auth_test !== ACCOUNTS || info.r2 !== (MODE === "r2")) {
    throw new Error(
      `The stub on ${API} runs auth_test=${info.auth_test} r2=${info.r2}, not E2E_MODE=${MODE}. ` +
        "Stop it (and the web server on the same run) or use other ports (E2E_STUB_PORT / E2E_WEB_PORT).",
    );
  }
  const { access_gate, cost_guard, owner_configured } = info.phase2;
  if (access_gate !== "off" || cost_guard !== "off" || owner_configured || info.selling.on) {
    const reset = await fetch(`${API}/_test/config`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ reset: true }),
    });
    if (!reset.ok) throw new Error(`${API}: its settings couldn't be reset (${reset.status})`);
  }
}
