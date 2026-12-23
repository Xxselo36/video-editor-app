/**
 * Declaring something with one of the two forms (./useSending): the same view
 * of the page sends the same token, so a repeat is the same declaration, and
 * what was declared stands in the form's place (`done`).
 */
import { useState } from "react";
import { refreshMe } from "@/lib/account";
import { getAuthState } from "@/lib/auth";
import { newToken } from "@/lib/selling/ask";
import type { Declared } from "@/lib/selling/types";
import type { Known } from "./receiptText";
import { useSending, type Sending } from "./useSending";

export type FieldName = "name" | "email" | "reason" | "end" | "order";

export function useDeclaration() {
  const [token] = useState(newToken);
  const { submit, ...sending } = useSending<FieldName>();
  const [done, setDone] = useState<{ declared: Declared; known: Known } | null>(null);
  return {
    ...sending,
    token,
    done,
    /** `known`: what the receipt can't take from the answer. */
    async declare(form: HTMLFormElement, known: Known, what: Sending<FieldName, Declared>) {
      const declared = await submit(form, what);
      if (!declared) return;
      setDone({ declared, known });
      // The footer and the account go by it: at once, and again when the
      // server has done its part at Stripe, which comes after its answer.
      // (Signed out it would lead away, to the sign-in page.)
      for (const wait of [0, 5_000]) {
        setTimeout(() => {
          if (getAuthState().signedIn) void refreshMe();
        }, wait);
      }
    },
  };
}
