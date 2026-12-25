/**
 * The app shell (PR3, plan §6.2): on phones a top bar per screen and the
 * tab bar (Projects, Upload, Preview, Settings), from 960 px a sidebar;
 * the current place marked; the legal footer reachable above the tab
 * bar; no sideways scroll at 320 px in any language; one document while
 * an upload runs; the Upload tab brings a video waiting for "Let's go"
 * back and, after "Let's go", starts anew; on short landscape phones
 * only the tab bar stays; the editor has none. v2 only (@editor-v2).
 */
import type { Page } from "@playwright/test";
import { expect, test } from "./support/fixtures";
import { chooseFile, horizontalOverflow, job, JOBS, jobCard, openWithStorage, startGo } from "./support/app";
import { WEB } from "./support/env";

const LANGS = ["en", "de", "es", "fr", "pt", "it", "tr", "pl", "nl", "ru", "ja", "ko", "id", "hi"];
/** At 320 px the top bar of the screen after an export says its title
 *  whole in these. Not in Polish ("Wyeksportowano") and Russian
 *  ("Экспортировано"): one long word with no shorter one for it (and the
 *  projects' badge says the same); it ends in "…" there, the screen's
 *  <h1> says it whole. */
const FULL_BAR_TITLE = new Set(["en", "de", "es", "fr", "pt", "it", "tr", "nl", "ja", "ko", "id", "hi"]);

/** The menu of this viewport: the tab bar on phones, the sidebar from 960 px. */
const menu = (page: Page, mobile: boolean) => page.getByTestId(mobile ? "tabbar" : "sidebar");

/** A place of the menu, by its href. */
const place = (page: Page, mobile: boolean, href: string) => menu(page, mobile).locator(`a[href="${href}"]`);

test("four places, the current one marked; the legal footer above the tab bar", { tag: "@editor-v2" }, async ({ page }, info) => {
  const mobile = Boolean(info.project.use.isMobile);
  await openWithStorage(page, "/app/new");
  await expect(page.getByTestId("app-shell")).toBeVisible();
  await expect(menu(page, mobile)).toBeVisible();
  await expect(menu(page, !mobile)).toBeHidden();
  // One main menu, by its name.
  await expect(page.getByRole("navigation", { name: "Main menu" })).toHaveCount(1);
  for (const href of ["/app", "/app/new", "/app/preview", "/app/settings"]) {
    await expect(place(page, mobile, href), href).toBeVisible();
  }
  await expect(place(page, mobile, "/app/new")).toHaveAttribute("aria-current", "page");
  await expect(place(page, mobile, "/app/new")).toHaveText(mobile ? "Upload" : "Upload video");
  // No page header of before.
  await expect(page.getByRole("link", { name: "CleoCuts home" })).toHaveCount(0);

  // Through the menu: Projects (empty: it says so), Preview, Settings.
  await place(page, mobile, "/app").click();
  await expect(page).toHaveURL(`${WEB}/app`);
  await expect(page.getByTestId("projects-empty")).toContainText("No projects yet");
  await expect(place(page, mobile, "/app")).toHaveAttribute("aria-current", "page");
  await place(page, mobile, "/app/preview").click();
  await expect(page.getByTestId("preview-empty")).toBeVisible();
  await expect(place(page, mobile, "/app/preview")).toHaveAttribute("aria-current", "page");
  // The imprint link stays reachable: above the tab bar at the page's end.
  // (Checked here: Settings shows the legal links in its own Legal group
  // and no footer under it since Dec 2026, e2e/settings.spec.ts.)
  await page.evaluate(() => window.scrollTo(0, document.documentElement.scrollHeight));
  const imprint = page.locator("[data-site-footer]").getByRole("link", { name: "Imprint" });
  await expect(imprint).toBeInViewport();
  if (mobile) {
    const bar = await page.getByTestId("tabbar").boundingBox();
    const link = await imprint.boundingBox();
    expect(link!.y + link!.height).toBeLessThanOrEqual(bar!.y);
    // A finger hits each of the three.
    for (const el of await page.locator("[data-site-footer]").getByRole("link").all())
      expect((await el.boundingBox())!.height, await el.innerText()).toBeGreaterThanOrEqual(44);
  }
  await place(page, mobile, "/app/settings").click();
  await expect(page.getByTestId("settings")).toBeVisible();
  await expect(place(page, mobile, "/app/settings")).toHaveAttribute("aria-current", "page");
  // The heading of the screen: above it on desktop; for screen readers
  // on phones, where the top bar shows the title.
  await expect(page.getByRole("heading", { level: 1, name: "Settings" })).toHaveCount(1);
  // The page still reaches the screen's edges (safe areas) after going
  // from screen to screen: Next renders each screen's viewport anew.
  await expect
    .poll(() => page.evaluate(() => [...document.querySelectorAll('meta[name="viewport"]')].map((m) => (m as HTMLMetaElement).content)))
    .toEqual([expect.stringContaining("viewport-fit=cover")]);

  // Settings' own imprint link: above the tab bar at the page's end, the
  // legal footer not under it.
  await page.evaluate(() => window.scrollTo(0, document.documentElement.scrollHeight));
  const own = page.getByTestId("settings-legal").getByRole("link", { name: "Imprint" });
  await expect(own).toBeInViewport();
  await expect(page.locator("[data-site-footer]")).toBeHidden();
  if (mobile) {
    const bar = await page.getByTestId("tabbar").boundingBox();
    const link = await own.boundingBox();
    expect(link!.y + link!.height).toBeLessThanOrEqual(bar!.y);
  }
  // The skip link is the first thing Tab reaches on a screen just opened
  // (after a click, Tab goes on from there).
  await page.reload();
  await expect(page.getByTestId("settings")).toBeVisible();
  await page.keyboard.press("Tab");
  const skip = page.getByRole("link", { name: "Skip to content" });
  await expect(skip).toBeFocused();
  await expect(skip).toHaveAttribute("href", "#main");
  // It leads to the screen, with no history entry.
  await page.keyboard.press("Enter");
  await expect(page.locator("main#main")).toBeFocused();
  await expect(page).toHaveURL(`${WEB}/app/settings`);
});

