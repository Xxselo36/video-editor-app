/**
 * Einstellungen (/app/settings; PR3 plan D16, Dec 2026: the owner's "isn't
 * it too thin?"): the app's language; every voice command in its colour
 * and the voice test; Help (the editor tour once more, feedback by e-mail);
 * the app on the phone (phones only and not in the installed app: Safari's
 * steps on an iPhone, the browser's install prompt on Android); Your data
 * (where the projects are remembered, when they go by themselves, deleting
 * all of them); the legal pages, with no legal footer under them; the beta
 * note. Without accounts: no account group. v2 only.
 */
import { devices, type Page } from "@playwright/test";
import { BETA_RETENTION_DAYS, OPERATOR, mailto } from "../src/lib/legal";
import { expect, test } from "./support/fixtures";
import { chooseFile, horizontalOverflow, job, JOBS, LANG_KEY, LANGS, openWithStorage, readStorage, storedJobs } from "./support/app";
import { API, WEB } from "./support/env";
import { TOUR_DONE } from "./support/vorschau";

const TAG = { tag: "@editor-v2" };
const TOUR_KEY = "cleocuts.editor.tourDone.v1";

/** A place of the menu (the tab bar on phones, the sidebar from 960 px), by its href. */
const place = (page: Page, mobile: boolean, href: string) =>
  page.getByTestId(mobile ? "tabbar" : "sidebar").locator(`a[href="${href}"]`);

/** The screen is in the browser's hands (hydrated) and its lazy row is in:
 *  the delete row's note, which only the loaded row shows (no projects). */
const settled = (page: Page, note = "No projects to delete.") =>
  expect(page.getByTestId("settings-delete-all-note")).toHaveText(note);

/** The computed colour of `css` in the page (a token, e.g. "var(--danger)"). */
const colourOf = (page: Page, css: string) =>
  page.evaluate((value) => {
    const probe = document.createElement("span");
    probe.style.color = value;
    document.body.append(probe);
    const c = getComputedStyle(probe).color;
    probe.remove();
    return c;
  }, css);

/** An interrupted upload's resume record (lib/uploadResume), as a reload
 *  leaves it: New video offers to continue it. */
async function seedResume(page: Page, name: string) {
  await page.evaluate(
    (name) =>
      new Promise<void>((resolve, reject) => {
        const req = indexedDB.open("cleocuts-uploads", 1);
        req.onupgradeneeded = () => {
          if (!req.result.objectStoreNames.contains("uploads")) req.result.createObjectStore("uploads", { keyPath: "fp" });
        };
        req.onerror = () => reject(req.error);
        req.onsuccess = () => {
          const tx = req.result.transaction("uploads", "readwrite");
          const now = Date.now();
          tx.objectStore("uploads").put({
            v: 2,
            fp: "m1:60000000:ab12",
            name,
            size: 60_000_000,
            ticket: "t",
            storage_key: "uploads/x.mov",
            part_size: 16 * 1024 * 1024,
            parts_total: 4,
            done: [1, 2],
            created_at: now - 600_000,
            updated_at: now - 600_000,
            expires_at: now + 86_400_000,
          });
          tx.oncomplete = () => resolve();
          tx.onerror = () => reject(tx.error);
        };
      }),
    name,
  );
}

/** Resume records left in this browser. */
const resumeRecords = (page: Page) =>
  page.evaluate(
    () =>
      new Promise<number>((resolve) => {
        const req = indexedDB.open("cleocuts-uploads", 1);
        req.onupgradeneeded = () => {
          if (!req.result.objectStoreNames.contains("uploads")) req.result.createObjectStore("uploads", { keyPath: "fp" });
        };
        req.onerror = () => resolve(-1);
        req.onsuccess = () => {
          const count = req.result.transaction("uploads").objectStore("uploads").count();
          count.onsuccess = () => resolve(count.result);
          count.onerror = () => resolve(-1);
        };
      }),
  );

