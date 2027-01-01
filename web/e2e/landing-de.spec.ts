/**
 * The German landing and the tab titles (launch audit #12, #16, #23, #28,
 * #25): /de is German in its server HTML — title, description, og:locale,
 * hreflang, the hero — and stays German through the hydration whatever
 * the browser's language; proxy.ts sends German visitors of / there and
 * leaves English picks (also once their cookie is gone) and crawlers on
 * /; the switcher moves between / and /de and keeps the focus; every
 * public page names its own canonical URL and share card (with the
 * root's hashed share image); tab titles follow the UI language; the
 * Content-Security-Policy is enforced, and no page here breaks it.
 */
import type { APIRequestContext, Page } from "@playwright/test";
import { hydrated, JOBS, job as jobEntry, openWithStorage } from "./support/app";
import { expect, test as base } from "./support/fixtures";

/** Every Content-Security-Policy violation a page logs (Chromium:
 *  "Refused to … because it violates the following Content Security
 *  Policy directive …"): none on the pages this suite opens. */
const test = base.extend<{ csp: string[] }>({
  csp: [
    async ({ page }, use) => {
      const seen: string[] = [];
      page.on("console", (m) => {
        if (/Content Security Policy/i.test(m.text())) seen.push(m.text());
      });
      await use(seen);
      expect(seen, "Content-Security-Policy violations").toEqual([]);
    },
    { auto: true },
  ],
});

const SITE = "https://cleocuts.com";
const DE_TITLE = "CleoCuts: sprachgesteuerter Video-Editor für Kurzvideos";
const EN_TITLE = "CleoCuts: voice-controlled video editor for short videos";

/** The page's server HTML, before any script ran. */
async function serverHtml(request: APIRequestContext, path: string, headers: Record<string, string> = {}) {
  const res = await request.get(path, { headers, maxRedirects: 0 });
  expect(res.status(), path).toBe(200);
  return res.text();
}