test("320 px: no sideways scroll in any language (New video, Choose captions, the tab bar, Projects, Exported)", { tag: "@editor-v2" }, async ({ page, stub }, info) => {
  test.skip(!info.project.use.isMobile, "phones");
  test.setTimeout(300_000);
  await page.setViewportSize({ width: 320, height: 640 });
  const done = await stub.seed("done");
  await openWithStorage(page, "/app/new", { [JOBS]: [job(done.id, "Mein_sehr_langer_Projektname_ohne_Leerzeichen.mp4")] });
  /** The app in `lang`, chosen in Settings, its messages loaded. */
  const speak = async (lang: string) => {
    await place(page, true, "/app/settings").click();
    await page.getByTestId("language-switcher").selectOption(lang);
    await expect(page.locator("html")).toHaveAttribute("lang", lang);
    if (lang !== "en") await expect(page.locator(`html[data-i18n~="${lang}"]`)).toHaveCount(1);
  };
  // New video, before a video is picked.
  for (const lang of LANGS) {
    await speak(lang);
    await place(page, true, "/app/new").click();
    await expect(page.getByTestId("start-screen")).toHaveAttribute("data-screen", "pick");
    await expect.poll(() => horizontalOverflow(page), { message: `new video ${lang}` }).toBeLessThanOrEqual(1);
  }
  await chooseFile(page, { name: "breit.mp4", mimeType: "video/mp4", buffer: await stub.media("grid.mp4") });
  await expect(page.getByTestId("start-screen")).toHaveAttribute("data-screen", "style");
  const tabs = page.getByTestId("tabbar").getByRole("link");
  for (const lang of LANGS) {
    // The language changes in Settings; Upload brings the waiting video back.
    await speak(lang);
    await expect.poll(() => horizontalOverflow(page), { message: `settings ${lang}` }).toBeLessThanOrEqual(1);
    // "App language" stays whole words next to (or above) its value.
    const split = await page.getByTestId("settings-language-name").evaluate((el) => {
      const text = el.firstChild as Text;
      return [...text.data.matchAll(/[^\s-]+/g)]
        .filter((m) => {
          const r = document.createRange();
          r.setStart(text, m.index!);
          r.setEnd(text, m.index! + m[0].length);
          return r.getClientRects().length > 1;
        })
        .map((m) => m[0]);
    });
    expect(split, `App language, ${lang}`).toEqual([]);
    await place(page, true, "/app").click();
    await expect(jobCard(page, "Mein_sehr_langer")).toHaveAttribute("data-state", "exported");
    await expect.poll(() => horizontalOverflow(page), { message: `projects ${lang}` }).toBeLessThanOrEqual(1);
    // The screen after an export: "Exported" and Done in the top bar,
    // Share and the post text's Copy; no platform row on a phone.
    await jobCard(page, "Mein_sehr_langer").getByTestId("job-card-open").click();
    await expect(page.getByTestId("preview")).toHaveAttribute("data-state", "done");
    await expect(page.getByTestId("topbar").getByTestId("done-close")).toBeVisible();
    await expect(page.getByTestId("done-copy")).toBeVisible();
    await expect(page.getByTestId("done-platform")).toHaveCount(0);
    await expect.poll(() => horizontalOverflow(page), { message: `exported ${lang}` }).toBeLessThanOrEqual(1);
    // The bar's title whole, not "Exporti…" (review R5).
    if (FULL_BAR_TITLE.has(lang)) {
      const title = page.getByTestId("topbar").locator('[aria-hidden="true"] > span');
      expect(await title.evaluate((el) => el.scrollWidth - el.clientWidth), `bar title ${lang}: ${await title.textContent()}`).toBeLessThanOrEqual(0);
    }
    await place(page, true, "/app/new").click();
    await expect(page.getByTestId("start-screen")).toHaveAttribute("data-screen", "style");
    await expect.poll(() => horizontalOverflow(page), { message: `choose captions ${lang}` }).toBeLessThanOrEqual(1);
    // Every tab label inside its tab (two lines at most).
    for (const tab of await tabs.all()) {
      const fits = await tab.evaluate((el) => {
        const label = el.lastElementChild as HTMLElement;
        // (Clamped at two lines: a third would be cut off, not overflow.)
        return label.scrollWidth <= label.clientWidth + 1 && label.scrollHeight <= label.clientHeight + 1 && label.getClientRects().length > 0;
      });
      expect(fits, `${lang}: ${await tab.textContent()}`).toBe(true);
    }
  }
  await page.getByTestId("start-cancel").click();
  await expect(page.getByTestId("start-screen")).toHaveAttribute("data-screen", "pick");
});

