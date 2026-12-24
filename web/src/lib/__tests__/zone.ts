/** Where the reader of a test file's pages lives: days and times "as it is
 *  here" don't hang on the computer the tests run on. */
import { afterAll, beforeAll } from "vitest";

export function liveIn(zone: string): void {
  const own = process.env.TZ;
  beforeAll(() => {
    process.env.TZ = zone;
  });
  afterAll(() => {
    if (own === undefined) delete process.env.TZ;
    else process.env.TZ = own;
  });
}

/** Somewhere else for a moment. */
export function elsewhere<T>(zone: string, look: () => T): T {
  const own = process.env.TZ;
  process.env.TZ = zone;
  try {
    return look();
  } finally {
    if (own === undefined) delete process.env.TZ;
    else process.env.TZ = own;
  }
}
