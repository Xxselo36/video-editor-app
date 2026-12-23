"use client";
/**
 * /withdraw, "Vertrag widerrufen" (§ 356a BGB): which contract, who, and
 * "Widerruf bestätigen". Where there are several (a change of plan is a
 * contract of its own) the customer picks one; `?order=`, the account's link
 * to take a change back, picks it for them. The receipt then takes the
 * form's place (./Receipt).
 */
import { useId, useSyncExternalStore, type FormEvent } from "react";
import { useDocumentTitle } from "@/components/DocumentTitle";
import { Choices } from "@/components/ui/Choices";
import { withdrawContract } from "@/lib/selling/forms";
import { screenTitle } from "@/lib/title";
import { typed, whoIs, wrongWho } from "./check";
import { toWithdraw } from "./contracts";
import { FormRoute } from "./FormRoute";
import { BarePage } from "./frame";
import { useSay } from "./messages";
import { Declare, Fixed, NotSent, WhoFields } from "./parts";
import { Receipt } from "./Receipt";
import { knownOf } from "./receiptText";
import { useDeclaration } from "./useDeclaration";
import { useWho } from "./useWho";
import s from "./contract.module.css";

export function WithdrawPage() {
  return (
    <FormRoute>
      <WithdrawForm />
    </FormRoute>
  );
}

const never = () => () => {};
const askedOrder = () => new URLSearchParams(window.location.search).get("order");

function WithdrawForm() {
  const { say, lang } = useSay();
  const who = useWho();
  const it = useDeclaration();
  const asked = useSyncExternalStore(never, askedOrder, () => null);
  const sayId = useId();
  const title = say("withdraw.title");
  useDocumentTitle(screenTitle(title));
  if (it.done) return <Receipt {...it.done} />;

  const contracts = toWithdraw(who.me, lang);

  const submit = (e: FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    who.typing();
    const data = new FormData(e.currentTarget);
    const by = whoIs(data);
    // The one that is named goes along: without it the server takes the
    // newest, which can be another.
    const order = contracts.length > 1 ? typed(data, "order") : contracts[0]?.order;
    void it.declare(e.currentTarget, knownOf(who.me), {
      found: [...(contracts.length > 1 && !order ? (["order"] as const) : []), ...wrongWho(by, who.nameless)],
      said: {
        order: () => say("withdraw.pickMissing"),
        name: () => say("name.missing"),
        email: () => say("email.invalid"),
      },
      send: () => withdrawContract({ ...by, ...(order && { order }), lang, token: it.token }),
    });
  };

  return (
    <BarePage>
      <h1 className={s.title}>{title}</h1>
      <p id={sayId} className={s.say}>
        {say("withdraw.say")}
      </p>
      <form
        // (Coming from the account the address is there a moment later than
        // this page, and a field keeps what it started with.)
        key={`${who.key} ${asked ?? ""}`}
        className={s.fields}
        noValidate
        aria-busy={it.busy}
        onSubmit={submit}
        onInput={(e) => {
          who.typing();
          it.corrected(e);
        }}
        data-testid="withdraw-form"
      >
        {contracts.length > 1 ? (
          <Choices
            aria-labelledby={sayId}
            name="order"
            defaultValue={asked ?? undefined}
            options={contracts.map((c) => ({ value: c.order, text: c.name, under: c.means }))}
            error={it.wrong.order}
          />
        ) : (
          <Fixed label={say("contract")}>{contracts[0]?.name ?? say("contract.any")}</Fixed>
        )}
        <WhoFields who={who} wrong={it.wrong} emailLabel={say("withdraw.email")} />
        <Declare busy={it.busy}>{say("withdraw.go")}</Declare>
      </form>
      {it.failed !== null && <NotSent why={it.failed} />}
    </BarePage>
  );
}
