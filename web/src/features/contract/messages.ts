/**
 * The words of "Vertrag kündigen", "Vertrag widerrufen", their receipts and
 * "Dein Vertrag" in the account: in German and English only, as the server's
 * mails and PDFs about them are (backend/mail_texts.py), so what the page
 * says and what the mail says can be held side by side. They load with these
 * pages alone. messages.test.ts keeps both languages in step.
 *
 * Never reword what the law prescribes: "Jetzt kündigen" (§ 312k BGB) and
 * "Widerruf bestätigen" (§ 356a BGB); a receipt says "eingegangen", never
 * that a withdrawal is accepted.
 */
import { sayIn, useDeEn, type DeEn, type Say as SayIn } from "@/lib/i18n/deEn";

export const en = {
  // ── both forms ──
  contract: "Contract",
  "contract.any": "CleoCuts subscription, monthly",
  "contract.of": "{name}, ordered on {date}",
  "contract.change": "Change to {name}",
  name: "Name",
  "name.missing": "Enter your name.",
  signedInAs: "Signed in as {email}",
  "email.invalid": "Enter a valid email address.",
  failed: "That didn't work. What you typed is still here. Try again in a moment or write to {email}.",
  tooMany: "That was too many tries in a row. Try again later or write to {email}.",

  // ── Vertrag kündigen ──
  "cancel.title": "Cancel contract",
  "cancel.kind": "Type of cancellation",
  "cancel.ordinary": "Ordinary",
  "cancel.extraordinary": "Extraordinary, for good cause",
  "cancel.reason": "Reason",
  "cancel.reasonMissing": "Add a short reason.",
  "cancel.end": "End of contract",
  "cancel.soon": "As soon as possible",
  "cancel.onDate": "On a date",
  "cancel.date": "Date",
  "cancel.dateInvalid": "Pick a date from {date} on.",
  "cancel.dateTooFar": "Pick a date up to {date}.",
  "cancel.email": "Email for the confirmation",
  "cancel.go": "Cancel now",

  // ── Vertrag widerrufen ──
  "withdraw.title": "Withdraw from contract",
  "withdraw.say": "I withdraw from this contract:",
  "withdraw.email": "Email for the receipt",
  "withdraw.go": "Confirm withdrawal",
  "withdraw.pickMissing": "Choose what you withdraw from.",
  "gone.title": "This has been withdrawn already, or is over",
  "gone.text": "Or it belongs to another account. Your account shows what you have now.",
  "gone.account": "To your account",
  "pick.contract": "Your plan ends at once. Money back, minus the days until today.",
  "pick.contractFull": "Your plan ends at once. You get the full price back.",
  "pick.contractChanged": "The whole contract ends. Money back, minus the days until today.",
  "pick.change": "Only the change. {after}",
  "pick.changeBack": "Only the change. {plan} applies again.",
  "pick.changeBackOlder": "Only the change. The plan before it applies again.",
  "pick.late": "Your plan ends with the paid month at the latest. We check your withdrawal and write to you.",

  // What a change that is taken back leaves.
  "plan.goesOn": "Your {plan} plan goes on.",
  "plan.ends": "Your {plan} plan ends on {date}.",
  "plan.anyGoesOn": "Your plan goes on.",
  "plan.anyEnds": "Your plan ends on {date}.",

  // ── the receipts ──
  "cancel.done": "Cancellation received",
  "cancel.sent": "We're sending the confirmation to {email}.",
  "cancel.save": "Save confirmation",
  "withdraw.done": "Withdrawal received",
  "withdraw.sent": "We're sending the receipt to {email}.",
  "withdraw.save": "Save receipt",
  "row.ends": "Contract ends",
  "row.declaration": "Declaration",
  "row.declared": "“I withdraw from this contract.”",
  "row.kind": "Type",
  "row.soon": "{kind}, as soon as possible",
  "row.onDate": "{kind}, on {date}",
  "row.received": "Received",
  "row.receivedCancel": "{at}, by “Cancel\u00a0now”",

  // What follows, one sentence for each effect the server names.
  "next.title": "What happens next",
  "next.asBefore": "Until then everything works as before. Nothing more is charged.",
  "next.later": "Until then everything works as before and you pay as before. After that nothing more is charged.",
  "next.projects":
    "You can still finish projects you have started, until their date. The 3 exports per video are already paid for.",
  "next.videos": "Finished videos stay for 90 days after the last export.",
  "next.over": "Your contract has ended. Nothing more is charged.",
  "next.notStarted":
    "Nothing more is charged. Your plan isn't running yet, because the email with your contract isn't out. If it doesn't start by {date}, you get back everything you paid.",
  "next.endsLatest": "Nothing more is charged. Your plan ends on {date} at the latest.",
  "next.checkReason": "We check your reason and write to you at {email}.",
  "next.inMail": "Your contract's end date is in the email.",
  "next.orderOver": "Your order of {at} has ended. You paid nothing and owe nothing.",
  "next.orderOverUnsure":
    "Your order of {at} has ended. You owe nothing. If you paid just now, you get everything back.",
  "next.anOrderOver": "Your order has ended. You paid nothing and owe nothing.",
  "next.anOrderOverUnsure":
    "Your order has ended. You owe nothing. If you paid just now, you get everything back.",
  "next.none":
    "We can't find a contract for your account. If you bought with another email address, reply to our email.",
  "next.refund.one": "Your plan has ended. We refund {amount} ({price} minus {days} day).",
  "next.refund.other": "Your plan has ended. We refund {amount} ({price} minus {days} days).",
  "next.refundFull": "Your plan has ended. We refund {price}, the full price.",
  "next.refundSum": "Your plan has ended. We refund {amount}.",
  "next.ended": "Your plan has ended.",
  "next.bank": "Depending on your bank, you will see the money in about 5 to 10 business days.",
  "next.after": "You can still download finished videos, but new exports no longer work.",
  "next.check": "We check your withdrawal and write to you at {email}.",
  "next.changeCheck": "We check your withdrawal and write to you at {email}. Until then {plan} goes on.",
  "next.changeUndone": "You have withdrawn from your change to {plan}. {after}",
  // … and under all of it (the end is only in the mail, for a stranger).
  "next.noMail": "No email? Write\u00a0to\u00a0us: {email}",

  // ── "Dein Vertrag" in the account ──
  "own.title": "Your contract",
  "own.pdf": "Contract as PDF",
  "own.pdfOf": "Contract as PDF, ordered on {date}",
  "own.cancel": "At any time. Your plan runs to the end of the paid month.",
  "own.cancelUnpaid": "At any time. Your plan then ends at once, because the current month isn't paid.",
  "own.cancelled": "Cancelled. Your plan runs until {date}.",
  // (Paid, and its plan hasn't started: nothing runs yet.)
  "own.cancelWaits": "At any time. After that, nothing more is charged.",
  "own.cancelledWaits": "Cancelled. Nothing more is charged.",
  "own.withdraw": "Until {date}. Money back, minus the days until today.",
  "own.withdrawFull": "You get the full price back.",
  "own.withdrawBoth": "The contract until {date}, the change until {change}.",
  "own.withdrawChange": "Only the change, until {change}.",
  "own.withdrawn": "We received your withdrawal on {date}. We check it and write to you.",
  "own.withdrawnChange": "We received your withdrawal from the change to {plan} on {date}. We check it and write to you.",
};

