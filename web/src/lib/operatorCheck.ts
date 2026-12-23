/**
 * Who sells CleoCuts stands in two places: in lib/legal (imprint, privacy
 * policy), and in the server's settings (CLEO_OPERATOR_*,
 * backend/operator_data.py: order page, terms, the notice of the right to
 * withdraw, every contract and mail). They have to say the same; this says
 * where they don't. The owner sees it on the legal pages
 * (components/legal/OperatorCheck).
 */
import { OPERATOR } from "@/lib/legal";
import type { ConfigSelling } from "@/lib/selling/types";

const FIELDS = ["name", "address", "phone", "email"] as const;
export type OperatorField = (typeof FIELDS)[number];
type Operator = Record<OperatorField, string>;

/** The imprint's, in the server's form. */
export const imprintOperator = ({ name, street, postcode, city, phone, email }: Omit<Operator, "address"> & {
  street: string;
  postcode: string;
  city: string;
} = OPERATOR): Operator => ({ name, address: `${street}, ${postcode} ${city}`, phone, email });

// Spaces and capitals say nothing; a phone number is its digits, with the
// country's code or the 0 in its place.
const bare = (field: OperatorField, text: string): string =>
  field === "phone"
    ? text.replace(/^\s*(\+|00)49\s*(\(0\))?/, "0").replace(/\D/g, "")
    : text.trim().replace(/\s+/g, " ").toLowerCase();

/** What differs, with both sides as they are written. */
export function operatorDiffers(
  server: Pick<ConfigSelling["operator"], OperatorField>,
  imprint: Operator = imprintOperator(),
): { field: OperatorField; imprint: string; server: string }[] {
  return FIELDS.filter((f) => bare(f, server[f]) !== bare(f, imprint[f])).map((field) => ({
    field,
    imprint: imprint[field],
    server: server[field],
  }));
}
