// A test-auth account's X-Test-User value (backend/auth.py _test_user
// reads it) and which stored "sessions" count as one.
import { describe, expect, it } from "vitest";
import { isTestUser, testUserHeader } from "./testUser";

describe("testUserHeader", () => {
  it("the id, then only what the account has", () => {
    expect(testUserHeader({ id: "u1" })).toBe("u1");
    expect(testUserHeader({ id: "u1", plan: null, email: null })).toBe("u1");
    expect(testUserHeader({ id: "u1", plan: "pro" })).toBe("u1;plan=pro");
    expect(testUserHeader({ id: "u1", email: "u1@example.com" })).toBe("u1;email=u1@example.com");
    expect(testUserHeader({ id: "u1", plan: "none", email: "u1+x@example.com" })).toBe("u1;plan=none;email=u1+x@example.com");
  });
});

describe("isTestUser", () => {
  it("an id the backend takes, with or without an address", () => {
    expect(isTestUser({ id: "e2e_iphone-auth_owner_r0_x0" })).toBe(true);
    expect(isTestUser({ id: "u1", plan: "pro", email: null })).toBe(true);
    expect(isTestUser({ id: "u1", email: "u1@example.com" })).toBe(true);
  });

  it("anything else is nobody: no object, a bad id, an address the header can't carry", () => {
    for (const bad of [null, undefined, "u1", {}, { id: "" }, { id: "a b" }, { id: 7 }, { id: "a;plan=pro" }]) {
      expect(isTestUser(bad), JSON.stringify(bad)).toBe(false);
    }
    for (const email of ["no address", "a@example.com;plan=pro", "a b@example.com", "ä@example.com", "a@", 7]) {
      expect(isTestUser({ id: "u1", email }), String(email)).toBe(false);
    }
  });
});