test("desktop: the sidebar; one document from screen to screen while an upload runs", { tag: "@editor-v2" }, async ({ page, stub }, info) => {
  test.skip(Boolean(info.project.use.isMobile), "desktop");
  await openWithStorage(page, "/app/new");
  await expect(page.getByTestId("sidebar")).toBeVisible();
  await expect(page.getByTestId("tabbar")).toBeHidden();
  await chooseFile(page, { name: "lang.mp4", mimeType: "video/mp4", buffer: await stub.media("speech.mp4") });
  await expect(page.getByTestId("start-screen")).toHaveAttribute("data-screen", "style");
  await page.evaluate(() => {
    (window as unknown as { __sameDocument: boolean }).__sameDocument = true;
  });
  for (const href of ["/app", "/app/preview", "/app/settings", "/app/new"]) {
    await place(page, false, href).click();
    await expect(page).toHaveURL(`${WEB}${href}`);
  }
  expect(await page.evaluate(() => (window as unknown as { __sameDocument?: boolean }).__sameDocument)).toBe(true);
  // The waiting video is still there, its upload going on.
  await expect(page.getByTestId("start-screen")).toHaveAttribute("data-screen", "style");
  await expect(page.getByTestId("start-upload-status")).toBeVisible();
});

test("Upload with a waiting video brings it back; after Let's go it starts anew", { tag: "@editor-v2" }, async ({ page, stub }, info) => {
  const mobile = Boolean(info.project.use.isMobile);
  await openWithStorage(page, "/app/new");
  await chooseFile(page, { name: "warte.mp4", mimeType: "video/mp4", buffer: await stub.media("grid.mp4") });
  await expect(page.getByTestId("start-screen")).toHaveAttribute("data-screen", "style");
  await page.getByTestId("start-style-neon").click();
  await place(page, mobile, "/app").click();
  await expect(jobCard(page, "warte.mp4").getByTestId("job-card-status")).toHaveText("Waiting for “Let’s go”");
  await place(page, mobile, "/app/new").click();
  await expect(page.getByTestId("start-screen")).toHaveAttribute("data-screen", "style");
  await expect(page.getByTestId("start-style-neon")).toHaveAttribute("aria-checked", "true");
  // Upload again on the screen itself: still the waiting video.
  await place(page, mobile, "/app/new").click();
  await expect(page.getByTestId("start-screen")).toHaveAttribute("data-screen", "style");
  await startGo(page);
  await expect(page).toHaveURL(`${WEB}/app`, { timeout: 30_000 });
  await expect(jobCard(page, "warte.mp4")).toBeVisible();
  await place(page, mobile, "/app/new").click();
  await expect(page.getByTestId("start-screen")).toHaveAttribute("data-screen", "pick");
});

