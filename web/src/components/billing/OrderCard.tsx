"use client";
/**
 * The card on top of the account that says how an order stands, and what
 * there is to do about it: pay it, approve it, take the contract as a file
 * (features/order/cardState: which one when). It follows the order by itself
 * from the moment somebody comes back from paying, so it has to stay where it
 * is while the account around it changes. Null when there is nothing to say.
 *
 * It owns `?billing=success`, with which Stripe sends people back.
 */
import { useEffect, useState } from "react";
import Link from "next/link";
import { BanknoteArrowDown, CalendarClock, CalendarX, CircleAlert, CircleCheck, Download, FileText, Plus } from "lucide-react";
import { Icon } from "@/components/ui/Icon";
import { cardOf, started, type CardState } from "@/features/order/cardState";
import { useSay } from "@/features/order/messages";
import { OpenOrder } from "@/features/order/OpenOrder";
import { useAsking, usePay } from "@/features/order/useOrder";
import { translate } from "@/i18n";
import { minutesOf } from "@/lib/access";
import { fmtMinutes, meAgeMs, planName, refreshMe, type Me } from "@/lib/account";
import { track } from "@/lib/analytics";
import { PLAN_PATH } from "@/lib/paths";
import { contractDayShort, contractMoment, fmtCents } from "@/lib/selling/format";
import { currentOrder } from "@/lib/selling/orders";
import type { Order } from "@/lib/selling/types";
import { FRESH_MS, unsettled } from "@/lib/selling/wayToPay";
import { ActionButton, actionClass, After, ClickFailed, Message, MessageCard, Say as Sentence } from "./Message";
import { useSaveContract } from "./useSaveContract";

/** After paying it goes on by itself within seconds. Longer than this, and we
 *  don't get through to Stripe, or the mail is stuck. */
const CHECKING_MS = 60_000;
const WAITING_MS = 20_000;

const cameFromPaying = () => new URLSearchParams(window.location.search).get("billing") === "success";

/** The order that was counted as bought, and the one whose end was said here.
 *  Any link to the account can lead to that address again while the tab lives
 *  (lib/paths says why): nobody has just paid then. */
let counted: string | undefined;
let told: string | undefined;

/** `order`: the one GET /me names. */
export function OrderCard({ me, order: named }: { me: Me; order: Order | null }) {
  const [back] = useState(() => {
    const newest = named?.id ?? me.contract?.plan_order_id;
    return me.billing?.enabled === true && cameFromPaying() && !(newest && newest === told);
  });
  // What the server said on this visit, undefined: it wasn't asked.
  const [heard, setHeard] = useState<Order | null>();
  const [lost, setLost] = useState(false);
  // GET /me names an order only until it is settled. What became of the one
  // that stood here is still asked: it doesn't go without a word.
  const [before, setBefore] = useState(named);
  if (unsettled(named) && named !== before) setBefore(named);
  const known = !named && unsettled(before) && !lost ? before : named;
  // (GET /me can name a newer one, ordered in another tab.)
  const newest = heard === undefined || (unsettled(named) && named.id !== heard?.id) ? known : heard;
  // What it said a while ago of the payment says nothing now: they may have
  // paid since, on another device.
  const [old] = useState(() => meAgeMs() > FRESH_MS);
  const order = old && heard === undefined && newest ? { ...newest, unpaid: false, texts: null } : newest;

  // Once: the address stays clean when it is reloaded or shared.
  useEffect(() => {
    if (!cameFromPaying()) return;
    const url = new URL(window.location.href);
    url.searchParams.delete("billing");
    window.history.replaceState(window.history.state, "", url);
  }, []);

  const hear = async (now: Order | null) => {
    const id = now?.id;
    if (back && id !== counted && now?.kind === "new" && (now.state === "paid" || now.state === "done")) {
      counted = id;
      track("checkout_done");
    }
    // Settled: the plan, its minutes and what is left to say come with the
    // account, before the card speaks of them.
    if (!unsettled(now)) {
      if (id) told = id;
      await refreshMe();
    }
    // (One that ended a while ago has no name any more.)
    setHeard(now ?? (unsettled(order) ? { ...order, state: "closed" } : null));
  };
  const asked = heard !== undefined;
  const starting = asked && order?.state === "done" && order.kind !== "downgrade" && !started(order, me);
  useAsking(unsettled(order) || (back && !asked) || starting, hear, () => setLost(true));

  // How long it has been like this.
  const visit = { back, asked, lost, me };
  const checking = cardOf(order, { ...visit, long: false }) === "checking";
  const now = order ? `${order.id} ${order.state}` : "";
  const patience = order?.state === "paid" ? WAITING_MS : checking ? CHECKING_MS : null;
  const [longSince, setLongSince] = useState<string | null>(null);
  useEffect(() => {
    if (patience === null) return;
    const timer = setTimeout(() => setLongSince(now), patience);
    return () => clearTimeout(timer);
  }, [now, patience]);

  // It can't be paid any more, says the server: it has ended, or is paid.
  const lookAgain = () => {
    currentOrder().then(hear, () => {}); // (else the next time it is asked)
  };

  const long = longSince === now;
  const state = cardOf(order, { ...visit, long });
  if (!state) return null;
  return (
    <MessageCard className="mb-4">
      {state === "checking" || !order ? (
        <Working title="checking.title" text={!long ? "checking.text" : back ? "checking.long" : "checking.unsure"} />
      ) : (
        <Content state={state} order={order} me={me} onOver={lookAgain} onSaved={hear} />
      )}
    </MessageCard>
  );
}

