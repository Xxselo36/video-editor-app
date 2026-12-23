/**
 * Sending a declaration: one at a time, a second tap does nothing, and the
 * same view of the page sends the same token, so a repeat is the same
 * declaration. What the page or the server finds wrong goes to its field,
 * the focus to the first of them; whatever else fails, the form stays as it
 * was filled in.
 */
import { useRef, useState } from "react";
import { flushSync } from "react-dom";
import { refreshMe } from "@/lib/account";
import { getAuthState } from "@/lib/auth";
import { newToken, refusedWith } from "@/lib/selling/ask";
import type { Declared } from "@/lib/selling/types";
import type { Known } from "./receipt";

export type FieldName = "name" | "email" | "reason" | "end" | "order";
export type Wrong = Partial<Record<FieldName, string>>;

export function useDeclaration() {
  const [token] = useState(newToken);
  const [wrong, setWrong] = useState<Wrong>({});
  const [busy, setBusy] = useState(false);
  const [failed, setFailed] = useState<"failed" | "tooMany" | null>(null);
  const [done, setDone] = useState<{ declared: Declared; known: Known } | null>(null);
  const sending = useRef(false);

  const refuse = (form: HTMLFormElement, found: Wrong) => {
    // The errors first, or there is nothing to go to yet.
    flushSync(() => setWrong(found));
    form.querySelector<HTMLElement>(":is(input, select, textarea)[data-wrong]")?.focus();
  };

  return {
    token,
    wrong,
    busy,
    failed,
    done,
    /** `found`: what the page itself sees; `said`: its words for a field the
     *  server refuses; `known`: what the receipt can't take from the answer. */
    async declare(
      form: HTMLFormElement,
      { found, send, said, known }: {
        found: Wrong;
        send: () => Promise<Declared>;
        said: (field: FieldName) => string;
        known: Known;
      },
    ) {
      if (sending.current) return;
      setFailed(null);
      if (Object.keys(found).length) return refuse(form, found);
      sending.current = true;
      setWrong({});
      setBusy(true);
      try {
        const declared = await send();
        setDone({ declared, known });
        // The footer and the account go by it: at once, and again when the
        // server has done its part at Stripe, which comes after its answer.
        // (Signed out it would lead away, to the sign-in page.)
        for (const wait of [0, 5_000]) {
          setTimeout(() => {
            if (getAuthState().signedIn) void refreshMe();
          }, wait);
        }
      } catch (e) {
        const field = refusedWith(e, "invalid_payload") && e.params.field;
        if (field && FIELDS.has(field)) refuse(form, { [field]: said(field as FieldName) });
        else setFailed(refusedWith(e, "too_many_requests") ? "tooMany" : "failed");
      } finally {
        sending.current = false;
        setBusy(false);
      }
    },
    /** A field that is being corrected isn't wrong any more. */
    corrected(name: string) {
      if (name in wrong) setWrong({ ...wrong, [name]: undefined });
    },
  };
}

const FIELDS: ReadonlySet<string> = new Set<FieldName>(["name", "email", "reason", "end", "order"]);
