/**
 * What Clerk's own profile ("Manage account" in its menu) doesn't offer here
 * (./ClerkShell):
 *
 * - Deleting the account. There it would only take the sign-in: a plan would
 *   run on and be charged, projects and videos would stay. Ours does all of
 *   it (features/settings/DeleteAccount).
 * - A password. Signing in is a code by e-mail, so nothing asks for one.
 *
 * Hidden by the ids Clerk names its sections with for styling. A version that
 * calls them something else doesn't typecheck, and fails clerkProfile.test.ts.
 * The second lock are two switches in Clerk's dashboard (DEPLOY.md 7.6).
 */
import type { ProfileSectionId } from "@clerk/nextjs/types";

export const NOT_IN_PROFILE = ["danger", "password"] as const satisfies readonly ProfileSectionId[];

/** For `appearance.elements`. */
export const PROFILE_ELEMENTS = Object.fromEntries(NOT_IN_PROFILE.map((id) => [`profileSection__${id}`, { display: "none" }]));
