import { createElement, type ReactNode } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { LanguageSwitcher, RouteLang, isLangLoaded, registerLang, useLang, useRouteLang, useT } from "@/i18n";
import { de } from "@/i18n/messages/de";

/** <RouteLang lang="de">{child}</RouteLang> without JSX: the child as
 *  createElement's third argument, which TS doesn't count as the
 *  required `children` prop. */
const inGerman = (child: ReactNode) =>
  createElement(RouteLang as (props: { lang: "de"; children?: ReactNode }) => ReactNode, { lang: "de" }, child);

/** What a component renders on the server: its language and two strings. */
function Probe() {
  const t = useT();
  return `${useLang()}|${useRouteLang() ?? "-"}|${t("common.notFound.title")}|${t("app.start.title")}`;
}

const server = (node: Parameters<typeof renderToStaticMarkup>[0]) => renderToStaticMarkup(node);

describe("a route that fixes its language (app/de)", () => {
  it("without it the server render is English, as before (the client switches after the hydration)", () => {
    expect(server(createElement(Probe))).toBe("en|-|Page not found|New video");
  });

  it("with German registered and RouteLang the server render is German, the app's strings too", () => {
    expect(isLangLoaded("de")).toBe(false);
    registerLang("de", de);
    expect(isLangLoaded("de")).toBe(true);
    expect(server(inGerman(createElement(Probe)))).toBe(
      "de|de|Seite nicht gefunden|Neues Video",
    );
    // Elsewhere the server still renders English: German being loaded
    // changes nothing outside the route (no request state).
    expect(server(createElement(Probe))).toBe("en|-|Page not found|New video");
  });

  it("the switcher shows the route's language from the first byte", () => {
    registerLang("de", de);
    const html = server(inGerman(createElement(LanguageSwitcher)));
    expect(html).toMatch(/<option value="de" lang="de" selected="">Deutsch<\/option>/);
    expect(html).toContain('<span class="sr-only">Sprache</span>');
    expect(server(createElement(LanguageSwitcher))).toMatch(/<option value="en" lang="en" selected="">English<\/option>/);
  });
});
