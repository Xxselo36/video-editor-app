"use client";
/**
 * /withdraw, "Vertrag widerrufen" (§ 356a BGB): which contract, who, and
 * "Widerruf bestätigen". Where there are several (a change of plan is a
 * contract of its own) the customer picks one; `?order=`, on the page the
 * account's link leads to when a change is taken back (lib/paths
 * withdrawHref), picks it for them, and only it. The receipt then takes the
 * form's place (./Receipt).
 */
import { useId, useSyncExternalStore } from "react";
import Link from "next/link";
import { FileCheck } from "lucide-react";
import { actionClass, Message, MessagePage, Say } from "@/components/billing/Message";
import { useDocumentTitle } from "@/components/DocumentTitle";
import { Choices } from "@/components/ui/Choices";
import { ACCOUNT_PATH } from "@/lib/paths";
import { withdrawContract } from "@/lib/selling/forms";
import { screenTitle } from "@/lib/title";
import { typed, whoIs, wrongWho } from "./check";
import { toWithdraw } from "./contracts";
import { FormRoute } from "./FormRoute";
import { BarePage, SitePage } from "./frame";
import { useSay } from "./messages";
import { DeclarationForm, Fixed, NotSent, WhoFields } from "./parts";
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
  const it = useDeclaration("withdraw");
  const asked = useSyncExternalStore(never, askedOrder, () => null);
  const sayId = useId();
  const title = say("withdraw.title");
  useDocumentTitle(screenTitle(title));
  if (it.done) return <Receipt {...it.done} />;

  const contracts = toWithdraw(who.me, lang);
  // (undefined: the server couldn't read them.)
  if (asked && who.me?.contract !== undefined && !contracts.some((c) => c.order === asked)) return <Gone />;

  const declare = (form: HTMLFormElement) => {
    who.typing();
    const data = new FormData(form);
    const by = whoIs(data);
    // The one that is named goes along, here or (when what was ordered can't
    // be read) in the address: without it the server takes the newest, which
    // can be another.
    const order = contracts.length > 1 ? typed(data, "order") : (contracts[0]?.order ?? asked);
    void it.declare(form, knownOf(who.me), {
      found: [...(contracts.length > 1 && !order ? (["order"] as const) : []), ...wrongWho(by, who.nameless)],
      said: {
        order: () => say("withdraw.pickMissing"),
        name: () => say("name.missing"),
        email: () => say("email.invalid"),
      },
      onRefused: (fields) => fields.includes("name") && who.askName(),
      send: () => withdrawContract({ ...by, ...(order && { order }), lang, token: it.token }),
    });
  };

  return (
    <BarePage>
      <h1 className={s.title}>{title}</h1>
      <p id={sayId} className={s.say}>
        {say("withdraw.say")}
      </p>
      <DeclarationForm
        // (Coming from the account the address is there a moment later than
        // this page, and a field keeps what it started with.)
        key={`${who.key} ${asked ?? ""}`}
        go={say("withdraw.go")}
        busy={it.busy}
        onDeclare={declare}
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
          <Fixed label={say("contract")} under={contracts[0]?.means}>
            {contracts[0]?.name ?? say("contract.any")}
          </Fixed>
        )}
        <WhoFields who={who} wrong={it.wrong} emailLabel={say("withdraw.email")} />
      </DeclarationForm>
      {it.failed !== null && <NotSent why={it.failed} />}
    </BarePage>
  );
}

/** The address names an order that can't be withdrawn: taken back already,
 *  over, or somebody else's. Another contract in its place would end with a
 *  press that was meant for this one. */
function Gone() {
  const { say, lang } = useSay();
  return (
    <SitePage>
      <MessagePage>
        <Message icon={FileCheck} tone="calm" title={say("gone.title")} lang={lang}>
          <Say>{say("gone.text")}</Say>
          <Link href={ACCOUNT_PATH} className={actionClass("tint")}>
            {say("gone.account")}
          </Link>
        </Message>
      </MessagePage>
    </SitePage>
  );
}
