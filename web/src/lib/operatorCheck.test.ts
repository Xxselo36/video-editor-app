import { describe, expect, it } from "vitest";
import { imprintOperator, operatorDiffers } from "./operatorCheck";

const VERA = {
  name: "Vera Muster",
  street: "Musterstraße 1",
  postcode: "12345",
  city: "Musterstadt",
  phone: "030 23125 000",
  email: "hallo@example.com",
};
const imprint = imprintOperator(VERA);
const server = { name: "Vera Muster", address: "Musterstraße 1, 12345 Musterstadt", phone: "030 23125 000", email: "hallo@example.com" };

describe("the operator in the imprint and in the contracts", () => {
  it("is the same person, however it is spaced or the number is written", () => {
    expect(operatorDiffers(server, imprint)).toEqual([]);
    expect(operatorDiffers({ ...server, address: "Musterstraße 1,  12345 Musterstadt ", email: "Hallo@example.com" }, imprint)).toEqual([]);
    for (const phone of ["+49 30 23125000", "0049 (0)30 / 23125-000", "+49 (0) 30 23125 000"]) {
      expect(operatorDiffers({ ...server, phone }, imprint), phone).toEqual([]);
    }
  });

  it("says what isn't, with both sides", () => {
    expect(operatorDiffers({ ...server, address: "Neue Gasse 2, 12345 Musterstadt", phone: "030 23125 001" }, imprint)).toEqual([
      { field: "address", imprint: "Musterstraße 1, 12345 Musterstadt", server: "Neue Gasse 2, 12345 Musterstadt" },
      { field: "phone", imprint: "030 23125 000", server: "030 23125 001" },
    ]);
  });

  it("misses a number that only the contracts have, and a placeholder that is still there", () => {
    expect(operatorDiffers(server, imprintOperator({ ...VERA, phone: "" })).map((d) => d.field)).toEqual(["phone"]);
    expect(operatorDiffers(server, imprintOperator({ ...VERA, street: "[Straße und Hausnummer]" })).map((d) => d.field)).toEqual(["address"]);
  });
});