export type ContractKey = keyof typeof en;
export type ContractMessages = Record<ContractKey, string>;

export const de: ContractMessages = {
  // ── both forms ──
  contract: "Vertrag",
  "contract.any": "CleoCuts-Abo, monatlich",
  "contract.of": "{name}, bestellt am {date}",
  "contract.change": "Wechsel zu {name}",
  name: "Name",
  "name.missing": "Gib deinen Namen ein.",
  signedInAs: "Angemeldet als {email}",
  "email.invalid": "Gib eine gültige E-Mail-Adresse ein.",
  failed:
    "Das hat nicht geklappt. Deine Angaben sind noch da. Versuch es gleich noch einmal oder schreib an {email}.",
  tooMany: "Das waren zu viele Versuche hintereinander. Probier es später noch einmal oder schreib an {email}.",

  // ── Vertrag kündigen ──
  "cancel.title": "Vertrag kündigen",
  "cancel.kind": "Art der Kündigung",
  "cancel.ordinary": "Ordentlich",
  "cancel.extraordinary": "Außerordentlich, aus wichtigem Grund",
  "cancel.reason": "Grund",
  "cancel.reasonMissing": "Schreib kurz den Grund dazu.",
  "cancel.end": "Ende des Vertrags",
  "cancel.soon": "So bald wie möglich",
  "cancel.onDate": "An einem Datum",
  "cancel.date": "Datum",
  "cancel.dateInvalid": "Wähle ein Datum ab dem {date}.",
  "cancel.dateTooFar": "Wähle ein Datum bis {date}.",
  "cancel.email": "E-Mail für die Bestätigung",
  "cancel.go": "Jetzt kündigen",

  // ── Vertrag widerrufen ──
  "withdraw.title": "Vertrag widerrufen",
  "withdraw.say": "Ich widerrufe diesen Vertrag:",
  "withdraw.email": "E-Mail für die Eingangsbestätigung",
  "withdraw.go": "Widerruf bestätigen",
  "withdraw.pickMissing": "Wähl aus, was du widerrufst.",
  "gone.title": "Das ist schon widerrufen oder beendet",
  "gone.text": "Oder es gehört zu einem anderen Konto. Was du gerade hast, siehst du in deinem Konto.",
  "gone.account": "Zum Konto",
  "pick.contract": "Dein Tarif endet sofort. Geld zurück, minus die Tage bis heute.",
  "pick.contractFull": "Dein Tarif endet sofort. Du bekommst den vollen Preis zurück.",
  "pick.contractChanged": "Der ganze Vertrag endet. Geld zurück, minus die Tage bis heute.",
  "pick.change": "Nur der Wechsel. {after}",
  "pick.changeBack": "Nur der Wechsel. Dann gilt wieder {plan}.",
  "pick.changeBackOlder": "Nur der Wechsel. Dann gilt wieder der Tarif davor.",
  "pick.late": "Dein Tarif endet spätestens mit dem bezahlten Monat. Wir prüfen deinen Widerruf und schreiben dir.",

  // What a change that is taken back leaves.
  "plan.goesOn": "Dein Tarif {plan} läuft weiter.",
  "plan.ends": "Dein Tarif {plan} endet am {date}.",
  "plan.anyGoesOn": "Dein Tarif läuft weiter.",
  "plan.anyEnds": "Dein Tarif endet am {date}.",

  // ── the receipts ──
  "cancel.done": "Kündigung eingegangen",
  "cancel.sent": "Wir schicken dir die Bestätigung an {email}.",
  "cancel.save": "Bestätigung speichern",
  "withdraw.done": "Widerruf eingegangen",
  "withdraw.sent": "Wir schicken dir die Eingangsbestätigung an {email}.",
  "withdraw.save": "Eingangsbestätigung speichern",
  "row.ends": "Vertrag endet",
  "row.declaration": "Erklärung",
  "row.declared": "„Ich widerrufe diesen Vertrag.“",
  "row.kind": "Art",
  "row.soon": "{kind}, so bald wie möglich",
  "row.onDate": "{kind}, zum {date}",
  "row.received": "Eingegangen",
  "row.receivedCancel": "{at}, über „Jetzt\u00a0kündigen“",

  // What follows, one sentence for each effect the server names.
  "next.title": "So geht es weiter",
  "next.asBefore": "Bis dahin nutzt du alles wie bisher. Es wird nichts mehr abgebucht.",
  "next.later": "Bis dahin nutzt du alles wie bisher und zahlst wie bisher. Danach wird nichts mehr abgebucht.",
  "next.projects":
    "Angefangene Projekte kannst du bis zu ihrem Datum noch fertig machen. Die 3\u00a0Exporte pro Video sind schon bezahlt.",
  "next.videos": "Fertige Videos bleiben 90\u00a0Tage nach dem letzten Export.",
  "next.over": "Dein Vertrag ist beendet. Es wird nichts mehr abgebucht.",
  "next.notStarted":
    "Es wird nichts mehr abgebucht. Dein Tarif läuft noch nicht, weil die E-Mail mit deinem Vertrag noch nicht raus ist. Startet er bis zum {date} nicht, bekommst du alles zurück, was du bezahlt hast.",
  "next.endsLatest": "Es wird nichts mehr abgebucht. Dein Tarif endet spätestens am {date}.",
  "next.checkReason": "Wir prüfen deinen Grund und schreiben dir an {email}.",
  "next.inMail": "Wann dein Vertrag endet, steht in der E-Mail.",
  "next.orderOver":
    "Deine Bestellung vom {at} ist beendet. Du hast nichts bezahlt und schuldest nichts.",
  "next.orderOverUnsure":
    "Deine Bestellung vom {at} ist beendet. Du schuldest nichts. Hast du gerade eben noch bezahlt, bekommst du alles zurück.",
  "next.anOrderOver": "Deine Bestellung ist beendet. Du hast nichts bezahlt und schuldest nichts.",
  "next.anOrderOverUnsure":
    "Deine Bestellung ist beendet. Du schuldest nichts. Hast du gerade eben noch bezahlt, bekommst du alles zurück.",
  "next.none":
    "Zu deinem Konto finden wir keinen Vertrag. Hast du mit einer anderen E-Mail-Adresse gekauft, antworte auf unsere E-Mail.",
  "next.refund.one": "Dein Tarif ist beendet. Wir erstatten {amount} ({price} minus {days}\u00a0Tag).",
  "next.refund.other": "Dein Tarif ist beendet. Wir erstatten {amount} ({price} minus {days}\u00a0Tage).",
  "next.refundFull": "Dein Tarif ist beendet. Wir erstatten {price}, den vollen Preis.",
  "next.refundSum": "Dein Tarif ist beendet. Wir erstatten {amount}.",
  "next.ended": "Dein Tarif ist beendet.",
  "next.bank": "Je nach Bank siehst du das Geld in etwa 5 bis 10\u00a0Werktagen.",
  "next.after": "Fertige Videos kannst du weiter herunterladen, neue Exporte gehen nicht mehr.",
  "next.check": "Wir prüfen deinen Widerruf und schreiben dir an {email}.",
  "next.changeCheck": "Wir prüfen deinen Widerruf und schreiben dir an {email}. Bis dahin läuft {plan} weiter.",
  "next.changeUndone": "Dein Wechsel zu {plan} ist widerrufen. {after}",
  "next.noMail": "Kommt keine E\u2011Mail an? Schreib\u00a0uns: {email}",

  // ── "Dein Vertrag" in the account ──
  "own.title": "Dein Vertrag",
  "own.pdf": "Vertragstext als PDF",
  "own.pdfOf": "Vertragstext als PDF, bestellt am {date}",
  "own.cancel": "Jederzeit. Dein Tarif läuft bis zum Ende des bezahlten Monats.",
  "own.cancelUnpaid": "Jederzeit. Dein Tarif endet dann sofort, denn der laufende Monat ist nicht bezahlt.",
  "own.cancelled": "Gekündigt. Dein Tarif läuft bis {date}.",
  "own.cancelWaits": "Jederzeit. Danach wird nichts mehr abgebucht.",
  "own.cancelledWaits": "Gekündigt. Es wird nichts mehr abgebucht.",
  "own.withdraw": "Noch bis {date}. Geld zurück, minus die Tage bis heute.",
  "own.withdrawFull": "Du bekommst den vollen Preis zurück.",
  "own.withdrawBoth": "Den Vertrag noch bis {date}, den Wechsel bis {change}.",
  "own.withdrawChange": "Nur noch den Wechsel, bis {change}.",
  "own.withdrawn": "Widerruf am {date} eingegangen. Wir prüfen ihn und schreiben dir.",
  "own.withdrawnChange": "Widerruf deines Wechsels zu {plan} am {date} eingegangen. Wir prüfen ihn und schreiben dir.",
};

export type Say = SayIn<ContractKey>;
export const SAY: Record<DeEn, Say> = { en: sayIn(en), de: sayIn(de) };

/** These words in the page's language, and which of the two that is. */
export function useSay(): { say: Say; lang: DeEn } {
  const lang = useDeEn();
  return { say: SAY[lang], lang };
}
