/**
 * The terms that count for paid plans (GET /billing/terms). Apart from
 * ./orders, because /terms is written on the server: nothing in here may
 * bring in React, as lib/api does.
 */
import type { Terms } from "./types";

/**
 * null while they aren't public (404: billing off, nothing on sale yet, a
 * test key): the page keeps the beta's then. Throws when the server doesn't
 * answer. `init`: how long Next keeps the answer, or a tester's sign-in
 * (lib/api authHeaders), who gets them with a test key too.
 */
export async function getTerms(init?: RequestInit): Promise<Terms | null> {
  const r = await fetch(`${process.env.NEXT_PUBLIC_BACKEND_URL}/billing/terms`, init);
  if (r.status === 404) return null;
  if (!r.ok) throw new Error(`terms: ${r.status}`);
  return (await r.json()) as Terms;
}
