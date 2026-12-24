import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { expect, it } from "vitest";
import { Price, Unbroken } from "./Unbroken";

const html = (part: typeof Unbroken, text: string) => renderToStaticMarkup(createElement(part, null, text));
/** What is shown: "_" is a space that doesn't break, "[…]" is in one line. */
const shown = (markup: string) =>
  markup.replace(/<span class="whitespace-nowrap">(.*?)<\/span>/g, "[$1]").replaceAll("\u00a0", "_");

it("keeps in one line what belongs together, and every word", () => {
  const text = "Wir schicken ihn per E-Mail: 14-tägig, höchstens 3-mal, aus EU-Ländern, bis 15. Januar 2027 für 29,99 €.";
  expect(shown(html(Unbroken, text))).toBe(
    "Wir schicken ihn per [E-Mail]: [14-tägig], höchstens [3-mal], aus [EU-Ländern], bis 15._Januar_2027 für 29,99_€.",
  );
  expect(shown(html(Unbroken, text)).replace(/[[\]]/g, "").replaceAll("_", " ")).toBe(text);
  expect(shown(html(Unbroken, "Musterstraße 1, 12345 Musterstadt, Telefon 030 23125 000 (Mo bis Fr 10 bis 12 Uhr)"))).toBe(
    "Musterstraße 1, [12345 Musterstadt], Telefon [030 23125 000] (Mo bis Fr 10 bis 12_Uhr)",
  );
});

it("a price is one piece, and nothing in the words is markup", () => {
  expect(shown(html(Price, "CleoCuts Pro, 29,99 € im Monat"))).toBe("CleoCuts Pro, 29,99_€_im_Monat");
  expect(html(Unbroken, "<b>&")).toBe("&lt;b&gt;&amp;");
});
