"use client";
/**
 * /cancel, "Verträge hier kündigen" (§ 312k BGB): kind, end, who, and the
 * one button. What was declared then stands in its place (./Receipt).
 */
import type { FormEvent } from "react";
import { useDocumentTitle } from "@/components/DocumentTitle";
import { contractToday } from "@/lib/selling/format";
import { cancelContract } from "@/lib/selling/forms";
import { screenTitle } from "@/lib/title";
import { CancelFields } from "./CancelFields";
import { howItEnds, whoIs, wrongEnd, wrongEnds, wrongWho } from "./check";
import { nameOf, toCancel } from "./contracts";
import { FormRoute } from "./FormRoute";
import { BarePage } from "./frame";
import { useSay } from "./messages";
import { Declare, Fixed, NotSent, WhoFields } from "./parts";
import { Receipt } from "./Receipt";
import { knownOf } from "./receiptText";
import { useDeclaration } from "./useDeclaration";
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
  const title = say("cancel.title");
  useDocumentTitle(screenTitle(title));
  if (it.done) return <Receipt {...it.done} />;

  const about = toCancel(who.me);
  const today = contractToday();

  const submit = (e: FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    who.typing();
    const data = new FormData(e.currentTarget);
    const how = howItEnds(data);
    const by = whoIs(data);
    void it.declare(e.currentTarget, knownOf(who.me), {
      found: [...wrongEnds(how, today), ...wrongWho(by, who.nameless)],
      said: {
        reason: () => wrongEnd("reason", how, today, say, lang),
        end: () => wrongEnd("end", how, today, say, lang),
        name: () => say("name.missing"),
        email: () => say("email.invalid"),
      },
      send: () => cancelContract({ ...by, ...how, lang, token: it.token }),
    });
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
          it.corrected(e);
        }}
        data-testid="cancel-form"
      >
        <Fixed label={say("contract")}>{about ? nameOf(about, lang) : say("contract.any")}</Fixed>
        <CancelFields today={today} wrong={it.wrong} />
        <WhoFields who={who} wrong={it.wrong} emailLabel={say("cancel.email")} />
        <Declare busy={it.busy}>{say("cancel.go")}</Declare>
      </form>
      {it.failed !== null && <NotSent why={it.failed} />}
    </BarePage>
  );
}
