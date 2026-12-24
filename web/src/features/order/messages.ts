/**
 * What the pages say themselves around an order: when one isn't possible,
 * when a click didn't work, and the card in the account after it. In German
 * and English only, as the server's pages, mails and PDFs about it are; the
 * other languages read English. The order page itself is the server's, in
 * German (./OrderForm). messages.test.ts keeps both languages in step.
 *
 * A sentence says what happened to the order and to the money: nobody may
 * wonder whether they have bought something or been charged.
 */
import { sayIn, useDeEn, type DeEn, type Say as SayIn } from "@/lib/i18n/deEn";

export const en = {
  // ── instead of the order page ──
  "closed.title": "You can't order right now",
  "closed.text": "We aren't selling plans at the moment. If you already have one, it goes on as normal.",
  "closed.button": "To the prices",
  "pause.title": "You can order again from {date}",
  "pause.text":
    "After a withdrawal we take a break before you can order a plan again. If you want to start sooner, write to us: {email}",
  haveOne: "You already have a plan. You can change it in your account.",
  toAccount: "To your account",
  "blocked.title": "You can't change right now",
  "blocked.ending":
    "Your plan is cancelled and ends on {date}. Take the cancellation back under “Manage subscription”, then you can change.",
  withdrawn: "Your withdrawal has arrived and we're checking it. Until then you can't change.",
  "blocked.unpaid":
    "The payment for your new month is still missing. Once it's there, you can change. If it takes longer, check your card under “Manage subscription”.",
  "blocked.pending": "Another change isn't finished yet. Your account shows how it stands.",
  "blocked.waiting": "Your plan is only just starting. Once it runs, you can change.",
  "blocked.credited":
    "After the change you withdrew from, the days we credited run first. From {date} a bigger plan is possible again.",
  "blocked.closed": "Your {plan} plan goes on as normal. Try again later.",

  // ── on the order page ──
  crumb: "Order",
  "changed.title": "Something on this page has changed",
  "changed.text": "Nothing has been ordered yet. Please read it again and tick the boxes anew.",
  failed: "That didn't work, and nothing was ordered. Try again in a moment.",
  changeFailed: "That didn't work. Nothing was charged and your {plan} plan stays. Try again in a moment.",
  unsure:
    "There was no answer, so we don't know yet whether your order arrived. Press the button again: nothing is ordered twice.",
  busy: "Your order is already on its way. One moment.",
  ended: "This order is over and you owe nothing. Just order again.",
  emailMissing: "First confirm your email address. We send the contract there.",
  tooMany: "That was too many tries in a row. Try again later.",

  // ── the card in the account ──
  "checking.title": "We're checking your payment",
  "checking.text": "This takes a moment. There is nothing you need to do.",
  "checking.long": "This is taking longer than usual. Your plan starts by itself, don't pay again.",
  "checking.unsure": "This is taking longer than usual. If you have already paid, it goes on by itself. Don't pay again.",
  "waiting.title": "We have your payment",
  "waiting.text": "We're sending your contract to {email}. Your plan starts as soon as that email is out.",
  "file.title": "Save your contract",
  "file.text":
    "We have your payment, but the email with your contract is stuck. Save it here as a PDF and your plan starts right away.",
  "file.button": "Save contract",
  "file.wait":
    "You can also wait. As soon as the email is out, it starts by itself. If that doesn't work by {date}, you get your money back.",
  "done.title": "Your {plan} plan is running",
  "done.text":
    "You have {minutes}\u00a0minutes until {date}. Your contract is in your email and further down in your account.",
  "done.textFile": "You have {minutes}\u00a0minutes until {date}. Your contract is further down in your account, too.",
  "late.title": "This order had already ended",
  "late.text": "You owe nothing. If you paid just now, you get everything back.",
  "back.title": "Your plan couldn't start",
  "back.text": "The email with your contract didn't get out. So the contract has ended, and you get {amount} back.",
  "back.change": "The email with your contract didn't get out. Your {plan} plan goes on, and you get {amount} back.",
  "back.after": "Depending on your bank, you will see the money in about five to ten business days. Before you try again, check your email address: {email}",
  "approve.title": "Your change is waiting for the payment",
  "approve.text":
    "{amount} is due today for {plan}; usually only your bank's approval is missing. If that doesn't happen by {until}, your plan stays {old} and you owe nothing for the change.",
  "approve.button": "Approve payment",
  "changing.title": "Your change is still on its way",
  "over.title": "The change didn't work",
  "over.text": "The payment didn't go through. Nothing was charged, and your {plan} plan goes on.",

  // ── the list of plans ──
  booked: "From {date}",
} as const;

export type OrderKey = keyof typeof en;
export type OrderMessages = Record<OrderKey, string>;

