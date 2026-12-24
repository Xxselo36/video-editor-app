"use client";
/**
 * A withdrawal or a cancellation that came by letter, by e-mail or through
 * Link's support, entered as if it had been sent with our own form on the day
 * it arrived; a cancellation has the fields of the page to cancel on. What is
 * typed stays until the server has taken it.
 */
import { useEffect, useRef, useState } from "react";
import { TextField } from "@/components/ui/TextField";
import { CancelFields } from "@/features/contract/CancelFields";
import { howItEnds, wrongEnd } from "@/features/contract/check";
import { SAY } from "@/features/contract/messages";
import { useSending } from "@/features/contract/useSending";
import { newToken, outcomeUnknown } from "@/lib/selling/ask";
import { contractToday } from "@/lib/selling/format";
import { NAME_MAX } from "@/lib/selling/forms";
import { enterDeclaration } from "../contracts";
import { PlaceForm, Segments } from "../forms";
import { useDashboard, useStrings } from "../parts";
import { arrivalDays, letterOf, wrongIn, type LetterField } from "../typed";
import type { Entered } from "../types";

export function EnterForm({ onClose, onEntered }: { onClose: () => void; onEntered: () => void }) {
  const { t, lang } = useStrings();
  const { store } = useDashboard();
  const form = useRef<HTMLFormElement>(null);
  // One letter, however often it is sent.
  const [token] = useState(newToken);
  const [today] = useState(() => contractToday());
  const [kind, setKind] = useState<Entered["kind"]>("withdraw");
  const it = useSending<LetterField>();

  useEffect(() => store.contracts.hold(), [store]);

  const send = async () => {
    if (!form.current) return;
    const data = new FormData(form.current);
    const letter = letterOf(data, token);
    const now = contractToday();
    const entered = await it.submit(form.current, {
      found: wrongIn(letter, now),
      said: {
        received_on: () => t("enter.dayWrong"),
        name: () => t("enter.nameMissing"),
        email: () => t("enter.emailWrong"),
        reason: () => wrongEnd("reason", howItEnds(data), now, SAY[lang], lang),
        end: () => wrongEnd("end", howItEnds(data), now, SAY[lang], lang),
      },
      send: () => enterDeclaration(letter),
    });
    if (entered) onEntered();
  };

  return (
    <PlaceForm
      ref={form}
      title={t("enter.open")}
      columns={4}
      yes={t("enter.button")}
      busy={it.busy}
      failed={it.failed === null ? null : t(outcomeUnknown(it.failed) ? "c.fail.unsure" : "actionFailed")}
      onInput={it.corrected}
      onSend={() => void send()}
      onCancel={onClose}
      testId="admin-enter-form"
    >
      <Segments
        label={t("enter.what")}
        name="kind"
        value={kind}
        options={[
          ["withdraw", t("contracts.withdrawal")],
          ["cancel", t("contracts.cancellation")],
        ]}
        onChange={setKind}
      />
      <TextField name="received_on" type="date" {...arrivalDays(today)} label={t("enter.day")} hint={t("enter.dayHint")} error={it.wrong.received_on} />
      <TextField name="name" label={t("enter.name")} maxLength={NAME_MAX} autoComplete="off" error={it.wrong.name} />
      <TextField
        name="email"
        type="email"
        label={t("enter.email")}
        hint={t("enter.emailHint")}
        autoComplete="off"
        autoCapitalize="none"
        autoCorrect="off"
        spellCheck={false}
        error={it.wrong.email}
      />
      {kind === "cancel" && <CancelFields first={today} wrong={it.wrong} />}
    </PlaceForm>
  );
}
