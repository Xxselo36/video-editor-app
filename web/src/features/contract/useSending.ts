/**
 * Sending a form: one at a time, a second tap does nothing. What the page or
 * the server finds wrong goes to its field, the focus to the first of them;
 * whatever else fails, the form stays as it was filled in.
 */
import { useRef, useState } from "react";
import { flushSync } from "react-dom";
import { focusWrong } from "@/components/ui/field";
import { refusedWith } from "@/lib/selling/ask";

export type Sending<Field extends string, T> = {
  /** What the page itself finds wrong. */
  found: Field[];
  /** The words for a field that is refused, by the page or by the server. */
  said: Partial<Record<Field, () => string>>;
  send: () => Promise<T>;
};

/** The fields are named as the server names them (params.field of
 *  invalid_payload). */
export function useSending<Field extends string>() {
  const [wrong, setWrong] = useState<Partial<Record<Field, string>>>({});
  const [busy, setBusy] = useState(false);
  /** What it failed with, when that isn't about a field. */
  const [failed, setFailed] = useState<unknown>(null);
  const sending = useRef(false);

  return {
    wrong,
    busy,
    failed,
    /** The answer, or null. */
    async submit<T>(form: HTMLFormElement, { found, said, send }: Sending<Field, T>): Promise<T | null> {
      if (sending.current) return null;
      const refuse = (fields: Field[]) => {
        // The errors first, or there is nothing to go to yet.
        const words = Object.fromEntries(fields.map((f) => [f, said[f]?.()]));
        flushSync(() => setWrong(words as Partial<Record<Field, string>>));
        focusWrong(form);
        return null;
      };
      setFailed(null);
      if (found.length) return refuse(found);
      sending.current = true;
      setWrong({});
      setBusy(true);
      try {
        return await send();
      } catch (e) {
        const field = refusedWith(e, "invalid_payload") ? (e.params.field as Field) : undefined;
        if (field && said[field]) return refuse([field]);
        setFailed(e);
        return null;
      } finally {
        sending.current = false;
        setBusy(false);
      }
    },
    /** A field that is being corrected isn't wrong any more. */
    corrected(e: { target: EventTarget }) {
      const { name } = e.target as HTMLInputElement;
      if (name in wrong) setWrong({ ...wrong, [name]: undefined });
    },
  };
}