test("the app's language, every group in its place, the voice test, the legal pages, the beta note", TAG, async ({ page }, info) => {
  const mobile = Boolean(info.project.use.isMobile);
  await openWithStorage(page, "/app/settings");
  const settings = page.getByTestId("settings");
  await expect(settings).toBeVisible();
  await expect(page.getByRole("heading", { level: 1, name: "Settings" })).toHaveCount(1);
  await settled(page);

  // The groups, in this order ("App on your phone" on phones only, below).
  const groups = () => settings.locator("section").evaluateAll((els) => els.map((el) => el.getAttribute("data-testid")));
  const titles = () => settings.getByRole("heading", { level: 2 }).allTextContents();
  const install = mobile ? ["settings-install"] : [];
  expect(await groups()).toEqual(["settings-voice-group", "settings-help", ...install, "settings-data", "settings-legal"]);
  expect(await titles()).toEqual(["Voice commands", "Help", ...(mobile ? ["App on your phone"] : []), "Your data", "Legal"]);

  // Language: the whole app follows, the menu too.
  const select = page.getByTestId("language-switcher");
  await expect(select).toHaveValue("en");
  await select.selectOption("de");
  await expect(page.locator("html")).toHaveAttribute("lang", "de");
  await expect(page.getByRole("heading", { level: 1, name: "Einstellungen" })).toHaveCount(1);
  await expect(place(page, mobile, "/app/settings")).toHaveText("Einstellungen");
  await expect(settings).toContainText("App-Sprache");
  await expect.poll(titles).toEqual(["Sprachbefehle", "Hilfe", ...(mobile ? ["App aufs Handy"] : []), "Deine Daten", "Rechtliches"]);
  await page.reload();
  await expect(page.getByTestId("language-switcher")).toHaveValue("de");
  await page.getByTestId("language-switcher").selectOption("en");
  await expect(page.locator("html")).toHaveAttribute("lang", "en");

  // The voice test opens from its row and gives focus back on Escape.
  const voice = page.getByTestId("settings-voice");
  await expect(voice).toHaveText(/Try “Cleo cut”/);
  await voice.click();
  const dialog = page.getByTestId("dialog-voice-test");
  await expect(dialog).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(dialog).toBeHidden();
  await expect(voice).toBeFocused();

  // The legal pages and the beta note; no account without accounts.
  const legal = page.getByTestId("settings-legal");
  for (const [name, href] of [
    ["Imprint", "/imprint"],
    ["Privacy", "/privacy"],
    ["Terms", "/terms"],
  ] as const) {
    await expect(legal.getByRole("link", { name })).toHaveAttribute("href", href);
  }
  await expect(settings).toContainText("You're using the CleoCuts beta.");
  await expect(page.getByTestId("settings-account")).toHaveCount(0);
  await expect(page.getByTestId("settings-delete-account")).toHaveCount(0);
  // Rows a thumb can hit.
  for (const row of await settings.locator("a, button, label").all()) {
    const box = await row.boundingBox();
    if (box) expect(box.height, (await row.textContent()) ?? "").toBeGreaterThanOrEqual(44);
  }
  await legal.getByRole("link", { name: "Imprint" }).click();
  await expect(page).toHaveURL(`${WEB}/imprint`);
  // (Nobody has one to delete: no page that says it is gone.)
  expect((await page.goto("/deleted"))?.status()).toBe(404);
});

test("the voice commands at a glance: five rows, each in its colour, “Cleo stop” and “Cleo go” as one", TAG, async ({ page }) => {
  await openWithStorage(page, "/app/settings");
  const rows = page.getByTestId("settings-commands").getByRole("listitem");
  await expect(rows).toHaveCount(5);
  // A list to VoiceOver too (Safari drops it with the bullets).
  await expect(page.getByTestId("settings-commands")).toHaveAttribute("role", "list");
  const expected: [string, string[], string[]][] = [
    ["start", ["Cleo start"], ["Begin your take"]],
    ["cut", ["Cleo cut"], ["Redo, discard current take"]],
    ["keep", ["Cleo keep"], ["Confirm take, next scene"]],
    ["finish", ["Cleo finish"], ["End video, cut everything after"]],
    ["stopgo", ["Cleo stop", "Cleo go"], ["Skip one bad sentence (pair with “Cleo go”)", "Resume after “Cleo stop”"]],
  ];
  const colours = new Set<string>();
  for (const [i, [tone, said, does]] of expected.entries()) {
    const row = rows.nth(i);
    await expect(row).toHaveAttribute("data-testid", `settings-cmd-${tone}`);
    // Said in English in every language (marked so, and kept from a page
    // translator), in the language's quotes.
    await expect(row.locator('[lang="en"]')).toHaveText(said);
    for (const word of await row.locator('[lang="en"]').all()) await expect(word).toHaveAttribute("translate", "no");
    await expect(row).toContainText(said.map((c) => `“${c}”`).join(" / "));
    await expect(row).toContainText(does.join(" · "));
    // Its fixed colour (cleocuts-brand: --cmd-start, -cut, -keep, -finish, -stopgo).
    const want = await colourOf(page, `var(--cmd-${tone})`);
    for (const word of await row.locator('[lang="en"]').all()) {
      expect(await word.evaluate((el) => getComputedStyle(el).color), tone).toBe(want);
    }
    colours.add(want);
  }
  expect(colours.size).toBe(5);

  // German: its quotes and words; the commands stay English.
  await page.getByTestId("language-switcher").selectOption("de");
  await expect(rows.nth(0)).toContainText("„Cleo start“");
  await expect(rows.nth(0)).toContainText("Deinen Take beginnen");
  await expect(rows.nth(4)).toContainText("„Cleo stop“ / „Cleo go“");
  await expect(rows.nth(4)).toContainText("Einen schlechten Satz überspringen (zusammen mit „Cleo go“) · Weiter nach „Cleo stop“");
  await expect(page.getByTestId("settings-voice")).toHaveText("„Cleo cut“ ausprobieren");
});