export const de: OrderMessages = {
  // ── statt der Bestellseite ──
  "closed.title": "Bestellen geht gerade nicht",
  "closed.text": "Wir verkaufen im Moment keine Tarife. Hast du schon einen, läuft er ganz normal weiter.",
  "closed.button": "Zu den Preisen",
  "pause.title": "Neu bestellen geht ab {date}",
  "pause.text":
    "Nach einem Widerruf machen wir eine Pause, bevor du wieder einen Tarif bestellen kannst. Willst du früher starten, schreib uns: {email}",
  haveOne: "Du hast schon einen Tarif. Wechseln kannst du in deinem Konto.",
  toAccount: "Zum Konto",
  "blocked.title": "Wechseln geht gerade nicht",
  "blocked.ending":
    "Dein Tarif ist gekündigt und endet am {date}. Nimm die Kündigung unter „Abo verwalten“ zurück, dann kannst du wechseln.",
  withdrawn: "Dein Widerruf ist angekommen, wir prüfen ihn gerade. So lange kannst du nicht wechseln.",
  "blocked.unpaid":
    "Die Zahlung für deinen neuen Monat fehlt noch. Sobald sie da ist, kannst du wechseln. Dauert es länger, prüf deine Karte unter „Abo verwalten“.",
  "blocked.pending": "Ein anderer Wechsel ist noch nicht fertig. Wie er steht, siehst du in deinem Konto.",
  "blocked.waiting": "Dein Tarif startet gerade erst. Sobald er läuft, kannst du wechseln.",
  "blocked.credited":
    "Nach deinem widerrufenen Wechsel laufen zuerst die Tage, die wir dir angerechnet haben. Ab {date} geht ein größerer Tarif wieder.",
  "blocked.closed": "Dein Tarif {plan} läuft ganz normal weiter. Versuch es später noch einmal.",

  // ── auf der Bestellseite ──
  crumb: "Bestellung",
  "changed.title": "Auf dieser Seite hat sich etwas geändert",
  "changed.text": "Bestellt ist noch nichts. Lies sie bitte noch einmal und setz die Häkchen neu.",
  failed: "Das hat nicht geklappt, bestellt ist nichts. Versuch es gleich noch einmal.",
  changeFailed: "Das hat nicht geklappt. Abgebucht wurde nichts, dein Tarif {plan} bleibt. Versuch es gleich noch einmal.",
  unsure:
    "Es kam keine Antwort. Ob deine Bestellung angekommen ist, wissen wir noch nicht. Drück noch einmal auf den Knopf: Doppelt bestellt wird nichts.",
  busy: "Deine Bestellung läuft schon. Einen Moment noch.",
  ended: "Diese Bestellung ist vorbei, du schuldest nichts. Bestell einfach neu.",
  emailMissing: "Bestätige zuerst deine E-Mail-Adresse. Dorthin schicken wir den Vertrag.",
  tooMany: "Das waren zu viele Versuche hintereinander. Probier es später noch einmal.",

  // ── die Karte im Konto ──
  "checking.title": "Wir prüfen deine Zahlung",
  "checking.text": "Das dauert einen Moment. Du musst nichts tun.",
  "checking.long": "Das dauert gerade länger. Dein Tarif startet von selbst, bezahl nicht noch einmal.",
  "checking.unsure": "Das dauert gerade länger. Hast du schon bezahlt, geht es von selbst weiter. Bezahl nicht noch einmal.",
  "waiting.title": "Deine Zahlung ist da",
  "waiting.text": "Wir schicken dir gerade deinen Vertrag an {email}. Sobald die E-Mail raus ist, startet dein Tarif.",
  "file.title": "Speichere deinen Vertrag",
  "file.text":
    "Deine Zahlung ist da, aber die E-Mail mit dem Vertrag hängt gerade. Speichere ihn hier als PDF, dann startet dein Tarif sofort.",
  "file.button": "Vertrag speichern",
  "file.wait":
    "Du kannst auch warten. Sobald die E-Mail raus ist, startet er von selbst. Klappt das bis {date} nicht, bekommst du dein Geld zurück.",
  "done.title": "Dein Tarif {plan} läuft",
  "done.text": "Du hast {minutes}\u00a0Minuten bis {date}. Deinen Vertrag findest du in deinen E-Mails und unten im Konto.",
  "done.textFile": "Du hast {minutes}\u00a0Minuten bis {date}. Deinen Vertrag findest du auch unten im Konto.",
  "late.title": "Diese Bestellung war schon beendet",
  "late.text": "Du schuldest nichts. Hast du gerade eben noch bezahlt, bekommst du alles zurück.",
  "back.title": "Dein Tarif konnte nicht starten",
  "back.text": "Die E-Mail mit deinem Vertrag ging nicht raus. Deshalb ist der Vertrag beendet, und du bekommst {amount} zurück.",
  "back.change": "Die E-Mail mit deinem Vertrag ging nicht raus. Dein Tarif {plan} läuft weiter, und du bekommst {amount} zurück.",
  "back.after": "Je nach Bank siehst du das Geld in etwa fünf bis zehn Werktagen. Bevor du es noch einmal versuchst, prüf deine E-Mail-Adresse: {email}",
  "approve.title": "Dein Wechsel wartet auf die Zahlung",
  "approve.text":
    "Für {plan} sind heute {amount} fällig, meist fehlt nur die Freigabe deiner Bank. Passiert das bis {until} nicht, bleibt dein Tarif {old} und du schuldest für den Wechsel nichts.",
  "approve.button": "Zahlung freigeben",
  "changing.title": "Dein Wechsel ist noch unterwegs",
  "over.title": "Der Wechsel hat nicht geklappt",
  "over.text": "Die Zahlung ging nicht durch. Abgebucht wurde nichts, dein Tarif {plan} läuft weiter.",

  // ── die Liste der Tarife ──
  booked: "Ab {date}",
};

export type Say = SayIn<OrderKey>;
export const SAY: Record<DeEn, Say> = { en: sayIn(en), de: sayIn(de) };

/** These words in the page's language, and which of the two that is. */
export function useSay(): { say: Say; lang: DeEn } {
  const lang = useDeEn();
  return { say: SAY[lang], lang };
}
