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
import { withdrawContract } from "@/lib/selling/forms";
import { screenTitle } from "@/lib/title";
import { isEmail } from "./check";
import { toWithdraw } from "./contracts";
import { Choices, Fixed } from "./fields";
import { FormRoute } from "./FormRoute";
import { BarePage } from "./frame";
import { useSay } from "./messages";
import { Declare, NotSent, WhoFields } from "./parts";
import { Receipt } from "./Receipt";
import { useDeclaration, type FieldName, type Wrong } from "./useDeclaration";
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
    const typed = (name: FieldName) => String(data.get(name) ?? "").trim();
    const said = (field: FieldName): string =>
      field === "name" ? say("name.missing") : field === "email" ? say("email.invalid") : say("withdraw.pickMissing");
    // The one that is named goes along: without it the server takes the
    // newest, which can be another.
    const order = contracts.length > 1 ? typed("order") : contracts[0]?.order;
    const found: Wrong = {
      ...(contracts.length > 1 && !order && { order: said("order") }),
      ...(!who.nameless && !typed("name") && { name: said("name") }),
      ...(!isEmail(typed("email")) && { email: said("email") }),
    };
    const send = () =>
      withdrawContract({ name: typed("name"), email: typed("email"), ...(order && { order }), lang, token: it.token });
    const known = { orderedAt: who.me?.order?.ordered_at, plan: who.me?.contract?.plan_name };
    void it.declare(e.currentTarget, { found, send, said, known });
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
          it.corrected((e.target as HTMLInputElement).name);
        }}
        data-testid="withdraw-form"
      >
        {contracts.length > 1 ? (
          <Choices
            labelledBy={sayId}
            name="order"
            defaultValue={asked ?? undefined}
            options={contracts.map((c) => ({ value: c.order, label: c.name, text: c.means }))}
            error={it.wrong.order}
          />
        ) : (
          <Fixed label={say("contract")}>{contracts[0]?.name ?? say("contract.any")}</Fixed>
        )}
        <WhoFields who={who} wrong={it.wrong} emailLabel={say("withdraw.email")} />
        <Declare busy={it.busy}>{say("withdraw.go")}</Declare>
      </form>
      {it.failed && <NotSent why={it.failed} />}
    </BarePage>
  );
}