function Content({
  state,
  order,
  me,
  onOver,
  onSaved,
}: {
  state: Exclude<CardState, "checking">;
  order: Order;
  me: Me;
  onOver: () => void;
  onSaved: (order: Order) => Promise<void>;
}) {
  const { say, lang } = useSay();
  const plan = order.plan_name;
  switch (state) {
    case "changing":
      return <Working title="changing.title" text="checking.text" />;
    case "open":
      return order.texts && <OpenOrder texts={order.texts} onOver={onOver} />;
    case "approve":
      return <Approve order={order} me={me} onOver={onOver} />;
    case "waiting":
      return (
        <Message tone="work" title={say("waiting.title")} lang={lang}>
          <Sentence>{say("waiting.text", { email: emailOf(me) })}</Sentence>
        </Message>
      );
    case "file":
      return <SaveIt order={order} onSaved={onSaved} />;
    case "done": {
      const minutes = minutesOf(me);
      const until = contractDayShort(me.contract?.next_payment_at ?? me.contract?.ends_at, lang);
      return (
        <Message icon={CircleCheck} tone="good" title={say("done.title", { plan })} lang={lang}>
          {minutes && until && (
            <Sentence>
              {say(order.notice === "pdf" ? "done.textFile" : "done.text", {
                minutes: fmtMinutes(minutes.left, lang),
                date: until,
              })}
            </Sentence>
          )}
          <Link href="/app/new" className={actionClass("primary")}>
            <Icon icon={Plus} size={19} />
            {translate(lang, "app.nav.uploadVideo")}
          </Link>
        </Message>
      );
    }
    case "late":
      return (
        <Message icon={CalendarX} tone="calm" title={say("late.title")} lang={lang}>
          <Sentence>{say("late.text")}</Sentence>
        </Message>
      );
    case "back": {
      // (No button: the plan's own card below leads to the plans.)
      const amount = fmtCents(order.back ?? 0, lang, order.currency);
      const change = order.kind !== "new";
      return (
        <Message icon={BanknoteArrowDown} tone="warn" title={say(change ? "over.title" : "back.title")} lang={lang}>
          <Sentence>{change ? say("back.change", { plan: oldPlan(me), amount }) : say("back.text", { amount })}</Sentence>
          <After>{say("back.after", { email: emailOf(me) })}</After>
        </Message>
      );
    }
    case "over":
      return (
        <Message icon={CircleAlert} tone="bad" title={say("over.title")} lang={lang}>
          <Sentence>{say("over.text", { plan: oldPlan(me) })}</Sentence>
          <Link href={PLAN_PATH} className={actionClass("primary")}>
            {translate(lang, "app.errors.tryAgain")}
          </Link>
        </Message>
      );
  }
}

/** The plan that holds while a change isn't through. */
const oldPlan = (me: Me): string => me.contract?.plan_name ?? planName(me.plan);
/** Where the contract goes. */
const emailOf = (me: Me): string => me.user?.email ?? me.contract?.email ?? "";

function Working({
  title,
  text,
}: {
  title: "checking.title" | "changing.title";
  text: "checking.text" | "checking.long" | "checking.unsure";
}) {
  const { say, lang } = useSay();
  return (
    <Message tone="work" title={say(title)} lang={lang}>
      <Sentence>{say(text)}</Sentence>
    </Message>
  );
}

/** A bigger plan whose payment the bank wants approved, or whose card was
 *  refused: the server doesn't say which, Stripe's page does. */
function Approve({ order, me, onOver }: { order: Order; me: Me; onOver: () => void }) {
  const { say, lang } = useSay();
  const { pay, busy, said } = usePay(onOver);
  return (
    <Message icon={CalendarClock} tone="warn" title={say("approve.title")} lang={lang}>
      <Sentence>
        {say("approve.text", {
          plan: order.plan_name,
          amount: fmtCents(order.due, lang, order.currency),
          until: contractMoment(order.pay_until, lang),
          old: oldPlan(me),
        })}
      </Sentence>
      <ActionButton busy={busy} onClick={pay}>
        {say("approve.button")}
      </ActionButton>
      {said && <ClickFailed lang={lang}>{said}</ClickFailed>}
    </Message>
  );
}

/** The mail with the contract doesn't come through: whoever has it as a file
 *  has it (§ 312f BGB), and the plan starts. */
function SaveIt({ order, onSaved }: { order: Order; onSaved: (order: Order) => Promise<void> }) {
  const { say, lang } = useSay();
  const { save, saving, failed, starting, said } = useSaveContract(lang, onSaved);
  const contract = { id: order.id, orderedAt: order.ordered_at, change: order.kind !== "new", waits: true };
  return (
    <Message icon={FileText} tone="warn" title={say("file.title")} lang={lang}>
      <Sentence>{say("file.text")}</Sentence>
      <ActionButton busy={saving !== null} onClick={() => void save(contract)}>
        {!saving && <Icon icon={Download} size={19} />}
        {saving ? said.saving : say("file.button")}
      </ActionButton>
      {failed && <ClickFailed lang={lang}>{said.failed}</ClickFailed>}
      <After>{starting ? said.starting : say("file.wait", { date: contractDayShort(order.start_by, lang) })}</After>
    </Message>
  );
}
