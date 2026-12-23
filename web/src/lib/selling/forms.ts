/**
 * "Vertrag kündigen" and "Vertrag widerrufen" (backend/contract_api.py). Both
 * work signed out, and then never say whether there is a contract: the answer
 * is always `in_mail`. Names and addresses go in the body, never in a URL.
 *
 * A field that isn't right is refused with invalid_payload (`params.field`:
 * name, email, type, reason, end, order); more than ten declarations an hour
 * from one place with too_many_requests (`retryAfter`).
 */
import { backendUrl } from "@/lib/api";
import { ask, post } from "./ask";
import type { CancelForm, Declared, WithdrawForm } from "./types";

/** What the fields may hold (backend/declarations.py). */
export const NAME_MAX = 100;
export const REASON_MAX = 1000;

/** "Jetzt kündigen" */
export const cancelContract = (form: CancelForm) => ask<Declared>("/contract/cancel", post(form));
/** "Widerruf bestätigen" */
export const withdrawContract = (form: WithdrawForm) => ask<Declared>("/contract/withdraw", post(form));

/** What was declared, as a PDF: a plain link, it needs no sign-in. */
export const receiptUrl = ({ receipt }: Pick<Declared, "receipt">): string =>
  `${backendUrl()}/contract/receipt?t=${encodeURIComponent(receipt)}`;