test("Help: “Show the editor tour again” starts the tour the next time a project opens in the editor", TAG, async ({ page, stub }) => {
  const review = await stub.seed("review");
  await openWithStorage(page, "/app/settings", { ...TOUR_DONE, [LANG_KEY]: "en" });
  const tour = page.getByTestId("settings-tour");
  const note = page.getByTestId("settings-tour-note");
  await expect(tour).toContainText("Show the editor tour again");
  await expect(note).toHaveText("A short walk through the editor");
  await tour.click();
  // It says when, honestly: it needs a project, so not from here.
  await expect(note).toHaveText("It starts the next time you open a project in the editor.");
  await expect(page.getByRole("status").filter({ hasText: "It starts the next time you open a project" })).toHaveCount(1);
  await expect(page).toHaveURL(`${WEB}/app/settings`);
  expect(await readStorage(page, TOUR_KEY)).toBeNull();
  expect(await page.evaluate((k) => localStorage.getItem(k), LANG_KEY)).toBe("en");
  // Back here later (a reload): the row still says so, without announcing it again.
  await page.reload();
  await expect(note).toHaveText("It starts the next time you open a project in the editor.");
  await expect(page.getByRole("status").filter({ hasText: "It starts the next time you open a project" })).toHaveCount(0);
  // The next project opened in the editor: the tour, from its first step.
  await page.goto(`/app?job=${review.id}`);
  await expect(page.getByTestId("editor-v2")).toBeVisible({ timeout: 45_000 });
  await expect(page.getByTestId("ed-tour")).toBeVisible({ timeout: 30_000 });
  await expect(page.getByTestId("ed-tour")).toContainText("1/4");
});

test("Help: “Send feedback” writes to our public address, with only the app's language and the page in it", TAG, async ({ page }) => {
  await openWithStorage(page, "/app/settings");
  const feedback = page.getByTestId("settings-feedback");
  await expect(feedback).toContainText("Send feedback");
  await expect(feedback).toContainText(OPERATOR.email);
  await expect(feedback).toHaveAttribute(
    "href",
    mailto(OPERATOR.email, { subject: "Feedback on CleoCuts", body: ["", "", "App language: English · Page: Settings"] }),
  );
  await page.getByTestId("language-switcher").selectOption("de");
  await expect(feedback).toContainText("Feedback senden");
  await expect(feedback).toHaveAttribute(
    "href",
    mailto(OPERATOR.email, { subject: "Feedback zu CleoCuts", body: ["", "", "App-Sprache: Deutsch · Seite: Einstellungen"] }),
  );
});

test("Your data: where the projects are remembered, when they go by themselves; nothing to delete without projects", TAG, async ({ page }) => {
  await openWithStorage(page, "/app/settings");
  await settled(page);
  const where = page.getByTestId("settings-data-where");
  await expect(where).toContainText("Only in this browser");
  await expect(where).toContainText("Only this browser remembers your projects.");
  // Safari's own clearing too (WebKit's 7-day cap on site storage; review C4).
  await expect(where).toContainText("Safari can also clear it after a week without a visit.");
  const retention = page.getByTestId("settings-data-retention");
  await expect(retention).toContainText(`Deleted after ${BETA_RETENTION_DAYS} days`);
  await expect(retention).toContainText(
    `A project that isn't changed for ${BETA_RETENTION_DAYS} days is deleted automatically, videos included. Every change starts the ${BETA_RETENTION_DAYS} days again.`,
  );
  const row = page.getByTestId("settings-delete-all");
  await expect(row).toBeDisabled();
  // Deleting is red (--danger), never the brand's violet.
  const name = row.getByText("Delete all my projects");
  expect(await name.evaluate((el) => getComputedStyle(el).color)).toBe(await colourOf(page, "var(--danger)"));

  await page.getByTestId("language-switcher").selectOption("de");
  await expect(where).toContainText("Nur in diesem Browser");
  await expect(where).toContainText("Safari kann sie auch nach einer Woche ohne Besuch löschen.");
  await expect(retention).toContainText(`Nach ${BETA_RETENTION_DAYS} Tagen gelöscht`);
  await settled(page, "Keine Projekte zum Löschen.");
  await expect(row).toContainText("Alle meine Projekte löschen");
});