/** The <link>/<meta> tags of a page's head as attribute maps. */
function tags(html: string, name: "link" | "meta"): Record<string, string>[] {
  return [...html.matchAll(new RegExp(`<${name}\\s([^>]*?)/?>`, "g"))].map((m) =>
    Object.fromEntries([...m[1].matchAll(/([\w:-]+)="([^"]*)"/g)].map((a) => [a[1].toLowerCase(), a[2]])),
  );
}
const canonical = (html: string) => tags(html, "link").find((l) => l.rel === "canonical")?.href;
const hreflang = (html: string) =>
  Object.fromEntries(tags(html, "link").filter((l) => l.rel === "alternate" && l.hreflang).map((l) => [l.hreflang, l.href]));
const og = (html: string, property: string) => tags(html, "meta").find((m) => m.property === property)?.content;
const meta = (html: string, name: string) => tags(html, "meta").find((m) => m.name === name)?.content;
/** The root's share images (app/opengraph-image.tsx, twitter-image.tsx)
 *  with the build's hash in the URL: a link preview fetches a changed
 *  image again (lib/seo.ts). */
const OG_IMAGE = new RegExp(`^${SITE}/opengraph-image\\?[\\w-]+$`);
const X_IMAGE = new RegExp(`^${SITE}/twitter-image\\?[\\w-]+$`);
/** /de's own, in German (app/de/opengraph-image.tsx, twitter-image.tsx). */
const OG_IMAGE_DE = new RegExp(`^${SITE}/de/opengraph-image\\?[\\w-]+$`);
const X_IMAGE_DE = new RegExp(`^${SITE}/de/twitter-image\\?[\\w-]+$`);

const h1 = (page: Page) => page.getByRole("heading", { level: 1 }).first();
const switcher = (page: Page) => page.getByTestId("language-switcher").first();
const cookieLang = async (page: Page) => (await page.context().cookies()).find((c) => c.name === "cleo_lang")?.value;

test.describe("server HTML", () => {
  test("/de is German from the first byte: title, description, og:locale, hreflang, the hero", async ({ request }) => {
    const html = await serverHtml(request, "/de", { "accept-language": "en-US" });
    expect(html).toContain(`<title>${DE_TITLE}</title>`);
    expect(tags(html, "meta").find((m) => m.name === "description")?.content).toMatch(/^Filme mit dem Handy/);
    expect(og(html, "og:locale")).toBe("de_DE");
    expect(og(html, "og:locale:alternate")).toBe("en_US");
    expect(og(html, "og:url")).toBe(`${SITE}/de`);
    expect(og(html, "og:title")).toBe(DE_TITLE);
    expect(og(html, "og:image")).toMatch(OG_IMAGE_DE);
    expect(og(html, "og:image:alt")).toMatch(/^CleoCuts: Pausen raus/);
    expect(meta(html, "twitter:image")).toMatch(X_IMAGE_DE);
    expect(canonical(html)).toBe(`${SITE}/de`);
    expect(hreflang(html)).toEqual({ en: `${SITE}`, de: `${SITE}/de`, "x-default": `${SITE}` });
    // The content says German itself (<html lang> is the static "en").
    expect(html).toMatch(/<div class="[^"]*" lang="de">/);
    expect(html).toContain("Du redest.");
    expect(html).toContain("Kostenlos starten");
    expect(html).not.toContain("You talk.");
  });

  test("/ is English with the same alternates; the legal pages name themselves", async ({ request }) => {
    const html = await serverHtml(request, "/", { "accept-language": "en-US" });
    expect(html).toContain(`<title>${EN_TITLE}</title>`);
    expect(og(html, "og:locale")).toBe("en_US");
    expect(og(html, "og:url")).toBe(`${SITE}`);
    expect(canonical(html)).toBe(`${SITE}`);
    expect(hreflang(html)).toEqual({ en: `${SITE}`, de: `${SITE}/de`, "x-default": `${SITE}` });
    expect(html).toContain("You talk.");
    // The same share image as the pages without a card of their own.
    const app = await serverHtml(request, "/app");
    expect(og(app, "og:image")).toMatch(OG_IMAGE);
    expect(meta(app, "twitter:image")).toMatch(X_IMAGE);
    expect(og(html, "og:image")).toBe(og(app, "og:image"));
    expect(meta(html, "twitter:image")).toBe(meta(app, "twitter:image"));

    for (const [path, title] of [
      ["/imprint", "Imprint – Impressum"],
      ["/privacy", "Privacy policy – Datenschutz"],
      ["/terms", "Terms – Nutzungsbedingungen"],
    ]) {
      const page = await serverHtml(request, path);
      expect(canonical(page), path).toBe(`${SITE}${path}`);
      expect(og(page, "og:url"), path).toBe(`${SITE}${path}`);
      expect(og(page, "og:title"), path).toBe(`${title} · CleoCuts`);
      expect(og(page, "og:description"), path).not.toBe(og(html, "og:description"));
      expect(og(page, "og:image"), path).toBe(og(app, "og:image"));
      expect(meta(page, "twitter:image"), path).toBe(meta(app, "twitter:image"));
    }
  });

  test("robots.txt lets crawlers read /app's noindex; the sitemap lists /de with its alternates", async ({ request }) => {
    const robots = await (await request.get("/robots.txt")).text();
    expect(robots).toContain("Disallow: /__test__");
    expect(robots).not.toMatch(/Disallow: \/app/);
    const sitemap = await (await request.get("/sitemap.xml")).text();
    expect(sitemap).toContain(`<loc>${SITE}/de</loc>`);
    expect(sitemap).toContain(`hreflang="de"`);
  });

  test("the Content-Security-Policy is enforced (no report-only copy)", async ({ request }) => {
    for (const path of ["/", "/de", "/app"]) {
      const res = await request.get(path, { maxRedirects: 0, headers: { "accept-language": "en-US" } });
      const headers = res.headers();
      expect(headers["content-security-policy"], path).toContain("default-src 'self'");
      expect(headers["content-security-policy"], path).toContain("frame-ancestors 'none'");
      expect(headers["content-security-policy-report-only"], path).toBeUndefined();
    }
  });

  test("pictures are sent as they are: there is no service that makes others of them", async ({ request }) => {
    const picture = "/landing/video/tile-cafe.webp";
    expect((await request.get(picture)).headers()["content-type"]).toBe("image/webp");
    const res = await request.get("/_next/image", { params: { url: picture, w: 640, q: 75 } });
    expect(res.status()).toBe(404);
  });
});

test.describe("proxy: / → /de", () => {
  const status = async (request: APIRequestContext, headers: Record<string, string>) => {
    const res = await request.get("/", { headers, maxRedirects: 0 });
    return [res.status(), res.headers().location ?? null];
  };

  test("German visitors go to /de; an English pick, other languages and crawlers stay on /", async ({ request }) => {
    expect(await status(request, { "accept-language": "de-DE,de;q=0.9,en;q=0.8" })).toEqual([307, "/de"]);
    expect(await status(request, { "accept-language": "en-US", cookie: "cleo_lang=de" })).toEqual([307, "/de"]);
    expect(await status(request, { "accept-language": "de-DE", cookie: "cleo_lang=en" })).toEqual([200, null]);
    expect(await status(request, { "accept-language": "fr-FR,de;q=0.8" })).toEqual([200, null]);
    // Crawlers send no Accept-Language ("*" is no language either).
    expect(await status(request, { "accept-language": "*" })).toEqual([200, null]);
    // The client router's own requests (a link to / inside the site)
    // are left alone.
    expect((await status(request, { "accept-language": "de-DE", rsc: "1" }))[0]).toBe(200);
  });
});

test.describe("a German browser", () => {
  test.use({ locale: "de-DE" });

  test("opens / and gets /de, German through the hydration", async ({ page }) => {
    const hydration: string[] = [];
    page.on("console", (m) => {
      if (m.type() === "error" && /hydrat/i.test(m.text())) hydration.push(m.text());
    });
    await page.goto("/");
    await expect(page).toHaveURL(/\/de$/);
    await page.waitForLoadState("networkidle");
    await expect(h1(page)).toHaveText(/Du redest\.\s*Cleo schneidet\./);
    await expect(page.locator("html")).toHaveAttribute("lang", "de");
    await expect(switcher(page)).toHaveValue("de");
    await expect(page).toHaveTitle(DE_TITLE);
    // German came with the page: no language chunk fetched afterwards.
    await expect(page.locator("html")).toHaveAttribute("data-i18n", "en de");
    expect(hydration).toEqual([]);
  });

  test("tab titles follow the UI language, as the headings do @editor-v2", async ({ page, stub }) => {
    const job = await stub.seed("review");
    await page.goto("/app/new");
    await expect(page).toHaveTitle("Neues Video · CleoCuts");
    // Moving inside the app (client navigations; each route's metadata
    // brings the server's English title): still the screen's heading.
    const menu = (href: string) => page.locator(`nav a[href="${href}"]:visible`).first();
    await menu("/app").click();
    await expect(page).toHaveURL(/\/app$/);
    await expect(page).toHaveTitle("Projekte · CleoCuts");
    await menu("/app/settings").click();
    await expect(page).toHaveTitle("Einstellungen · CleoCuts");
    await menu("/app/new").click();
    await expect(page).toHaveTitle("Neues Video · CleoCuts");
    // A page load of /app (with a project, so it stays there).
    await openWithStorage(page, "/app", { [JOBS]: [jobEntry(job.id, "test.mp4")] });
    await expect(page.getByRole("heading", { level: 1, name: "Projekte" })).toBeAttached();
    await expect(page).toHaveTitle("Projekte · CleoCuts");
    await page.goto("/gibt-es-nicht");
    await expect(page).toHaveTitle("Seite nicht gefunden · CleoCuts");
    // The editor has no heading: the word "Editor" in the UI language.
    await page.evaluate(() => localStorage.setItem("cleocuts.lang", "fr"));
    await page.goto(`/app/edit/${job.id}`);
    await expect(page).toHaveTitle("Éditeur · CleoCuts");
  });

  test("a link to / inside the site is a client navigation: / in German, in place", async ({ page }) => {
    await page.goto("/gibt-es-nicht");
    await page.waitForLoadState("networkidle");
    await page.getByRole("link", { name: "Zur Startseite" }).click();
    await expect(h1(page)).toHaveText(/Du redest\./);
    await expect(page).toHaveURL(/:\d+\/$/);
    await expect(page).toHaveTitle(DE_TITLE);
  });

  test("picks English on /de: / in English, and it sticks; Deutsch goes back to /de — the focus stays on the switcher", async ({ page }) => {
    await page.goto("/de");
    await hydrated(switcher(page));
    await switcher(page).focus();
    await switcher(page).selectOption("en");
    await expect(page).toHaveURL(/\/$/);
    await expect(h1(page)).toHaveText(/You talk\./);
    await expect(page.locator("html")).toHaveAttribute("lang", "en");
    await expect(page).toHaveTitle(EN_TITLE);
    await expect(switcher(page)).toBeFocused();
    expect(await cookieLang(page)).toBe("en");

    // The pick sticks: the proxy leaves the German browser on /.
    await page.reload();
    await expect(page).toHaveURL(/\/$/);
    await expect(h1(page)).toHaveText(/You talk\./);

    await hydrated(switcher(page));
    await switcher(page).focus();
    await switcher(page).selectOption("de");
    await expect(page).toHaveURL(/\/de$/);
    await expect(h1(page)).toHaveText(/Du redest\./);
    await expect(switcher(page)).toBeFocused();
    expect(await cookieLang(page)).toBe("de");
  });
});

test.describe("a German browser whose cookie is gone", () => {
  test.use({ locale: "de-DE" });

  test("its English pick still keeps it on /: every page load writes the pick's cookie again", async ({ page, context }) => {
    // The proxy sees only the cookie, and a browser can drop one set from
    // script long before the stored pick (Safari: after 7 days).
    await page.goto("/imprint");
    await page.evaluate(() => localStorage.setItem("cleocuts.lang", "en"));
    await context.clearCookies();
    await page.reload();
    expect(await cookieLang(page)).toBe("en");
    await page.goto("/");
    await expect(page).toHaveURL(/:\d+\/$/);
    await expect(h1(page)).toHaveText(/You talk\./);
  });
});

test.describe("an English browser", () => {
  test("a shared /de link stays German (the URL decides), and other languages switch in place on /", async ({ page }) => {
    await page.goto("/de");
    await page.waitForLoadState("networkidle");
    await expect(h1(page)).toHaveText(/Du redest\./);
    await expect(page.locator("html")).toHaveAttribute("lang", "de");
    await expect(switcher(page)).toHaveValue("de");

    // French: no URL of its own — back to /, French in place.
    await hydrated(switcher(page));
    await switcher(page).selectOption("fr");
    await expect(page).toHaveURL(/\/$/);
    await expect(page.locator("html")).toHaveAttribute("lang", "fr");
    await expect(h1(page)).toHaveText(/Cleo coupe\./);
    await expect(page).toHaveTitle("CleoCuts : éditeur vidéo à commande vocale pour vidéos courtes");
    await switcher(page).selectOption("es");
    await expect(page).toHaveURL(/\/$/);
    await expect(h1(page)).toHaveText(/Cleo corta\./);
  });
});
