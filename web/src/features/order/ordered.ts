/**
 * Where a video would go up while a plan is ordered and doesn't run yet, the
 * line on the start page (features/start/useMinutesHint) and the dialog of a
 * refused upload (components/billing/PaywallDialog): nobody is asked to choose
 * a plan again. In German and English, as everything around an order is.
 */
import type { Me } from "@/lib/account";
import type { DeEn } from "@/lib/i18n/deEn";
import { ACCOUNT_PATH, ORDER_PATH } from "@/lib/paths";
import { unsettled } from "@/lib/selling/wayToPay";

type Words = { title: string; text: string; go: string };

const WORDS: Record<DeEn, Record<"open" | "paid", Words>> = {
  en: {
    open: {
      title: "Your order isn't paid yet",
      text: "Once it is paid, your plan starts and you can upload.",
      go: "To your order",
    },
    paid: {
      title: "Your plan starts in a moment",
      text: "We have your payment. Try again in a moment.",
      go: "To your account",
    },
  },
  de: {
    open: {
      title: "Deine Bestellung ist noch nicht bezahlt",
      text: "Sobald sie bezahlt ist, startet dein Tarif, und du kannst hochladen.",
      go: "Zur Bestellung",
    },
    paid: {
      title: "Dein Tarif startet gleich",
      text: "Deine Zahlung ist da. Versuch es in einem Moment noch einmal.",
      go: "Zum Konto",
    },
  },
};

/** null: nothing of the kind. `lang`: what the words are written in. */
export function orderedOf(me: Me | null, lang: DeEn): (Words & { href: string; lang: DeEn }) | null {
  const order = me?.order;
  if (!unsettled(order) || order.kind !== "new") return null;
  const paid = order.state === "paid";
  return { ...WORDS[lang][paid ? "paid" : "open"], href: paid ? ACCOUNT_PATH : ORDER_PATH, lang };
}