test("Delete all my projects: the count; Cancel and Escape keep everything; a partial failure says how many; the next try deletes the rest", TAG, async ({ page, stub }, info) => {
  const mobile = Boolean(info.project.use.isMobile);
  const seeded = [
    await stub.seed("done", { filename: "Eins.mp4" }),
    await stub.seed("done", { filename: "Zwei.mp4" }),
    await stub.seed("done", { filename: "Drei.mp4" }),
  ];
  const ids = seeded.map((s) => s.id);
  await openWithStorage(page, "/app/settings", {
    [JOBS]: seeded.map((s, i) => job(s.id, s.filename, (i + 1) * 60_000)),
    [LANG_KEY]: "en",
    ...TOUR_DONE,
  });
  const deletes: string[] = [];
  page.on("request", (r) => {
    if (r.method() === "DELETE") deletes.push(new URL(r.url()).pathname);
  });
  const row = page.getByTestId("settings-delete-all");
  const dialog = page.getByTestId("dialog-delete-all");
  const cancel = dialog.getByRole("button", { name: "Cancel" });
  const confirm = page.getByTestId("delete-all-confirm");
  await expect(row).toBeEnabled();

  // The dialog names the count and that it can't be undone; Cancel has the
  // focus, and Cancel and Escape delete nothing.
  await row.click();
  await expect(dialog.getByRole("heading")).toHaveText("Delete all projects?");
  await expect(page.getByTestId("delete-all-body")).toHaveText(
    "3 projects in this browser and their videos will be deleted, here and on our servers. Projects in other browsers stay. This can't be undone.",
  );
  await expect(cancel).toBeFocused();
  await expect(confirm).toHaveText("Delete all");
  await cancel.click();
  await expect(dialog).toHaveCount(0);
  await expect(row).toBeFocused();
  await row.click();
  await expect(dialog).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(dialog).toHaveCount(0);
  expect(deletes).toEqual([]);
  for (const id of ids) expect(await stub.job(id), id).not.toBeNull();

  // The server can't delete one of them right now. Tapped twice: one run.
  await page.route(`${API}/jobs/${ids[1]}`, (r) =>
    r.request().method() === "DELETE" ? r.fulfill({ status: 500, contentType: "application/json", body: "{}" }) : r.fallback(),
  );
  await row.click();
  await confirm.dblclick();
  const error = page.getByTestId("delete-all-error");
  await expect(error).toHaveText("1 of 3 couldn't be deleted. Try again in a moment.");
  await expect(error).toBeFocused();
  expect([...deletes].sort()).toEqual(ids.map((id) => `/jobs/${id}`).sort());
  expect(await stub.job(ids[0])).toBeNull();
  expect(await stub.job(ids[2])).toBeNull();
  expect(await stub.job(ids[1])).not.toBeNull();
  // The dialog stays; what is left is what the next try deletes.
  await expect(page.getByTestId("delete-all-body")).toHaveText(
    "1 project in this browser and its videos will be deleted, here and on our servers. Projects in other browsers stay. This can't be undone.",
  );

  // Again, and the server answers: all gone.
  await page.unroute(`${API}/jobs/${ids[1]}`);
  await confirm.click();
  await expect(dialog).toHaveCount(0);
  await settled(page, "All projects deleted.");
  await expect(page.getByTestId("settings-delete-all-announce")).toHaveText("All projects deleted.");
  await expect(row).toBeDisabled();
  // The row can't take the focus now: the group's title has it.
  await expect(page.getByRole("heading", { level: 2, name: "Your data" })).toBeFocused();
  expect(await stub.job(ids[1])).toBeNull();
  expect(deletes.filter((p) => p === `/jobs/${ids[1]}`)).toHaveLength(2);
  expect(deletes).toHaveLength(4);
  // This browser forgot them; its settings stay.
  expect(await storedJobs(page)).toEqual([]);
  expect(await page.evaluate((k) => localStorage.getItem(k), LANG_KEY)).toBe("en");
  expect(await readStorage(page, TOUR_KEY)).not.toBeNull();
  await place(page, mobile, "/app").click();
  await expect(page.getByTestId("projects-empty")).toBeVisible();
});

test("Delete all, on a busy phone (the next frame is there before the dialog has gone): the focus still ends on the group's title; asked again, Cancel gives it back to the row", TAG, async ({ page, stub }) => {
  const [one, two] = [await stub.seed("done", { filename: "Eins.mp4" }), await stub.seed("done", { filename: "Zwei.mp4" })];
  const list = (s: { id: string; filename: string }) => [job(s.id, s.filename, 60_000)];
  await openWithStorage(page, "/app/settings", { [JOBS]: list(one), [LANG_KEY]: "en", ...TOUR_DONE });
  const row = page.getByTestId("settings-delete-all");
  const dialog = page.getByTestId("dialog-delete-all");
  await expect(row).toBeEnabled();
  await row.click();
  await expect(dialog).toBeVisible();
  // A frame asked for from now on comes at once (one asked for within it as usual).
  await page.evaluate(() => {
    const next = window.requestAnimationFrame.bind(window);
    let within = false;
    window.requestAnimationFrame = (callback) => {
      if (within) return next(callback);
      within = true;
      callback(performance.now());
      within = false;
      return 0;
    };
  });
  await page.getByTestId("delete-all-confirm").click();
  await expect(dialog).toHaveCount(0);
  await settled(page, "All projects deleted.");
  await expect(page.getByRole("heading", { level: 2, name: "Your data" })).toBeFocused();

  // Another tab makes a project: the row is back, and its question too.
  const tab = await page.context().newPage();
  await tab.goto("/robots.txt");
  await tab.evaluate(([k, v]) => localStorage.setItem(k, v), [JOBS, JSON.stringify(list(two))]);
  await expect(row).toBeEnabled();
  await row.click();
  await dialog.getByRole("button", { name: "Cancel" }).click();
  await expect(dialog).toHaveCount(0);
  await expect(row).toBeFocused();
  expect(await stub.job(two.id)).not.toBeNull();
});

