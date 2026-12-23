"use client";
/**
 * A withdrawal or a cancellation that came by letter, by e-mail or through
 * Link's support, entered as if it had been sent with our own form on the day
 * it arrived. What is typed stays until the server has taken it.
 */
import { useEffect, useRef, useState } from "react";
import { TextField } from "@/components/ui/TextField";
import { newToken, Refusal } from "@/lib/selling/ask";
import { contractToday } from "@/lib/selling/format";
import { NAME_MAX, REASON_MAX } from "@/lib/selling/forms";
import { enterDeclaration } from "../contracts";
import { Choices, PlaceForm, Segments, TextArea } from "../forms";
import type { AdminKey } from "../messages";
import { useDashboard, useStrings } from "../parts";
import { arrivalDays, entered, letterField, LETTER_FIELDS, wrongIn, type Letter, type LetterField } from "../typed";

export function EnterForm({ onClose, onEntered }: { onClose: () => void; onEntered: () => void }) {
  const { t } = useStrings();
  const { store } = useDashboard();
  const form = useRef<HTMLFormElement>(null);
  // One letter, however often it is sent.
  const [token] = useState(newToken);
  const [today] = useState(() => contractToday());
  const [kind, setKind] = useState<Letter["kind"]>("withdraw");
  const [type, setType] = useState<Letter["type"]>("ordinary");
  const [end, setEnd] = useState<"soon" | "date">("soon");
  const [wrong, setWrong] = useState<Partial<Record<LetterField, AdminKey>>>({});
  const [failed, setFailed] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => store.contracts.hold(), [store]);

  const field = (name: LetterField) => form.current?.querySelector<HTMLInputElement | HTMLTextAreaElement>(`[name="${name}"]`);
  const refuse = (fields: Partial<Record<LetterField, AdminKey>>) => {
    setWrong(fields);
    const first = LETTER_FIELDS.find((name) => fields[name]);
    if (first) field(first)?.focus();
  };
  const clear = (name: LetterField) => () => {
    if (wrong[name]) setWrong({ ...wrong, [name]: undefined });
  };

  const send = async () => {
    const typed = (name: LetterField) => field(name)?.value ?? "";
    const letter: Letter = { kind, type, soon: end === "soon", day: typed("day"), name: typed("name"), email: typed("email"), reason: typed("reason"), date: typed("date") };
    setFailed(null);
    const mistakes = wrongIn(letter, contractToday());
    refuse(mistakes);
    if (Object.keys(mistakes).length) return;
    setBusy(true);
    try {
      await enterDeclaration(entered(letter, token));
      onEntered();
    } catch (e) {
      const at = e instanceof Refusal && e.code === "invalid_payload" ? letterField(e.params.field) : null;
      if (at) refuse({ [at]: WRONG[at] });
      else setFailed(t("actionFailed"));
      setBusy(false);
    }
  };
  const error = (name: LetterField) => (wrong[name] ? t(wrong[name]) : null);

  return (
    <PlaceForm ref={form} title={t("enter.open")} columns={4} yes={t("enter.button")} busy={busy} failed={failed} onSend={() => void send()} onCancel={onClose} testId="admin-enter-form">
      <Segments
        label={t("enter.what")}
        value={kind}
        options={[
          ["withdraw", t("contracts.withdrawal")],
          ["cancel", t("contracts.cancellation")],
        ]}
        onChange={setKind}
      />
      <TextField name="day" type="date" {...arrivalDays(today)} label={t("enter.day")} hint={t("enter.dayHint")} error={error("day")} onInput={clear("day")} />
      <TextField name="name" label={t("enter.name")} maxLength={NAME_MAX} autoComplete="off" error={error("name")} onInput={clear("name")} />
      <TextField
        name="email"
        type="email"
        label={t("enter.email")}
        hint={t("enter.emailHint")}
        autoComplete="off"
        autoCapitalize="none"
        autoCorrect="off"
        spellCheck={false}
        error={error("email")}
        onInput={clear("email")}
      />
      {kind === "cancel" && (
        <>
          <Choices
            label={t("enter.kind")}
            value={type}
            options={[
              { value: "ordinary", text: t("enter.ordinary") },
              { value: "extraordinary", text: t("enter.extraordinary") },
            ]}
            onChange={setType}
          />
          {type === "extraordinary" && <TextArea name="reason" label={t("enter.reason")} maxLength={REASON_MAX} error={error("reason")} onInput={clear("reason")} />}
          <Segments
            label={t("enter.end")}
            value={end}
            options={[
              ["soon", t("enter.soon")],
              ["date", t("enter.onDate")],
            ]}
            onChange={setEnd}
          />
          {end === "date" && <TextField name="date" type="date" min={today} label={t("enter.date")} error={error("date")} onInput={clear("date")} />}
        </>
      )}
    </PlaceForm>
  );
}

/** What a field the server refuses is told. */
const WRONG: Record<LetterField, AdminKey> = {
  day: "enter.dayWrong",
  name: "enter.nameMissing",
  email: "enter.emailWrong",
  reason: "enter.reasonMissing",
  date: "enter.dateWrong",
};
