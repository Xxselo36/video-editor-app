/**
 * Sending a form: one at a time, a second tap does nothing. What the page or
 * the server finds wrong goes to its field, the focus to the first of them;
 * whatever else fails, the form stays as it was filled in. A press never ends
 * in silence: what the server refuses and the page has no field for has
 * failed, too.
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
  /** What the page has to show before a refused field is there. */
  onRefused?: (fields: Field[]) => void;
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
    async submit<T>(form: HTMLFormElement, { found, said, onRefused, send }: Sending<Field, T>): Promise<T | null> {
      if (sending.current) return null;
      const refuse = (fields: Field[]) => {
        // The errors first, or there is nothing to go to yet.
        const words = Object.fromEntries(fields.map((f) => [f, said[f]?.()]));
        flushSync(() => {
          onRefused?.(fields);
          setWrong(words as Partial<Record<Field, string>>);
        });
        return focusWrong(form);
      };
      setFailed(null);
      if (found.length) {
        refuse(found);
        return null;
      }
      sending.current = true;
      setWrong({});
      setBusy(true);
      try {
        return await send();
      } catch (e) {
        const field = refusedWith(e, "invalid_payload") ? (e.params.field as Field) : undefined;
        if (!(field && said[field] && refuse([field]))) setFailed(e);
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