test("Delete all my projects: a video waiting for “Let's go” is cancelled, an interrupted upload is given up, the language stays", TAG, async ({ page, stub }, info) => {
  const mobile = Boolean(info.project.use.isMobile);
  // The stub has no R2: the upload stays at its first request, so the
  // video waits for "Los geht’s" with its upload still going.
  let release!: () => void;
  const held = new Promise<void>((r) => (release = r));
  await page.route("**/uploads/**", async (r) => {
    if (r.request().url().endsWith("/uploads/multipart/abort")) return r.fallback();
    await held;
    await r.abort().catch(() => {});
  });
  await openWithStorage(page, "/app/new", { [LANG_KEY]: "de" });
  await seedResume(page, "Interview_Folge_12_final.MOV");
  await page.reload();
  await expect(page.getByTestId("start-resume")).toContainText("Interview_Folge_12_final.MOV");
  await chooseFile(page, { name: "Wartet.mp4", mimeType: "video/mp4", buffer: await stub.media("grid.mp4") });
  await expect(page.getByTestId("start-screen")).toHaveAttribute("data-screen", "style");

  await place(page, mobile, "/app/settings").click();
  const row = page.getByTestId("settings-delete-all");
  await expect(row).toBeEnabled();
  await row.click();
  await expect(page.getByTestId("delete-all-body")).toHaveText(
    "1 Projekt in diesem Browser und seine Videos werden gelöscht, hier und auf unseren Servern. Projekte in anderen Browsern bleiben. Das lässt sich nicht rückgängig machen.",
  );
  await page.getByTestId("delete-all-confirm").click();
  await expect(page.getByTestId("dialog-delete-all")).toHaveCount(0);
  await settled(page, "Alle Projekte gelöscht.");
  expect(await storedJobs(page)).toEqual([]);
  expect(await resumeRecords(page)).toBe(0);

  // New video: nothing waiting, nothing to continue; after a reload too.
  await place(page, mobile, "/app/new").click();
  await expect(page.getByTestId("start-screen")).toHaveAttribute("data-screen", "pick");
  await expect(page.getByTestId("start-resume")).toHaveCount(0);
  await page.reload();
  await expect(page.getByTestId("start-screen")).toHaveAttribute("data-screen", "pick");
  await expect(page.getByTestId("start-resume")).toHaveCount(0);
  await expect(page.locator("html")).toHaveAttribute("lang", "de");
  release();
});

test("the legal footer: under every app screen but Settings, whose Legal group has the same links", TAG, async ({ page }, info) => {
  const mobile = Boolean(info.project.use.isMobile);
  await openWithStorage(page, "/app/new");
  const footer = page.locator("[data-site-footer]");
  const screens = [
    ["/app/new", "start-screen"],
    ["/app", "projects-empty"],
    ["/app/preview", "preview-empty"],
    ["/app/settings", "settings"],
    ["/app/new", "start-screen"],
  ] as const;
  for (const [href, ready] of screens) {
    if (page.url() !== `${WEB}${href}`) await place(page, mobile, href).click();
    await expect(page.getByTestId(ready), href).toBeVisible();
    const links = href === "/app/settings" ? page.getByTestId("settings-legal") : footer;
    if (href === "/app/settings") await expect(footer, href).toBeHidden();
    else await expect(footer, href).toBeVisible();
    for (const name of ["Imprint", "Privacy", "Terms"]) await expect(links.getByRole("link", { name }), `${href} ${name}`).toBeVisible();
  }
});

test("App on your phone: not on a computer, not in the installed app", TAG, async ({ page }, info) => {
  if (info.project.use.isMobile) {
    // Opened from the home screen: the display mode is standalone.
    await page.addInitScript(() => {
      const real = window.matchMedia.bind(window);
      window.matchMedia = (query: string) => {
        const list = real(query);
        if (query !== "(display-mode: standalone)") return list;
        return new Proxy(list, {
          get: (target, key) => {
            if (key === "matches") return true;
            const value = Reflect.get(target, key, target);
            return typeof value === "function" ? value.bind(target) : value;
          },
        });
      };
    });
  }
  await openWithStorage(page, "/app/settings");
  await settled(page);
  await expect(page.getByTestId("settings-install")).toHaveCount(0);
});

