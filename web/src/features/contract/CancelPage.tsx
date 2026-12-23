"use client";
/**
 * /cancel, "Verträge hier kündigen" (§ 312k BGB): kind, end, who, and the
 * one button. What was declared then stands in its place (./Receipt).
 */
import { useState, type FormEvent } from "react";
import { useDocumentTitle } from "@/components/DocumentTitle";
import { contractDay, contractToday } from "@/lib/selling/format";
import { REASON_MAX, cancelContract } from "@/lib/selling/forms";
import { screenTitle } from "@/lib/title";
import { dayProblem, isEmail, lastDay } from "./check";
import { nameOf, toCancel } from "./contracts";
import { Choices, Fixed, Select, TextArea, TextInput } from "./fields";
import { FormRoute } from "./FormRoute";
import { BarePage } from "./frame";
import { useSay } from "./messages";
import { Declare, NotSent, WhoFields } from "./parts";
import { Receipt } from "./Receipt";
import { useDeclaration, type FieldName, type Wrong } from "./useDeclaration";
import { useWho } from "./useWho";
import s from "./contract.module.css";

export function CancelPage() {
  return (
    <FormRoute>
      <CancelForm />
    </FormRoute>
  );
}

function CancelForm() {
  const { say, lang } = useSay();
  const who = useWho();
  const it = useDeclaration();
  const [extraordinary, setExtraordinary] = useState(false);
  const [onDay, setOnDay] = useState(false);
  const title = say("cancel.title");
  useDocumentTitle(screenTitle(title));
  if (it.done) return <Receipt {...it.done} />;

  const about = toCancel(who.me);
  const today = contractToday();

  const submit = (e: FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    who.typing();
    const data = new FormData(e.currentTarget);
    const typed = (name: FieldName) => String(data.get(name) ?? "").trim();
    const said = (field: FieldName): string => {
      if (field === "end") {
        return dayProblem(typed("end"), today) === "late"
          ? say("cancel.dateTooFar", { date: contractDay(lastDay(today), lang) })
          : say("cancel.dateInvalid");
      }
      return field === "name" ? say("name.missing") : field === "email" ? say("email.invalid") : say("cancel.reasonMissing");
    };
    const found: Wrong = {
      ...(extraordinary && !typed("reason") && { reason: said("reason") }),
      ...(onDay && dayProblem(typed("end"), today) && { end: said("end") }),
      ...(!who.nameless && !typed("name") && { name: said("name") }),
      ...(!isEmail(typed("email")) && { email: said("email") }),
    };
    const send = () =>
      cancelContract({
        name: typed("name"),
        email: typed("email"),
        type: extraordinary ? "extraordinary" : "ordinary",
        ...(extraordinary && { reason: typed("reason") }),
        end: onDay ? typed("end") : "soon",
        lang,
        token: it.token,
      });
    const known = { orderedAt: who.me?.order?.ordered_at, plan: who.me?.contract?.plan_name };
    void it.declare(e.currentTarget, { found, send, said, known });
  };

  return (
    <BarePage>
      <h1 className={s.title}>{title}</h1>
      <form
        key={who.key}
        className={s.fields}
        noValidate
        aria-busy={it.busy}
        onSubmit={submit}
        onInput={(e) => {
          who.typing();
          it.corrected((e.target as HTMLInputElement).name);
        }}
        data-testid="cancel-form"
      >
        <Fixed label={say("contract")}>{about ? nameOf(about, lang) : say("contract.any")}</Fixed>
        <Choices
          label={say("cancel.kind")}
          name="type"
          defaultValue="ordinary"
          onChange={(e) => setExtraordinary(e.target.value === "extraordinary")}
          options={[
            { value: "ordinary", label: say("cancel.ordinary") },
            { value: "extraordinary", label: say("cancel.extraordinary") },
          ]}
        />
        <TextArea
          label={say("cancel.reason")}
          name="reason"
          hidden={!extraordinary}
          error={it.wrong.reason}
          maxLength={REASON_MAX}
        />
        <Select
          label={say("cancel.end")}
          name="when"
          defaultValue="soon"
          onChange={(e) => setOnDay(e.target.value === "day")}
        >
          <option value="soon">{say("cancel.soon")}</option>
          <option value="day">{say("cancel.onDate")}</option>
        </Select>
        <TextInput
          label={say("cancel.date")}
          name="end"
          type="date"
          min={today}
          max={lastDay(today)}
          hidden={!onDay}
          error={it.wrong.end}
        />
        <WhoFields who={who} wrong={it.wrong} emailLabel={say("cancel.email")} />
        <Declare busy={it.busy}>{say("cancel.go")}</Declare>
      </form>
      {it.failed && <NotSent why={it.failed} />}
    </BarePage>
  );
}
