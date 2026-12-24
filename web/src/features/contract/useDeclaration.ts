/**
 * Declaring something with one of the two forms (./useSending): the same view
 * of the page sends the same token, so a repeat is the same declaration, and
 * what was declared stands in the form's place (`done`). There it stays for
 * this entry of the tab's history: loaded again or come back to, the page is
 * never a fresh form whose button is about the next contract.
 */
import { useState } from "react";
import { refreshMe } from "@/lib/account";
import { getAuthState } from "@/lib/auth";
import { newToken } from "@/lib/selling/ask";
import type { Declared } from "@/lib/selling/types";
import type { Known } from "./receiptText";
import { useSending, type Sending } from "./useSending";

export type FieldName = "name" | "email" | "reason" | "end" | "order";

type Done = { declared: Declared; known: Known };

const KEPT = "cleocuts.receipt";

/** Whose browser this is, null: nobody is signed in. */
const signedInAs = () => {
  const { signedIn, userId } = getAuthState();
  return signedIn ? userId : null;
};

function keep(done: Done): void {
  try {
    window.history.replaceState({ ...window.history.state, [KEPT]: { ...done, by: signedInAs() } }, "");
  } catch {
    /* it stands on the page all the same */
  }
}

/** The receipt this entry has, for whoever made it alone. (Where the sign-in
 *  isn't known yet, better the receipt than the form.) */
function kept(kind: Declared["kind"]): Done | null {
  const it = window.history.state?.[KEPT] as (Done & { by: string | null }) | undefined;
  const { loaded, failed } = getAuthState();
  const theirs = it?.by === signedInAs() || !(loaded || failed);
  return it?.declared.kind === kind && theirs ? { declared: it.declared, known: it.known } : null;
}

export function useDeclaration(kind: Declared["kind"]) {
  const [token] = useState(newToken);
  const { submit, ...sending } = useSending<FieldName>();
  const [done, setDone] = useState(() => kept(kind));
  return {
    ...sending,
    token,
    done,
    /** `known`: what the receipt can't take from the answer. */
    async declare(form: HTMLFormElement, known: Known, what: Sending<FieldName, Declared>) {
      const declared = await submit(form, what);
      if (!declared) return;
      keep({ declared, known });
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