test("App on your phone, Android: the browser's prompt, kept by the /app layout before Einstellungen ever loaded, as a button; the browser menu's way; installed", TAG, async ({ page }, info) => {
  test.skip(!info.project.use.isMobile, "phones");
  // Only this test's prompts reach the page (the browser's own would come
  // whenever it decides).
  await page.addInitScript(() => {
    window.addEventListener(
      "beforeinstallprompt",
      (e) => {
        if (!(e as Event & { e2e?: boolean }).e2e) e.stopImmediatePropagation();
      },
      true,
    );
  });
  /** Chromium hands its install prompt over: prompt() counted, the user's answer `outcome`. */
  const handOver = (outcome: "accepted" | "dismissed") =>
    page.evaluate((outcome) => {
      const w = window as unknown as { prompted?: number };
      w.prompted ??= 0;
      const e = Object.assign(new Event("beforeinstallprompt"), {
        e2e: true,
        prompt: async () => {
          w.prompted! += 1;
        },
        userChoice: Promise.resolve({ outcome, platform: "web" }),
      });
      window.dispatchEvent(e);
    }, outcome);
  const prompted = () => page.evaluate(() => (window as unknown as { prompted?: number }).prompted ?? 0);

  // A fresh page of the app that isn't Einstellungen: the prompt comes
  // before Einstellungen' code was ever loaded — only the /app layout's
  // listener can keep it (review SR-5).
  await openWithStorage(page, "/app/new");
  await expect(page.getByTestId("start-screen")).toBeVisible();
  await handOver("dismissed");
  await place(page, true, "/app/settings").click();
  const group = page.getByTestId("settings-install");
  await expect(group.getByRole("heading", { level: 2 })).toHaveText("App on your phone");
  await expect(group).toContainText("Put CleoCuts on your phone as an app.");
  const button = page.getByTestId("settings-install-button");
  const menu = page.getByTestId("settings-install-menu");
  await expect(button).toHaveText("Install app");
  await expect(menu).toHaveCount(0);
  // A prompt is used once: turned down, the menu's way; the button gone,
  // the focus on the group's title (not lost to the page).
  await button.click();
  await expect(menu).toBeVisible();
  await expect(button).toHaveCount(0);
  await expect(group.getByRole("heading", { level: 2 })).toBeFocused();
  expect(await prompted()).toBe(1);
  // Again, accepted: installed, nothing more to offer.
  await handOver("accepted");
  await button.click();
  await expect(page.getByTestId("settings-install-done")).toHaveText("Installed: CleoCuts is on your home screen now.");
  await expect(button).toHaveCount(0);
  expect(await prompted()).toBe(2);

  // No prompt from the browser: the way through its menu (⋮ drawn in), in
  // Chrome's words of today and of before (support.google.com/chrome
  // answer 9658361; review C1).
  await page.reload();
  await expect(menu).toHaveText("Open the browser menu and tap “Install and create shortcut” (older versions: “Add to Home screen”), then “Install”.");
  await expect(menu.locator("svg")).toHaveCount(1);
  await page.getByTestId("language-switcher").selectOption("de");
  await expect(menu).toHaveText(
    "Öffne das Browser-Menü und tippe auf „Installieren und Verknüpfung erstellen“ (ältere Versionen: „Zum Startbildschirm hinzufügen“), dann auf „Installieren“.",
  );
  // Installed from the browser's own menu: the same as accepted.
  await page.evaluate(() => window.dispatchEvent(new Event("appinstalled")));
  await expect(page.getByTestId("settings-install-done")).toBeVisible();
  await expect(menu).toHaveCount(0);
});

test("App on your phone, in an app's own browser (Instagram, an Android WebView): open the page in Safari or Chrome first, no steps that can't work there", TAG, async ({ browser }) => {
  const cases = [
    {
      ua: "Mozilla/5.0 (iPhone; CPU iPhone OS 18_5 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Mobile/15E148 Instagram 356.0.0.24.89 (iPhone15,4; iOS 18_5; de_DE; de; scale=3.00; 1179x2556)",
      text: "Open this page in Safari first: the browser inside this app can't do this.",
    },
    {
      ua: "Mozilla/5.0 (Linux; Android 14; Pixel 7 Build/AP2A; wv) AppleWebKit/537.36 (KHTML, like Gecko) Version/4.0 Chrome/131.0.0.0 Mobile Safari/537.36",
      text: "Open this page in Chrome first: the browser inside this app can't do this.",
    },
  ];
  for (const { ua, text } of cases) {
    const ctx = await browser.newContext({ baseURL: WEB, userAgent: ua, viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true });
    const page = await ctx.newPage();
    await openWithStorage(page, "/app/settings");
    await settled(page);
    await expect(page.getByTestId("settings-install-inapp")).toHaveText(text);
    await expect(page.getByTestId("settings-install-ios")).toHaveCount(0);
    await expect(page.getByTestId("settings-install-menu")).toHaveCount(0);
    await ctx.close();
  }
});

test("App on your phone, iPad: Share, then More (Apple's iPad guide), then the same steps", TAG, async ({ browser }) => {
  const ctx = await browser.newContext({
    baseURL: WEB,
    userAgent: "Mozilla/5.0 (iPad; CPU OS 18_5 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.5 Mobile/15E148 Safari/604.1",
    viewport: { width: 820, height: 1180 },
    isMobile: true,
    hasTouch: true,
  });
  const page = await ctx.newPage();
  await openWithStorage(page, "/app/settings", { [LANG_KEY]: "de" });
  const steps = page.getByTestId("settings-install-ios");
  await expect(steps).toHaveAttribute("data-device", "ipad");
  await expect(steps.getByRole("listitem").nth(0)).toHaveText("1Tippe auf „Teilen“ und dann auf „Mehr“.");
  await expect(steps.getByRole("listitem").nth(1)).toContainText("„Zu Home-Bildschirm hinzufügen“");
  await expect(steps.getByRole("listitem")).toHaveCount(3);
  await ctx.close();
});

