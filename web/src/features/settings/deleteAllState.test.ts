// "Alle meine Projekte löschen": what the row offers (./deleteAllState).
// Without an account the count is this browser's list at once — never
// "No projects to delete." while its projects' first status check is still
// out (review SR-1); with an account it waits for the account's list, and
// says so when that list didn't load.
import { describe, expect, it } from "vitest";
import { deleteAllIds, deleteAllRowState } from "./deleteAllState";

describe("the delete-all row", () => {
  it("without an account: this browser's projects, before any status answered", () => {
    expect(deleteAllRowState({ accounts: false, ready: false, serverLoaded: false, count: 2 })).toBe("ready");
    expect(deleteAllRowState({ accounts: false, ready: false, serverLoaded: false, count: 0 })).toBe("none");
    expect(deleteAllRowState({ accounts: false, ready: true, serverLoaded: false, count: 0 })).toBe("none");
  });

  it("with an account: waits for its list, says when it didn't load, counts once it did", () => {
    expect(deleteAllRowState({ accounts: true, ready: false, serverLoaded: false, count: 3 })).toBe("wait");
    expect(deleteAllRowState({ accounts: true, ready: true, serverLoaded: false, count: 3 })).toBe("listFailed");
    expect(deleteAllRowState({ accounts: true, ready: true, serverLoaded: true, count: 0 })).toBe("none");
    expect(deleteAllRowState({ accounts: true, ready: true, serverLoaded: true, count: 3 })).toBe("ready");
  });

  it("the ids: on screen and in this browser's list (uploads too), each once", () => {
    expect(deleteAllIds([], ["job-a", "upl-1"])).toEqual(["job-a", "upl-1"]);
    expect(deleteAllIds(["job-a", "job-b"], ["job-a", "upl-1"])).toEqual(["job-a", "job-b", "upl-1"]);
  });
});