test("Upload after Let's go while its upload still goes: a new start, the video goes on", { tag: "@editor-v2" }, async ({ page, stub }, info) => {
  const mobile = Boolean(info.project.use.isMobile);
  await openWithStorage(page, "/app/new");
  // The upload API answers once released: the upload is still going.
  let release!: () => void;
  const held = new Promise<void>((r) => (release = r));
  await page.route("**/uploads/**", async (r) => {
    await held;
    await r.continue().catch(() => {});
  });
  await chooseFile(page, { name: "weiter.mp4", mimeType: "video/mp4", buffer: await stub.media("grid.mp4") });
  await expect(page.getByTestId("start-screen")).toHaveAttribute("data-screen", "style");
  await startGo(page);
  await expect(page.getByTestId("start-go")).toHaveAttribute("data-state", "waiting");
  await place(page, mobile, "/app/new").click();
  await expect(page.getByTestId("start-screen")).toHaveAttribute("data-screen", "pick");
  release();
  await place(page, mobile, "/app").click();
  await expect(jobCard(page, "weiter.mp4")).not.toHaveAttribute("data-state", /^upload/, { timeout: 30_000 });
});

test("phones: the keyboard's focus lands clear of both bars; the bars' own buttons don't move the page", { tag: "@editor-v2" }, async ({ page, stub }, info) => {
  test.skip(!info.project.use.isMobile, "phones");
  await page.setViewportSize({ width: 390, height: 600 });
  // Einstellungen: every row Tab reaches is clear of the top bar and the
  // tab bar (the page scrolls it there).
  await openWithStorage(page, "/app/settings");
  await expect(page.getByTestId("settings")).toBeVisible();
  const clear = () =>
    page.evaluate(() => {
      const el = document.activeElement as HTMLElement | null;
      if (!el || !el.closest("#main")) return null;
      const r = el.getBoundingClientRect();
      const top = document.querySelector("[data-testid=topbar]")!.getBoundingClientRect().bottom;
      const tabs = document.querySelector("[data-testid=tabbar]")!.getBoundingClientRect().top;
      return { name: el.textContent?.trim().slice(0, 30) ?? el.tagName, ok: r.top >= top - 1 && r.bottom <= tabs + 1 };
    });
  let seen = 0;
  for (let i = 0; i < 12; i++) {
    await page.keyboard.press("Tab");
    const at = await clear();
    if (!at) continue;
    seen++;
    expect(at.ok, `${at.name} clear of the bars`).toBe(true);
  }
  expect(seen).toBeGreaterThanOrEqual(4);

  // A scrolled Vorschau: its ⋯ in the top bar takes the focus where it is.
  const review = await stub.seed("review");
  await openWithStorage(page, `/app/p/${review.id}`, { [JOBS]: [job(review.id, "lang.mp4")] });
  await expect(page.getByTestId("preview")).toHaveAttribute("data-state", "ready");
  await page.evaluate(() => window.scrollTo(0, 200));
  const before = await page.evaluate(() => window.scrollY);
  expect(before).toBeGreaterThan(0);
  await page.getByTestId("topbar").getByTestId("job-card-menu").focus();
  await expect(page.getByTestId("topbar").getByTestId("job-card-menu")).toBeFocused();
  expect(await page.evaluate(() => window.scrollY)).toBe(before);
});

test("phones: a row in view but under the tab bar comes out when the keyboard focuses it (WCAG 2.4.11)", { tag: ["@editor-v2", "@safari"] }, async ({ page }, info) => {
  test.skip(!info.project.use.isMobile, "phones");
  // CI's Chromium 141 left Einstellungen' "Try “Cleo cut”" there: a row in
  // the viewport counted as visible, the tab bar over it or not. The shell
  // brings it out (components/shell/AppShell, useFocusClearOfBars).
  await page.setViewportSize({ width: 390, height: 600 });
  await openWithStorage(page, "/app/settings");
  await expect(page.getByTestId("settings")).toBeVisible();
  const row = page.getByTestId("settings-voice");
  const foot = await row.evaluate((el) => el.getBoundingClientRect().bottom + window.scrollY);
  // The viewport ends 20 px under the row: the row in view, its foot
  // under the tab bar.
  const height = Math.ceil(foot) + 20;
  await page.setViewportSize({ width: 390, height });
  await page.evaluate(() => window.scrollTo(0, 0));
  const where = async () => {
    const r = (await row.boundingBox())!;
    const bar = (await page.getByTestId("tabbar").boundingBox())!;
    const top = (await page.getByTestId("topbar").boundingBox())!;
    return { top: r.y, foot: r.y + r.height, tabbar: bar.y, topbar: top.y + top.height };
  };
  const before = await where();
  expect(before.foot).toBeGreaterThan(before.tabbar);
  expect(before.foot).toBeLessThanOrEqual(height);

  // By Tab, as a keyboard user gets there.
  for (let i = 0; i < 12 && !(await row.evaluate((el) => el === document.activeElement)); i++) await page.keyboard.press("Tab");
  await expect(row).toBeFocused();
  let at = await where();
  expect(at.foot, "Tab: the row's foot above the tab bar").toBeLessThanOrEqual(at.tabbar + 1);
  expect(at.top, "Tab: the row under the top bar").toBeGreaterThanOrEqual(at.topbar - 1);

  // Focused again without the browser's own scroll (preventScroll), as an
  // engine that counts it visible leaves it: the shell alone brings it out.
  await page.keyboard.press("Shift+Tab");
  await expect(row).not.toBeFocused();
  await page.evaluate(() => window.scrollTo(0, 0));
  await row.evaluate((el) => (el as HTMLElement).focus({ preventScroll: true }));
  await expect(row).toBeFocused();
  at = await where();
  expect(at.foot, "focus(): the row's foot above the tab bar").toBeLessThanOrEqual(at.tabbar + 1);
  expect(at.top, "focus(): the row under the top bar").toBeGreaterThanOrEqual(at.topbar - 1);
});

