/**
 * Stands in the place of Clerk's only server action (next.config.ts), which
 * empties Next's cache of pages rendered for whoever was signed in. Ours are
 * the same for everybody and ask the backend, so there is nothing to empty:
 * the site has no server action, and signing in doesn't wait for one.
 */
export async function invalidateCacheAction(): Promise<void> {}