test("Your data: with this browser's projects, Delete all is ready at once, before their first status check answers", TAG, async ({ page, stub }) => {
  const seeded = [await stub.seed("done", { filename: "Eins.mp4" }), await stub.seed("done", { filename: "Zwei.mp4" })];
  // The projects' first status check doesn't answer (a slow connection):
  // the row said "No projects to delete." meanwhile (review SR-1).
  await page.route("**/jobs/status**", () => {});
  await openWithStorage(page, "/app/settings", { [JOBS]: seeded.map((s, i) => job(s.id, s.filename, (i + 1) * 60_000)), [LANG_KEY]: "en" });
  const row = page.getByTestId("settings-delete-all");
  await expect(row).toBeEnabled();
  await expect(page.getByTestId("settings-delete-all-note")).toHaveCount(0);
  await expect(page.getByText("No projects to delete.")).toHaveCount(0);
  await row.click();
  await expect(page.getByTestId("delete-all-body")).toHaveText(
    "2 projects in this browser and their videos will be deleted, here and on our servers. Projects in other browsers stay. This can't be undone.",
  );
});

test("Delete all, by keyboard: the dialog's buttons wear the app's focus ring and answer the mouse; the title that takes the focus afterwards keeps its ring to its words", TAG, async ({ page, stub }, info) => {
  test.skip(Boolean(info.project.use.isMobile), "keyboard and mouse");
  const seeded = await stub.seed("done", { filename: "Eins.mp4" });
  await openWithStorage(page, "/app/settings", { [JOBS]: [job(seeded.id, seeded.filename)], [LANG_KEY]: "de" });
  const row = page.getByTestId("settings-delete-all");
  await expect(row).toBeEnabled();
  await row.focus();
  await page.keyboard.press("Enter");
  const dialog = page.getByTestId("dialog-delete-all");
  const cancel = dialog.getByRole("button", { name: "Abbrechen" });
  const confirm = page.getByTestId("delete-all-confirm");
  await expect(cancel).toBeFocused();
  const ring = (el: typeof cancel) =>
    el.evaluate((b) => {
      const cs = getComputedStyle(b);
      return `${cs.outlineStyle} ${cs.outlineWidth} ${cs.outlineColor} ${cs.outlineOffset}`;
    });
  const brandHover = await colourOf(page, "var(--brand-hover)");
  // The app's ring (2px brand-hover at 3px), not the browser's: the dialog
  // is outside the shell that draws it (review UI-5).
  expect(await ring(cancel)).toBe(`solid 2px ${brandHover} 3px`);
  await page.keyboard.press("Tab");
  await expect(confirm).toBeFocused();
  expect(await ring(confirm)).toBe(`solid 2px ${brandHover} 3px`);
  // Under the mouse, both answer (the red one stays red: --danger).
  const bg = (el: typeof cancel) => el.evaluate((b) => getComputedStyle(b).backgroundColor);
  const danger = await colourOf(page, "var(--danger)");
  expect(await bg(confirm)).toBe(danger);
  const restCancel = await bg(cancel);
  await cancel.hover();
  await expect.poll(() => bg(cancel)).not.toBe(restCancel);
  await confirm.hover();
  await expect.poll(() => bg(confirm)).not.toBe(danger);
  // Deleted: the row is gone from the tab order, the title has the focus;
  // its ring hugs its words, not the page's width (review UI-2).
  await page.keyboard.press("Enter");
  await expect(dialog).toHaveCount(0);
  const title = page.getByRole("heading", { level: 2, name: "Deine Daten" });
  await expect(title).toBeFocused();
  const box = (await title.boundingBox())!;
  const card = (await page.getByTestId("settings-data-where").boundingBox())!;
  expect(box.width).toBeLessThan(card.width / 3);
});

test("Korean keeps its words whole and Japanese breaks at a phrase, on the page and in the delete dialog", TAG, async ({ page, stub }) => {
  const seeded = await stub.seed("done", { filename: "Eins.mp4" });
  await openWithStorage(page, "/app/settings", { [JOBS]: [job(seeded.id, seeded.filename)], [LANG_KEY]: "ko" });
  const sub = page.getByTestId("settings-data-where").locator("[class*=sub]");
  const wb = (el: typeof sub) => el.evaluate((e) => getComputedStyle(e).wordBreak);
  await expect.poll(() => wb(sub)).toBe("keep-all");
  await page.getByTestId("settings-delete-all").click();
  const body = page.getByTestId("delete-all-body");
  expect(await wb(body)).toBe("keep-all");
  await page.keyboard.press("Escape");
  await page.getByTestId("language-switcher").selectOption("ja");
  await expect(page.locator("html")).toHaveAttribute("lang", "ja");
  await expect.poll(() => wb(sub)).toBe("auto-phrase");
  await page.getByTestId("settings-delete-all").click();
  expect(await wb(body)).toBe("auto-phrase");
});

// Safari's steps need an iPhone: the phone projects as an iPhone 15
// (pixel7: in Chromium; CI's safari-iphone entry: in WebKit, the owner's
// browser). Its device but not the browser it names: a describe can't
// pick the browser.
const { userAgent, viewport, deviceScaleFactor, isMobile, hasTouch } = devices["iPhone 15"];