test("short landscape phones: only the tab bar stays", { tag: "@editor-v2" }, async ({ page }, info) => {
  test.skip(!info.project.use.isMobile, "phones");
  for (const size of [
    { width: 844, height: 390 },
    { width: 320, height: 256 },
  ]) {
    await page.setViewportSize(size);
    await openWithStorage(page, "/app/settings");
    await expect(page.getByTestId("settings")).toBeVisible();
    const positions = await page.evaluate(() => ({
      top: getComputedStyle(document.querySelector("[data-testid=topbar]")!).position,
      tabs: getComputedStyle(document.querySelector("[data-testid=tabbar]")!).position,
    }));
    expect(positions, `${size.width}x${size.height}`).toEqual({ top: "static", tabs: "fixed" });
    await expect.poll(() => horizontalOverflow(page), { message: `${size.width}x${size.height}` }).toBeLessThanOrEqual(1);
  }
});

test("the editor has no shell; its back goes to the Vorschau, which has", { tag: "@editor-v2" }, async ({ page, stub }) => {
  const review = await stub.seed("review");
  await openWithStorage(page, `/app/p/${review.id}`, { "cleocuts.editor.tourDone.v1": "1" });
  await expect(page.getByTestId("app-shell")).toBeVisible();
  await page.getByTestId("preview-refine").click();
  await expect(page).toHaveURL(`${WEB}/app/edit/${review.id}`);
  await expect(page.getByTestId("app-shell")).toHaveCount(0);
  await expect(page.getByTestId("tabbar")).toHaveCount(0);
  await page.getByTestId("editor-back").click();
  await expect(page).toHaveURL(`${WEB}/app/p/${review.id}`);
  await expect(page.getByTestId("app-shell")).toBeVisible();
});

test("a link with ?editor=v1 opens the old app in its own tab: every other one, and the next visit, has this one", { tag: "@editor-v2" }, async ({ page, context }) => {
  await openWithStorage(page, "/app/new?editor=v1");
  await expect(page.getByTestId("picker")).toBeVisible();
  // It stays the old one in this tab …
  await page.goto("/app/new");
  await expect(page.getByTestId("picker")).toBeVisible();
  await expect(page.getByTestId("app-shell")).toHaveCount(0);
  // … and is this one in another, with Settings; also where a build of before
  // had kept the choice for good.
  await page.evaluate(() => localStorage.setItem("cleocuts.editor.version.v1", "v1"));
  const other = await context.newPage();
  await other.goto("/app/settings");
  await expect(other.getByTestId("app-shell")).toBeVisible();
  await expect(other.getByTestId("settings")).toBeVisible();
  await expect.poll(() => other.evaluate(() => localStorage.getItem("cleocuts.editor.version.v1"))).toBeNull();
});

test("Projects with nothing: the first screen goes on to New video, the menu shows it empty", { tag: "@editor-v2" }, async ({ page }, info) => {
  const mobile = Boolean(info.project.use.isMobile);
  await openWithStorage(page, "/app");
  await expect(page).toHaveURL(`${WEB}/app/new`);
  await place(page, mobile, "/app").click();
  await expect(page).toHaveURL(`${WEB}/app`);
  const empty = page.getByTestId("projects-empty");
  await expect(empty).toContainText("Upload a video. Cleo cuts it and adds captions.");
  await empty.getByRole("link", { name: "Upload video" }).click();
  await expect(page).toHaveURL(`${WEB}/app/new`);
});
