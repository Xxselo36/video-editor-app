/**
 * An account of test auth (NEXT_PUBLIC_AUTH_TEST=1, lib/auth AUTH_TEST;
 * the backend needs CLEO_AUTH_TEST=1): how MockAuthProvider keeps it as
 * the "session" in localStorage, and the X-Test-User value it goes to the
 * backend with. No React, nothing of the app: the e2e fixture signedIn()
 * (e2e/support/fixtures.ts) writes and sends the same.
 */
export const TEST_USER_KEY = "cleocuts.testUser.v1";

export const TEST_PLANS = ["starter", "pro", "studio"] as const;

export type TestUser = {
  id: string;
  /** Overrides the account's plan ("none": no plan). */
  plan?: string | null;
  /** The account's primary address. The backend takes it as verified, so
   *  it is the owner when CLEO_OWNER_EMAILS names it and in the beta when
   *  the beta list does. Placeholders only (example.com, *.test). */
  email?: string | null;
};

const ID = /^[A-Za-z0-9_.:@-]{1,128}$/;
/** An address the header can carry: printable ASCII with an "@", no ";"
 *  (it ends the header's part). Whether it is one is the backend's to say. */
const EMAIL = /^[!-:<-~]+@[!-:<-~]+$/;

export function isTestUser(u: unknown): u is TestUser {
  if (!u || typeof u !== "object") return false;
  const { id, email } = u as { id?: unknown; email?: unknown };
  return typeof id === "string" && ID.test(id) && (!email || (typeof email === "string" && EMAIL.test(email)));
}

/** `<id>[;plan=<plan>][;email=<address>]` (backend/auth.py _test_user). */
export function testUserHeader(u: TestUser): string {
  return [u.id, u.plan ? `plan=${u.plan}` : "", u.email ? `email=${u.email}` : ""].filter(Boolean).join(";");
}