test.describe("on an iPhone", () => {
  test.use({ userAgent, viewport, deviceScaleFactor, isMobile, hasTouch });

  test("App on your phone, iPhone: Safari's steps in German and English; the page's end above the tab bar; nothing sideways in any language; not in the app on the Home Screen", { tag: ["@editor-v2", "@safari"] }, async ({ page }, info) => {
    test.skip(info.project.name === "desktop", "the phone projects");
    await openWithStorage(page, "/app/settings", { [LANG_KEY]: "de" });
    const group = page.getByTestId("settings-install");
    await expect(group.getByRole("heading", { level: 2 })).toHaveText("App aufs Handy");
    const steps = page.getByTestId("settings-install-ios").getByRole("listitem");
    await expect(steps).toHaveCount(3);
    await expect(steps.nth(0)).toContainText("Tippe auf „Teilen“");
    await expect(steps.nth(0)).toContainText("tippe zuerst auf die drei Punkte");
    await expect(steps.nth(1)).toContainText("Scrolle nach unten und tippe auf „Zu Home-Bildschirm hinzufügen“");
    await expect(steps.nth(1)).toContainText("Nicht dabei? Tippe ganz unten auf „Aktionen bearbeiten“ und füge es hinzu.");
    // Apple's order: the switch first, it is gone once "Hinzufügen" is tapped.
    await expect(steps.nth(2)).toHaveText("3Siehst du „Als Web-App öffnen“, lass es eingeschaltet. Dann tippe auf „Hinzufügen“.");
    await expect(page.getByTestId("settings-install-ios")).toHaveAttribute("role", "list");
    // Safari's symbols where its words name them: Share and the three dots, Add.
    await expect(steps.nth(0).locator("svg")).toHaveCount(2);
    await expect(steps.nth(1).locator("svg")).toHaveCount(1);
    await expect(group).toContainText("Die App auf dem Home-Bildschirm hat ihre eigene Projektliste");
    // Safari has no install prompt: no button, no browser menu.
    await expect(page.getByTestId("settings-install-button")).toHaveCount(0);
    await expect(page.getByTestId("settings-install-menu")).toHaveCount(0);
    await page.getByTestId("language-switcher").selectOption("en");
    await expect(steps.nth(0)).toContainText("Tap “Share”");
    await expect(steps.nth(1)).toContainText("Scroll down and tap “Add to Home Screen”");
    await expect(steps.nth(2)).toHaveText("3If you see “Open as Web App”, leave it on. Then tap “Add”.");

    // Safari's symbols stay on the line of their word, at every phone width
    // and in every script: never alone with a full stop, never at a line's
    // start away from the word (review UI-1).
    const iconsOffTheirLine = () =>
      page.evaluate(() => {
        const bad: string[] = [];
        for (const svg of document.querySelectorAll<SVGElement>("[data-testid=settings-install-ios] svg")) {
          const run = svg.closest<HTMLElement>("[class*=iconRun]");
          if (!run) {
            bad.push("no run");
            continue;
          }
          if (run.getClientRects().length !== 1) bad.push(`split: ${run.textContent}`);
          if (svg.getBoundingClientRect().left <= run.getBoundingClientRect().left + 1) bad.push(`alone: ${run.textContent}`);
        }
        return bad;
      });
    for (const lang of ["de", "en", "fr", "ja", "ko", "tr", "hi", "pl"]) {
      await page.getByTestId("language-switcher").selectOption(lang);
      await expect(page.locator("html")).toHaveAttribute("lang", lang);
      for (const width of [320, 360, 375, 390, 414, 430]) {
        await page.setViewportSize({ width, height: 800 });
        expect(await iconsOffTheirLine(), `${lang} ${width}`).toEqual([]);
      }
    }
    await page.getByTestId("language-switcher").selectOption("en");
    await page.setViewportSize(viewport);

    // The legal group instead of the footer; the page's end above the tab bar.
    await expect(page.locator("[data-site-footer]")).toBeHidden();
    await page.evaluate(() => window.scrollTo(0, document.documentElement.scrollHeight));
    const note = page.getByText("You're using the CleoCuts beta.");
    await expect(note).toBeInViewport();
    const bar = (await page.getByTestId("tabbar").boundingBox())!;
    const end = (await note.boundingBox())!;
    expect(end.y + end.height, "the beta note ends above the tab bar").toBeLessThanOrEqual(bar.y);

    // 320 px: nothing sideways in any language.
    await page.setViewportSize({ width: 320, height: 640 });
    for (const lang of LANGS) {
      await page.getByTestId("language-switcher").selectOption(lang);
      await expect(page.locator("html")).toHaveAttribute("lang", lang);
      if (lang !== "en") await expect(page.locator(`html[data-i18n~="${lang}"]`)).toHaveCount(1);
      await expect.poll(() => horizontalOverflow(page), { message: lang }).toBeLessThanOrEqual(1);
    }

    // Opened from the Home Screen (navigator.standalone): nothing to offer.
    await page.addInitScript(() => Object.defineProperty(navigator, "standalone", { configurable: true, get: () => true }));
    await page.getByTestId("language-switcher").selectOption("en");
    await page.reload();
    await settled(page);
    await expect(page.getByTestId("settings-install")).toHaveCount(0);
  });
});
