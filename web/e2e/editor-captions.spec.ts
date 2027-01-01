/**
 * Live captions in the v2 editor (UT5): the Style tab switches the
 * preview's captions (the export's engine) and saves the doc's style; a
 * caption is moved and resized right in the preview, "Nur hier | Überall"
 * and "Zurücksetzen" write the per-caption or the style's position / size,
 * the Text tab marks the row; and the preview shows the first frame of the
 * cut before playback (poster, or a seek without one), and keeps the frame
 * on screen while a cut's rebuilt preview loads (never black).
 * Desktop and pixel7; runs against a v2 build (NEXT_PUBLIC_EDITOR_V2 unset or 1)
 * (E2E_EDITOR_V2=1). The browser opts in to the v2 captions (?captions=v2;
 * the stub runs CLEO_CAPTION_ENGINE=optin, stub_server.py).
 */
import { createCanvas, loadImage } from "@napi-rs/canvas";
import type { Page } from "@playwright/test";
import { expect, test, type Stub } from "./support/fixtures";
import { LANG_KEY, LANGS, openWithStorage } from "./support/app";
import { API } from "./support/env";
import { cutWords } from "./support/vorschau";

const TAG = { tag: "@editor-v2" };
/** English tile names (editor.style.preset.<id>) of the styles the wave-2 and wave-3a tests read. */
const NAMES: Record<string, string> = {
  power: "Power", mega: "Mega", clipper: "Clipper", punch: "One Word", edge: "Color Edge", headline: "Headline",
  extrude: "3D", sticker: "Sticker", banner: "Banner", comic: "Comic", subtitle: "Subtitle Bar", minimal: "Minimal",
  card: "Follow Along", chat: "Chat", news: "News Bar", cinema: "Cinema",
  karaoke: "Karaoke", reveal: "Word by Word", boxed: "Highlight Box", pills: "Word Pills", marker: "Marker",
  underline: "Underline", scribble: "Scribble", lightbold: "Light & Bold", elegant: "Elegant", serifmix: "Serif Mix",
  magazine: "Magazine", script: "Script", notes: "Notes", retro: "Retro", typewriter: "Typewriter",
  neon: "Neon", gradient: "Sunset", metal: "Metal", glitch: "Glitch", pixel: "8-Bit", terminal: "Terminal",
};
const STORAGE = { "cleocuts.editor.tourDone.v1": "1", "cleocuts.captions.engine.v1": "v2" };

type Hook = {
  ready: boolean;
  preset: string | null;
  t: number | null;
  page: string | null;
  pageId: string | null;
  adjust: { y: number; sizeScale: number; own: boolean } | null;
  selected: string | null;
  anim: { pageIn: string; wordIn: string } | null;
};
const hook = (page: Page) => page.evaluate(() => (window as unknown as { __captionLayer?: Hook }).__captionLayer ?? null);
const isPhone = (page: Page) => page.getByTestId("editor-v2").evaluate((el) => el.getAttribute("data-layout") !== "desktop");

type Overrides = {
  y?: number;
  sizeScale?: number;
  wordsPerPage?: number | string;
  textColor?: string;
  highlightColor?: string;
  animation?: string;
  captions?: Record<string, { y?: number; sizeScale?: number }>;
};
const savedStyle = async (stub: Stub, id: string) =>
  (await stub.doc(id)).doc.style as unknown as { presetId: string; overrides: Overrides };

async function openLive(page: Page, jobId: string) {
  await openWithStorage(page, `/app/edit/${jobId}?captions=v2`, STORAGE);
  await expect(page.getByTestId("editor-v2")).toBeVisible({ timeout: 45_000 });
  await expect(page.getByTestId("caption-layer")).toBeVisible({ timeout: 30_000 });
  await expect.poll(async () => (await hook(page))?.ready, { timeout: 30_000 }).toBe(true);
}

/** Pause on a moment with a caption (the second sentence). */
async function showCaption(page: Page, t = 4.6) {
  await page.getByTestId("editor-video").evaluate((v, at) => {
    const el = v as HTMLVideoElement;
    el.pause();
    el.currentTime = at;
  }, t);
  await expect.poll(async () => (await hook(page))?.page ?? null, { timeout: 15_000 }).not.toBeNull();
}

/**
 * Text widths are only right in the editor's UI font. Geist comes with
 * display: swap, so until it has arrived the labels are drawn in "Geist
 * Fallback" (Arial sized to Geist), a few pixels wider or narrower per
 * name: measured that early, names that fit came out cut (CI, Dec 2026:
 * es Subtitle Bar, pt Word by Word, ru News Bar). Load the faces the
 * labels need (their scripts, plain and picked weight) before measuring,
 * and fail if they don't come.
 */
async function uiFontFor(page: Page, selector: string) {
  const ready = await page.evaluate(async (sel) => {
    const text = [...document.querySelectorAll(sel)].map((e) => e.textContent ?? "").join(" ");
    const fonts = ["400 12px Geist", "500 12px Geist"];
    await Promise.all(fonts.map((f) => document.fonts.load(f, text)));
    return fonts.every((f) => document.fonts.check(f, text));
  }, selector);
  expect(ready, "Geist is loaded for the measured labels").toBe(true);
}

async function openStyle(page: Page) {
  await page.getByTestId("ed-tab-style").click();
  await expect(page.getByTestId("ed-style")).toHaveAttribute("data-live", "1");
}

async function closeSheet(page: Page) {
  if (await isPhone(page)) await page.getByRole("button", { name: "Close" }).first().click();
}

/** Drag with the mouse (pointer events) from the centre of `testId` by dx, dy. */
async function drag(page: Page, testId: string, dx: number, dy: number) {
  const box = (await page.getByTestId(testId).boundingBox())!;
  const x = box.x + box.width / 2;
  const y = box.y + box.height / 2;
  await page.mouse.move(x, y);
  await page.mouse.down();
  await page.mouse.move(x + dx / 2, y + dy / 2, { steps: 4 });
  await page.mouse.move(x + dx, y + dy, { steps: 4 });
  await page.mouse.up();
}

test.describe("editor v2: live captions and the Style tab", TAG, () => {
  test("a style that was just picked speaks its words on its tile and ends as it stood there, still under reduced motion", async ({ page, stub }) => {
    const job = await stub.seed("review_speech");
    await openLive(page, job.id);
    await openStyle(page);
    const canvas = (id: string) => page.getByTestId(`ed-tile-${id}`).locator("canvas");
    const picture = (id: string) => canvas(id).evaluate((c) => (c as HTMLCanvasElement).toDataURL());
    const speaking = page.locator("[data-testid^=ed-tile-] canvas[data-playing]");
    for (const id of ["karaoke", "reveal"]) {
      await page.getByTestId(`ed-tile-${id}`).scrollIntoViewIfNeeded();
      await expect(page.getByTestId(`ed-tile-${id}`)).toHaveAttribute("data-state", "done", { timeout: 15_000 });
    }
    // nothing moves by itself
    await expect(speaking).toHaveCount(0);
    const still = await picture("reveal");
    await page.getByTestId("ed-tile-reveal").click();
    await expect(canvas("reveal")).toHaveAttribute("data-playing", "");
    await expect.poll(() => picture("reveal")).not.toBe(still);
    await expect(canvas("reveal")).not.toHaveAttribute("data-playing", "", { timeout: 6_000 });
    expect(await picture("reveal")).toBe(still);
    // one at a time: the next pick ends it, and its tile is its still again
    await page.getByTestId("ed-tile-karaoke").click();
    await expect(canvas("karaoke")).toHaveAttribute("data-playing", "");
    await page.getByTestId("ed-tile-reveal").click();
    await expect(canvas("reveal")).toHaveAttribute("data-playing", "");
    await expect(speaking).toHaveCount(1);
    await expect(speaking).toHaveCount(0, { timeout: 6_000 });
    // reduced motion: picked, and still
    await page.emulateMedia({ reducedMotion: "reduce" });
    await page.getByTestId("ed-tile-karaoke").click();
    await expect(page.getByTestId("ed-tile-karaoke")).toHaveAttribute("aria-pressed", "true");
    await page.waitForTimeout(400);
    await expect(speaking).toHaveCount(0);
    // a tile that gets wider (a turned phone) shows its letters in their own shape
    await expect(canvas("reveal")).toHaveCSS("object-fit", "contain");
  });

  test("choose a style: the preview switches at once, the doc saves it, undo brings the old one back", async ({ page, stub }) => {
    const job = await stub.seed("review_speech");
    await openLive(page, job.id);
    await showCaption(page);
    const before = (await hook(page))!.preset;
    await openStyle(page);
    // all 37 live (12 shipped + the catalogue v2's waves 1, 2 and 3a), three recommended on top, nothing greyed for English
    await expect(page.getByTestId("ed-style-recommended").getByRole("button")).toHaveCount(3);
    await expect(page.locator("[data-testid^=ed-tile-]:not([data-testid=ed-tile-none])")).toHaveCount(37);
    await expect(page.locator("[data-testid^=ed-tile-]:disabled")).toHaveCount(0);
    // tiles are drawn by the engine (no PNG previews)
    await expect(page.getByTestId("ed-tile-power")).toHaveAttribute("data-state", "done", { timeout: 15_000 });
    await page.getByTestId("ed-tile-karaoke").click();
    await expect(page.getByTestId("ed-tile-karaoke")).toHaveAttribute("aria-pressed", "true");
    await expect.poll(async () => (await hook(page))?.preset, { timeout: 5_000 }).toBe("karaoke");
    await expect.poll(async () => (await savedStyle(stub, job.id)).presetId, { timeout: 10_000 }).toBe("karaoke");
    // Off: no caption drawn
    await page.getByTestId("ed-tile-none").click();
    await expect.poll(async () => (await hook(page))?.preset).toBe("none");
    await expect.poll(async () => (await savedStyle(stub, job.id)).presetId, { timeout: 10_000 }).toBe("none");
    // undo twice (the editor's one history): karaoke, then the style it opened with
    await closeSheet(page);
    await page.getByTestId("ed-undo").click();
    await expect.poll(async () => (await hook(page))?.preset).toBe("karaoke");
    await page.getByTestId("ed-undo").click();
    await expect.poll(async () => (await hook(page))?.preset).toBe(before);
    await expect.poll(async () => (await savedStyle(stub, job.id)).presetId, { timeout: 10_000 }).toBe(before);
  });

  test("the styles come in five sections by purpose; a new style draws, saves and offers its own colours", async ({ page, stub }) => {
    const job = await stub.seed("review_speech");
    await openLive(page, job.id);
    await showCaption(page);
    await openStyle(page);
    const sections = page.getByTestId("ed-style-all").locator("section");
    await expect(sections.getByRole("heading")).toHaveText(["Scroll stoppers", "In sync", "Easy to read", "Aesthetic", "Effects"]);
    // the new looks sit in their sections, in picker order (recommended ones are on top instead)
    const fx = page.getByTestId("ed-style-group-fx").locator("[data-testid^=ed-tile-]");
    await expect(fx).toHaveText(["Neon", "Sunset", "Metal", "Glitch", "8-Bit", "Terminal"]);
    await expect(page.getByTestId("ed-style-group-sync").getByTestId("ed-tile-marker")).toBeVisible();
    // Marker: the tile is drawn by the engine; the pick reaches the preview and the doc
    const marker = page.getByTestId("ed-tile-marker");
    await marker.scrollIntoViewIfNeeded();
    await expect(marker).toHaveAttribute("data-state", "done", { timeout: 15_000 });
    await marker.click();
    await expect(marker).toHaveAttribute("aria-pressed", "true");
    await expect.poll(async () => (await hook(page))?.preset, { timeout: 5_000 }).toBe("marker");
    await expect.poll(async () => (await savedStyle(stub, job.id)).presetId, { timeout: 10_000 }).toBe("marker");
    // Metal: its own swatch is the gradient, and a colour says it replaces it
    await page.getByTestId("ed-tile-metal").click();
    await expect.poll(async () => (await hook(page))?.preset, { timeout: 5_000 }).toBe("metal");
    await page.getByTestId("ed-style-customize").click();
    const text = page.getByTestId("ed-style-text-color");
    await expect(text.locator("[data-gradient]")).toHaveAttribute("aria-pressed", "true");
    await expect(page.getByTestId("ed-style-text-color-note")).toHaveText("A color replaces the gradient.");
    await expect(page.getByTestId("ed-style-highlight-color-note")).toBeVisible();
    await text.getByRole("button", { name: "#FFE600" }).click();
    await expect.poll(async () => (await savedStyle(stub, job.id)).overrides, { timeout: 10_000 }).toMatchObject({ textColor: "#FFE600" });
    await expect(text.locator("[data-gradient]")).toHaveAttribute("aria-pressed", "false");
    // Color Edge: dark letters in a bright edge, and the spoken word the other way round: dark colours for the one, bright ones for the other
    await page.getByTestId("ed-tile-edge").click();
    await expect.poll(async () => (await hook(page))?.preset, { timeout: 5_000 }).toBe("edge");
    const highlight = page.getByTestId("ed-style-highlight-color");
    for (const [row, offered, left] of [
      [text, ["#1D4ED8", "#B91C1C", "#047857"], ["#FFE600", "#FFFFFF", "#FF8A00"]],
      [highlight, ["#FFE600", "#FFFFFF", "#FF8A00"], ["#1D4ED8", "#B91C1C", "#047857"]],
    ] as const) {
      for (const name of offered) await expect(row.getByRole("button", { name })).toBeVisible();
      for (const name of left) await expect(row.getByRole("button", { name })).toHaveCount(0);
    }
  });

  test("wave 2: a box look draws, saves and offers the colours that read on its surface", async ({ page, stub }) => {
    const job = await stub.seed("review_speech");
    await openLive(page, job.id);
    await showCaption(page);
    await openStyle(page);
    const recommended = await page.getByTestId("ed-style-recommended").locator("[data-testid^=ed-tile-]").evaluateAll((els) =>
      els.map((e) => e.getAttribute("data-testid")!.slice("ed-tile-".length)),
    );
    // the new looks sit in their sections in picker order (a recommended one is on top instead)
    const inGroup = (group: string, ids: string[]) =>
      expect(page.getByTestId(`ed-style-group-${group}`).locator("[data-testid^=ed-tile-]")).toHaveText(
        ids.filter((id) => !recommended.includes(id)).map((id) => NAMES[id]),
      );
    await inGroup("hook", ["power", "mega", "clipper", "edge", "headline", "extrude", "sticker", "banner", "comic"]);
    await inGroup("read", ["subtitle", "minimal", "card", "chat", "news", "cinema"]);
    // News Bar: drawn by the engine, the pick reaches the preview and the doc
    const news = page.getByTestId("ed-tile-news");
    await news.scrollIntoViewIfNeeded();
    await expect(news).toHaveAttribute("data-state", "done", { timeout: 15_000 });
    await news.click();
    await expect.poll(async () => (await hook(page))?.preset, { timeout: 5_000 }).toBe("news");
    await expect.poll(async () => (await savedStyle(stub, job.id)).presetId, { timeout: 10_000 }).toBe("news");
    // Word Pills: the spoken word's pill is never white or yellow (it would vanish on the white pills)
    await page.getByTestId("ed-tile-pills").click();
    await expect.poll(async () => (await hook(page))?.preset, { timeout: 5_000 }).toBe("pills");
    await page.getByTestId("ed-style-customize").click();
    const text = page.getByTestId("ed-style-text-color");
    const highlight = page.getByTestId("ed-style-highlight-color");
    await expect(highlight.getByRole("button", { name: "#FF8A00" })).toBeVisible();
    await expect(highlight.getByRole("button", { name: "#FFFFFF" })).toHaveCount(0);
    await expect(highlight.getByRole("button", { name: "#FFE600" })).toHaveCount(0);
    // Follow Along: dark text colours for its white card, no light ones
    await page.getByTestId("ed-tile-card").click();
    await expect.poll(async () => (await hook(page))?.preset, { timeout: 5_000 }).toBe("card");
    await expect(text.getByRole("button", { name: "#1D4ED8" })).toBeVisible();
    await expect(text.getByRole("button", { name: "#FFE600" })).toHaveCount(0);
    await text.getByRole("button", { name: "#1D4ED8" }).click();
    await expect.poll(async () => (await savedStyle(stub, job.id)).overrides, { timeout: 10_000 }).toMatchObject({ textColor: "#1D4ED8" });
    // Cinema marks no spoken word: no highlight row
    await page.getByTestId("ed-tile-cinema").click();
    await expect.poll(async () => (await hook(page))?.preset, { timeout: 5_000 }).toBe("cinema");
    await expect(text).toBeVisible();
    await expect(highlight).toHaveCount(0);
  });

  test("wave 3a: the light-to-bold and typing looks draw, save, offer their case and their colours", async ({ page, stub }) => {
    const job = await stub.seed("review_speech");
    await openLive(page, job.id);
    await showCaption(page);
    await openStyle(page);
    const recommended = await page.getByTestId("ed-style-recommended").locator("[data-testid^=ed-tile-]").evaluateAll((els) =>
      els.map((e) => e.getAttribute("data-testid")!.slice("ed-tile-".length)),
    );
    const inGroup = (group: string, ids: string[]) =>
      expect(page.getByTestId(`ed-style-group-${group}`).locator("[data-testid^=ed-tile-]")).toHaveText(
        ids.filter((id) => !recommended.includes(id)).map((id) => NAMES[id]),
      );
    await inGroup("sync", ["karaoke", "reveal", "punch", "boxed", "pills", "marker", "underline", "scribble", "lightbold"]);
    await inGroup("style", ["elegant", "serifmix", "magazine", "script", "notes", "retro", "typewriter"]);
    // Light & Bold: drawn by the engine (two faces), the pick reaches the preview and the doc
    const lb = page.getByTestId("ed-tile-lightbold");
    await lb.scrollIntoViewIfNeeded();
    await expect(lb).toHaveAttribute("data-state", "done", { timeout: 15_000 });
    await lb.click();
    await expect.poll(async () => (await hook(page))?.preset, { timeout: 5_000 }).toBe("lightbold");
    await expect.poll(async () => (await savedStyle(stub, job.id)).presetId, { timeout: 10_000 }).toBe("lightbold");
    // its own case is lower case: "aa" pressed; each case button names itself
    await page.getByTestId("ed-style-customize").click();
    const kase = page.getByTestId("ed-style-case");
    await expect(kase.getByRole("button")).toHaveCount(3);
    await expect(kase.getByRole("button", { name: "aa – lowercase" })).toHaveAttribute("aria-pressed", "true");
    await expect(kase.getByRole("button", { name: "Aa – as written" })).toHaveAttribute("aria-pressed", "false");
    await kase.getByRole("button", { name: "AA – uppercase" }).click();
    await expect.poll(async () => ((await savedStyle(stub, job.id)).overrides as { case?: string }).case, { timeout: 10_000 }).toBe("upper");
    await expect(kase.getByRole("button", { name: "AA – uppercase" })).toHaveAttribute("aria-pressed", "true");
    // a touch screen gets a 44 px target for each of the three, whose labels differ only in case
    if (await isPhone(page)) {
      for (const h of await kase.getByRole("button").evaluateAll((bs) => bs.map((b) => b.getBoundingClientRect().height))) {
        expect(h).toBeGreaterThanOrEqual(44);
      }
    }
    // picking its own case again clears the override
    await kase.getByRole("button", { name: "aa – lowercase" }).click();
    await expect
      .poll(async () => ((await savedStyle(stub, job.id)).overrides as { case?: string }).case ?? null, { timeout: 10_000 })
      .toBeNull();
    // Typewriter: no spoken-word marking (no highlight row); dark ink for its cream strips
    const text = page.getByTestId("ed-style-text-color");
    const highlight = page.getByTestId("ed-style-highlight-color");
    await page.getByTestId("ed-tile-typewriter").click();
    await expect.poll(async () => (await hook(page))?.preset, { timeout: 5_000 }).toBe("typewriter");
    await expect(highlight).toHaveCount(0);
    await expect(text.getByRole("button", { name: "#1D4ED8" })).toBeVisible();
    await expect(text.getByRole("button", { name: "#FFE600" })).toHaveCount(0);
    await expect(kase.getByRole("button", { name: "Aa – as written" })).toHaveAttribute("aria-pressed", "true");
    // Terminal: its own green chip, no second green next to it
    await page.getByTestId("ed-tile-terminal").click();
    await expect.poll(async () => (await hook(page))?.preset, { timeout: 5_000 }).toBe("terminal");
    await expect(highlight.getByRole("button", { name: "#FFE600" })).toBeVisible();
    await expect(highlight.getByRole("button", { name: "#22E55B" })).toHaveCount(0);
    await expect(text.getByRole("button", { name: "#22E55B" })).toHaveCount(0);
  });

  test("wave 3a: every style's name fits its tile in each of the 14 languages, also as the picked tile's name", async ({ page, stub }, info) => {
    test.setTimeout(420_000);
    // A phone's three columns are narrower than the desktop's at 360 px
    // and below: a long name takes two lines there (never more, never cut).
    const sizes = info.project.name !== "desktop" ? [page.viewportSize()!, { width: 360, height: 800 }, { width: 320, height: 800 }] : [page.viewportSize()!];
    const job = await stub.seed("review_speech");
    const cut: Record<string, string[]> = {};
    for (const lang of LANGS) {
      await openWithStorage(page, `/app/edit/${job.id}?captions=v2`, { ...STORAGE, [LANG_KEY]: lang });
      await expect(page.getByTestId("editor-v2")).toBeVisible({ timeout: 45_000 });
      await expect.poll(async () => (await hook(page))?.ready, { timeout: 30_000 }).toBe(true);
      await openStyle(page);
      const tiles = page.locator("[data-testid^=ed-tile-]:not([data-testid=ed-tile-none])");
      await expect(tiles).toHaveCount(37);
      await uiFontFor(page, "[data-testid^=ed-tile-]");
      // The picked tile's name is drawn heavier (aria-pressed="true" in
      // captions.module.css), so each name is measured as it is and as
      // the picked one: its text's width against the name's box, and
      // (a phone's name may take two lines) its height against its box.
      for (const size of sizes) {
        await page.setViewportSize(size);
        const over = await tiles.evaluateAll((els) => {
          const cut = (n: HTMLElement) => {
            const r = document.createRange();
            r.selectNodeContents(n);
            return (
              n.scrollWidth > n.clientWidth ||
              n.scrollHeight > n.clientHeight + 0.5 ||
              r.getBoundingClientRect().width > n.getBoundingClientRect().width + 0.01
            );
          };
          return els
            .map((t) => {
              const n = t.children[1] as HTMLElement;
              const was = t.getAttribute("aria-pressed");
              const plain = cut(n);
              t.setAttribute("aria-pressed", "true");
              const picked = cut(n);
              if (was === null) t.removeAttribute("aria-pressed");
              else t.setAttribute("aria-pressed", was);
              return { id: t.getAttribute("data-testid")!.slice("ed-tile-".length), over: plain || picked };
            })
            .filter(({ over }) => over)
            .map(({ id }) => id);
        });
        if (over.length) cut[`${lang} ${size.width}`] = over;
      }
      await page.setViewportSize(sizes[0]);
    }
    expect(cut).toEqual({});
  });

  test("wave 3a: a Japanese transcript's Typewriter and Terminal tiles are typed in, the paper only as far as the letters", async ({ page, stub }) => {
    const job = await stub.seed("review_speech");
    // the job's words in Japanese (no spaces: the engine cuts the second word into pieces spoken after it starts)
    await page.route(`**/jobs/${job.id}/doc`, async (route) => {
      if (route.request().method() !== "GET") return route.continue();
      const res = await route.fetch();
      const body = await res.json();
      body.doc.language = "ja";
      body.doc.words[0].text = "今日は";
      body.doc.words[1].text = "三つの";
      await route.fulfill({ response: res, json: body });
    });
    await openLive(page, job.id);
    await openStyle(page);
    for (const id of ["typewriter", "terminal"]) {
      const tile = page.getByTestId(`ed-tile-${id}`);
      await tile.scrollIntoViewIfNeeded();
      await expect(tile).toBeEnabled();
      await expect(tile).toHaveAttribute("data-state", "done", { timeout: 20_000 });
    }
    // Typewriter: on the strip's row, from the last dark letter to the cream paper's end is the padding,
    // not a blank piece of paper for letters still to come
    // (read from the tile's canvas, which is clear around the caption)
    const url = await page.getByTestId("ed-tile-typewriter").locator("canvas").evaluate((c) => (c as HTMLCanvasElement).toDataURL());
    const shot = await loadImage(Buffer.from(url.split(",")[1], "base64"));
    const c = createCanvas(shot.width, shot.height);
    const cx = c.getContext("2d");
    cx.drawImage(shot, 0, 0);
    const d = cx.getImageData(0, 0, c.width, c.height).data;
    expect(d[3], "clear in its corner").toBe(0);
    const at = (x: number, y: number) => [...d.slice((y * c.width + x) * 4, (y * c.width + x) * 4 + 4)];
    const cream = ([r, g, b, a]: number[]) => a > 250 && r > 225 && g > 220 && b > 200;
    const dark = ([r, g, b, a]: number[]) => a > 250 && r < 90 && g < 90 && b < 90;
    const rows: number[] = [];
    for (let y = 0; y < c.height; y++) {
      let n = 0;
      for (let x = 0; x < c.width; x++) n += cream(at(x, y)) ? 1 : 0;
      if (n > c.width * 0.05) rows.push(y);
    }
    expect(rows.length).toBeGreaterThan(0);
    // the lowest strip (the line being typed): its rows, and its middle one
    let top = rows[rows.length - 1];
    while (rows.includes(top - 1)) top--;
    const bottom = rows[rows.length - 1];
    const mid = Math.round((top + bottom) / 2);
    let paper = -1;
    for (let x = 0; x < c.width; x++) if (cream(at(x, mid))) paper = x;
    let ink = -1;
    for (let y = top; y <= bottom; y++) for (let x = 0; x < paper; x++) if (dark(at(x, y))) ink = Math.max(ink, x);
    const strip = { height: bottom - top + 1, gap: paper - ink };
    expect(strip.height).toBeGreaterThan(8);
    expect(strip.gap).toBeGreaterThan(0);
    expect(strip.gap).toBeLessThan(strip.height * 0.5);
  });

  test("wave 3b: Customize's animations: six entrances, a word-by-word style's typing, a style's own wipe kept", async ({ page, stub }) => {
    const job = await stub.seed("review_speech");
    await openLive(page, job.id);
    await showCaption(page);
    await openStyle(page);
    const pickStyle = async (id: string) => {
      await page.getByTestId(`ed-tile-${id}`).click();
      await expect.poll(async () => (await hook(page))?.preset, { timeout: 5_000 }).toBe(id);
    };
    const savedAnimation = async () => (await savedStyle(stub, job.id)).overrides.animation ?? null;
    const anim = page.getByTestId("ed-style-animation");
    const pressed = anim.locator("button[aria-pressed=true]");
    // Power: how the page comes in, six choices in two lines of three; its own (Pop) is pressed
    await pickStyle("power");
    await page.getByTestId("ed-style-customize").click();
    await expect(anim.getByRole("button")).toHaveText(["None", "Pop", "Fade", "Rise", "Bounce", "Stomp"]);
    await expect(pressed).toHaveText("Pop");
    const tops = await anim.getByRole("button").evaluateAll((bs) => bs.map((b) => Math.round(b.getBoundingClientRect().top)));
    expect(new Set(tops.slice(0, 3)).size, "first line").toBe(1);
    expect(new Set(tops.slice(3)).size, "second line").toBe(1);
    expect(tops[3]).toBeGreaterThan(tops[0]);
    if (await isPhone(page)) {
      for (const h of await anim.getByRole("button").evaluateAll((bs) => bs.map((b) => b.getBoundingClientRect().height))) {
        expect(h).toBeGreaterThanOrEqual(44);
      }
    }
    await anim.getByRole("button", { name: "Rise" }).click();
    await expect.poll(savedAnimation, { timeout: 10_000 }).toBe("rise");
    await expect.poll(async () => (await hook(page))?.anim, { timeout: 5_000 }).toEqual({ pageIn: "rise", wordIn: "none" });
    await expect(pressed).toHaveText("Rise");
    // picking the style's own again clears the choice
    await anim.getByRole("button", { name: "Pop" }).click();
    await expect.poll(savedAnimation, { timeout: 10_000 }).toBeNull();
    await expect.poll(async () => (await hook(page))?.anim, { timeout: 5_000 }).toEqual({ pageIn: "pop", wordIn: "none" });
    // Marker: its highlighter wipe stays with an entrance, None takes it away too
    await pickStyle("marker");
    await expect(pressed).toHaveText("Fade");
    await anim.getByRole("button", { name: "Stomp" }).click();
    await expect.poll(savedAnimation, { timeout: 10_000 }).toBe("stomp");
    await expect.poll(async () => (await hook(page))?.anim, { timeout: 5_000 }).toEqual({ pageIn: "stomp", wordIn: "wipe" });
    await anim.getByRole("button", { name: "None" }).click();
    await expect.poll(savedAnimation, { timeout: 10_000 }).toBe("none");
    await expect.poll(async () => (await hook(page))?.anim, { timeout: 5_000 }).toEqual({ pageIn: "none", wordIn: "none" });
    // Word by Word: how each word comes in, four choices in one line; the choice carried over (None) is pressed
    await pickStyle("reveal");
    await expect(anim.getByRole("button")).toHaveText(["None", "Pop", "Fade", "Typing"]);
    await expect(pressed).toHaveText("None");
    const wordTops = await anim.getByRole("button").evaluateAll((bs) => bs.map((b) => Math.round(b.getBoundingClientRect().top)));
    expect(new Set(wordTops).size, "one line").toBe(1);
    await anim.getByRole("button", { name: "Typing" }).click();
    await expect.poll(savedAnimation, { timeout: 10_000 }).toBe("typing");
    await expect.poll(async () => (await hook(page))?.anim, { timeout: 5_000 }).toEqual({ pageIn: "none", wordIn: "wipe" });
    // back on a page style, a stored Typing reads as the nearest entrance (Fade); "Reset" brings the style's own back
    await pickStyle("power");
    await expect(pressed).toHaveText("Fade");
    await expect.poll(async () => (await hook(page))?.anim, { timeout: 5_000 }).toEqual({ pageIn: "fade", wordIn: "none" });
    await page.getByTestId("ed-style-reset").click();
    await expect.poll(savedAnimation, { timeout: 10_000 }).toBeNull();
    await expect(pressed).toHaveText("Pop");
  });

  test("wave 3b: Minimal, Subtitle Bar and Elegant mark the spoken word in a new project, not in one from before", async ({ page, stub }) => {
    const highlight = page.getByTestId("ed-style-highlight-color");
    const pickStyle = async (id: string) => {
      await page.getByTestId(`ed-tile-${id}`).click();
      await expect.poll(async () => (await hook(page))?.preset, { timeout: 5_000 }).toBe(id);
    };
    // a new project (doc version 3): each has a highlight row, its first swatch the text's own white
    const job = await stub.seed("review_speech");
    expect((await stub.doc(job.id)).doc.v).toBe(3);
    await openLive(page, job.id);
    await showCaption(page);
    await openStyle(page);
    await pickStyle("minimal");
    await page.getByTestId("ed-style-customize").click();
    await expect(highlight).toBeVisible();
    const own = highlight.getByRole("button").first();
    await expect(own).toHaveAttribute("aria-pressed", "true");
    // the spoken word keeps the text's colour: its first swatch says so, the text row's says "the style's"
    await expect(own).toHaveAttribute("aria-label", "Same as the text");
    await expect(page.getByTestId("ed-style-text-color").getByRole("button").first()).toHaveAttribute("aria-label", "The style's color");
    expect(await own.evaluate((b) => getComputedStyle(b).backgroundColor)).toBe("rgb(255, 255, 255)");
    await expect(highlight.getByRole("button", { name: "#FFFFFF" })).toHaveCount(0);
    await highlight.getByRole("button", { name: "#FFE600" }).click();
    await expect.poll(async () => (await savedStyle(stub, job.id)).overrides.highlightColor, { timeout: 10_000 }).toBe("#FFE600");
    await expect(highlight.getByRole("button", { name: "#FFE600" })).toHaveAttribute("aria-pressed", "true");
    // a picked text colour is the spoken word's own too: the row starts with it
    await page.getByTestId("ed-style-text-color").getByRole("button", { name: "#38BDF8" }).click();
    await expect.poll(async () => own.evaluate((b) => getComputedStyle(b).backgroundColor), { timeout: 5_000 }).toBe("rgb(56, 189, 248)");
    await expect(highlight.getByRole("button", { name: "#38BDF8" })).toHaveCount(0);
    for (const id of ["subtitle", "elegant"]) {
      await pickStyle(id);
      await expect(highlight, id).toBeVisible();
    }
    // a project from before (doc version 2): the three keep their old look, no highlight row; other styles keep theirs
    const old = await stub.seed("review_speech", { doc_version: 2 });
    expect((await stub.doc(old.id)).doc.v).toBe(2);
    await openLive(page, old.id);
    await showCaption(page);
    await openStyle(page);
    await pickStyle("minimal");
    await page.getByTestId("ed-style-customize").click();
    await expect(page.getByTestId("ed-style-text-color")).toBeVisible();
    for (const id of ["minimal", "subtitle", "elegant"]) {
      if (id !== "minimal") await pickStyle(id);
      await expect(highlight, id).toHaveCount(0);
    }
    await pickStyle("boxed");
    await expect(highlight).toBeVisible();
    // a chip of its own colour: the style's
    await expect(highlight.getByRole("button").first()).toHaveAttribute("aria-label", "The style's color");
    // the doc keeps its version through an edit
    await expect.poll(async () => (await savedStyle(stub, old.id)).presetId, { timeout: 10_000 }).toBe("boxed");
    expect((await stub.doc(old.id)).doc.v).toBe(2);
  });

  test("wave 3b: the animation choices fit their buttons in each of the 14 languages, on phones down to 320 px", async ({ page, stub }, info) => {
    test.setTimeout(420_000);
    // A phone's sheet is the screen's width and its labels are 13 px: at
    // 360 and 320 px a word-by-word style's four cells were narrower than
    // the desktop panel's (Italian "Dissolvenza" was cut); there the row
    // goes to two lines of two.
    const phone = info.project.name !== "desktop";
    const sizes = phone ? [page.viewportSize()!, { width: 360, height: 800 }, { width: 320, height: 800 }] : [page.viewportSize()!];
    const job = await stub.seed("review_speech");
    const cut: Record<string, string[]> = {};
    const overflowing = () =>
      page
        .getByTestId("ed-style-animation")
        .getByRole("button")
        .evaluateAll((bs) =>
          bs
            .filter((b) => {
              const r = document.createRange();
              r.selectNodeContents(b);
              const pad = parseFloat(getComputedStyle(b).paddingLeft) + parseFloat(getComputedStyle(b).paddingRight);
              return b.scrollWidth > b.clientWidth || r.getBoundingClientRect().width > b.getBoundingClientRect().width - pad + 0.01;
            })
            .map((b) => b.textContent ?? ""),
        );
    for (const lang of LANGS) {
      await openWithStorage(page, `/app/edit/${job.id}?captions=v2`, { ...STORAGE, [LANG_KEY]: lang });
      await expect(page.getByTestId("editor-v2")).toBeVisible({ timeout: 45_000 });
      await expect.poll(async () => (await hook(page))?.ready, { timeout: 30_000 }).toBe(true);
      await openStyle(page);
      await page.getByTestId("ed-style-customize").click();
      const over: string[] = [];
      for (const id of ["power", "reveal"]) {
        await page.getByTestId(`ed-tile-${id}`).click();
        await expect.poll(async () => (await hook(page))?.preset, { timeout: 5_000 }).toBe(id);
        await expect(page.getByTestId("ed-style-animation").getByRole("button")).toHaveCount(id === "power" ? 6 : 4);
        await uiFontFor(page, '[data-testid="ed-style-animation"] button');
        for (const size of sizes) {
          await page.setViewportSize(size);
          over.push(...(await overflowing()).map((l) => `${size.width}:${l}`));
          // each label sits in the middle of its cell
          const aligns = await page.getByTestId("ed-style-animation").getByRole("button").evaluateAll((bs) => bs.map((b) => getComputedStyle(b).textAlign));
          expect(new Set(aligns)).toEqual(new Set(["center"]));
        }
        await page.setViewportSize(sizes[0]);
      }
      if (over.length) cut[lang] = over;
    }
    expect(cut).toEqual({});
    // the four in one line where they fit (desktop, Pixel 7), two lines of two on a 360 px phone
    const rows = async () =>
      new Set(await page.getByTestId("ed-style-animation").getByRole("button").evaluateAll((bs) => bs.map((b) => Math.round(b.getBoundingClientRect().top)))).size;
    expect(await rows()).toBe(1);
    if (phone) {
      await page.setViewportSize({ width: 360, height: 800 });
      await expect.poll(rows).toBe(2);
      await page.setViewportSize(sizes[0]);
    }
  });

  test("wave 3b: Reset and Save as default keep room between them, side by side or one under the other", async ({ page, stub }) => {
    const job = await stub.seed("review_speech");
    for (const lang of ["en", "de", "ru"]) {
      await openWithStorage(page, `/app/edit/${job.id}?captions=v2`, { ...STORAGE, [LANG_KEY]: lang });
      await expect(page.getByTestId("editor-v2")).toBeVisible({ timeout: 45_000 });
      await expect.poll(async () => (await hook(page))?.ready, { timeout: 30_000 }).toBe(true);
      await openStyle(page);
      await page.getByTestId("ed-style-customize").click();
      const sizes = (await isPhone(page)) ? [page.viewportSize()!, { width: 360, height: 800 }, { width: 320, height: 800 }] : [page.viewportSize()!];
      for (const size of sizes) {
        await page.setViewportSize(size);
        const a = (await page.getByTestId("ed-style-reset").boundingBox())!;
        const b = (await page.getByTestId("ed-style-save-default").boundingBox())!;
        const side = Math.abs(a.y - b.y) < 1;
        // side by side: 12 px between the buttons (their text 28 px apart); else the second under the first
        if (side) expect(b.x - (a.x + a.width), `${lang} ${size.width}`).toBeGreaterThanOrEqual(11.5);
        else expect(b.y, `${lang} ${size.width}`).toBeGreaterThanOrEqual(a.y + a.height - 0.5);
        // neither runs past the panel
        const panel = (await page.getByTestId("ed-style").boundingBox())!;
        expect(Math.max(a.x + a.width, b.x + b.width), `${lang} ${size.width}`).toBeLessThanOrEqual(panel.x + panel.width + 0.5);
      }
      await page.setViewportSize(sizes[0]);
    }
  });

  test("Customize: collapsed; words per caption and size change the preview and the doc", async ({ page, stub }) => {
    const job = await stub.seed("review_speech");
    await openLive(page, job.id);
    await openStyle(page);
    await expect(page.getByTestId("ed-style-words")).toHaveCount(0);
    await page.getByTestId("ed-style-customize").click();
    await page.getByTestId("ed-style-words").getByRole("button", { name: "1", exact: true }).click();
    await expect.poll(async () => (await savedStyle(stub, job.id)).overrides.wordsPerPage, { timeout: 10_000 }).toBe(1);
    await page.getByTestId("ed-style-reset").click();
    await expect.poll(async () => (await savedStyle(stub, job.id)).overrides.wordsPerPage ?? null, { timeout: 10_000 }).toBeNull();
  });

  test("move a caption: Nur hier, the dot in the Text tab, after a reload; Überall; Zurücksetzen", async ({ page, stub }) => {
    const job = await stub.seed("review_speech");
    await openLive(page, job.id);
    await showCaption(page);
    const id = (await hook(page))!.pageId!;
    const y0 = (await hook(page))!.adjust!.y;
    await page.getByTestId("caption-hit").click();
    await expect(page.getByTestId("caption-box")).toBeVisible();
    await expect(page.getByTestId("caption-zone")).toHaveCount(5); // button zones while selected
    await expect(page.getByTestId("caption-scope-here")).toHaveAttribute("aria-pressed", "true");
    const frameH = (await page.getByTestId("caption-layer").boundingBox())!.height;
    await drag(page, "caption-box", 0, -0.25 * frameH);
    // only this caption moved: the doc holds its own y under its first word's id
    await expect
      .poll(async () => (await savedStyle(stub, job.id)).overrides.captions?.[id]?.y ?? null, { timeout: 10_000 })
      .not.toBeNull();
    const own = (await savedStyle(stub, job.id)).overrides;
    expect(own.captions![id].y!).toBeLessThan(y0 - 0.15);
    expect(own.y).toBeUndefined();
    await expect.poll(async () => (await hook(page))?.adjust?.own).toBe(true);
    // the Text tab marks the row
    await page.keyboard.press("Escape");
    await expect(page.getByTestId("caption-box")).toHaveCount(0);
    await page.getByTestId("ed-tab-text").click();
    await expect(page.getByTestId("ed-row-adjusted")).toHaveCount(1);
    await closeSheet(page);
    // after a reload the caption is still up there
    await page.reload();
    await expect(page.getByTestId("editor-v2")).toBeVisible({ timeout: 45_000 });
    await expect.poll(async () => (await hook(page))?.ready, { timeout: 30_000 }).toBe(true);
    await showCaption(page);
    await expect.poll(async () => (await hook(page))?.adjust).toMatchObject({ own: true, y: own.captions![id].y });
    // Überall: the style moves there, the caption follows the style again, no dot
    await page.getByTestId("caption-hit").click();
    await page.getByTestId("caption-scope-all").click();
    await expect
      .poll(async () => (await savedStyle(stub, job.id)).overrides.y ?? null, { timeout: 10_000 })
      .toBeCloseTo(own.captions![id].y!, 3);
    expect((await savedStyle(stub, job.id)).overrides.captions?.[id]).toBeUndefined();
    // Zurücksetzen (Überall): the style's own position again
    await page.getByTestId("caption-reset").click();
    await expect.poll(async () => (await savedStyle(stub, job.id)).overrides.y ?? null, { timeout: 10_000 }).toBeNull();
    await expect.poll(async () => (await hook(page))?.adjust).toMatchObject({ own: false, y: y0 });
    await page.keyboard.press("Escape");
    await page.getByTestId("ed-tab-text").click();
    await expect(page.getByTestId("ed-row-adjusted")).toHaveCount(0);
  });

  test("resize a caption with the corner: drag, then a click steps the size; reset", async ({ page, stub }) => {
    const job = await stub.seed("review_speech");
    await openLive(page, job.id);
    await showCaption(page);
    const id = (await hook(page))!.pageId!;
    await page.getByTestId("caption-hit").click();
    await drag(page, "caption-size", 40, 20);
    await expect
      .poll(async () => (await savedStyle(stub, job.id)).overrides.captions?.[id]?.sizeScale ?? 0, { timeout: 10_000 })
      .toBeGreaterThan(1.05);
    await expect.poll(async () => (await hook(page))?.adjust?.sizeScale ?? 0).toBeGreaterThan(1.05);
    // a click (no drag) steps to the next size: 90 / 100 / 115 %
    const was = (await hook(page))!.adjust!.sizeScale;
    await page.getByTestId("caption-size").click();
    await expect.poll(async () => (await hook(page))?.adjust?.sizeScale).not.toBe(was);
    // Zurücksetzen (Nur hier): the caption follows the style again
    await page.getByTestId("caption-reset").click();
    await expect
      .poll(async () => (await savedStyle(stub, job.id)).overrides.captions ?? null, { timeout: 10_000 })
      .toBeNull();
    await expect.poll(async () => (await hook(page))?.adjust?.own).toBe(false);
  });
});

test.describe("editor v2: a selected caption (review 7/8/9)", TAG, () => {
  test("a seek ends the selection; a drag never changes a caption that isn't on screen", async ({ page, stub }) => {
    const job = await stub.seed("review_speech");
    await openLive(page, job.id);
    await showCaption(page);
    const first = (await hook(page))!.pageId!;
    await page.getByTestId("caption-hit").click();
    await expect(page.getByTestId("caption-box")).toBeVisible();
    // the playhead moves (a word in the Text tab, the timeline, a key): selection gone
    await page.getByTestId("editor-video").evaluate((v) => {
      (v as HTMLVideoElement).currentTime = 11.5;
    });
    await expect(page.getByTestId("caption-box")).toHaveCount(0);
    await expect.poll(async () => (await hook(page))?.pageId ?? null, { timeout: 15_000 }).not.toBe(first);
    // selecting now takes the caption on screen
    await page.getByTestId("caption-hit").click();
    const now = (await hook(page))!.pageId!;
    expect((await hook(page))!.selected).toBe(now);
    const frameH = (await page.getByTestId("caption-layer").boundingBox())!.height;
    await drag(page, "caption-box", 0, -0.2 * frameH);
    await expect.poll(async () => Object.keys((await savedStyle(stub, job.id)).overrides.captions ?? {}), { timeout: 10_000 }).toEqual([now]);
  });

  test("Escape mid-drag cancels it: nothing saved, no shifted preview", async ({ page, stub }) => {
    const job = await stub.seed("review_speech");
    await openLive(page, job.id);
    await showCaption(page);
    await page.getByTestId("caption-hit").click();
    const box = (await page.getByTestId("caption-box").boundingBox())!;
    await page.mouse.move(box.x + box.width / 2, box.y + box.height / 2);
    await page.mouse.down();
    await page.mouse.move(box.x + box.width / 2, box.y - 120, { steps: 6 });
    await page.keyboard.press("Escape");
    await page.mouse.up();
    await expect(page.getByTestId("caption-box")).toHaveCount(0);
    expect(await page.getByTestId("caption-canvas").evaluate((c) => (c as HTMLCanvasElement).style.transform)).toBe("");
    await page.waitForTimeout(1200); // the debounced autosave would have run
    expect((await savedStyle(stub, job.id)).overrides.captions).toBeUndefined();
    // a new one-finger drag works again (no stale pointers)
    await page.getByTestId("caption-hit").click();
    const frameH = (await page.getByTestId("caption-layer").boundingBox())!.height;
    await drag(page, "caption-box", 0, -0.2 * frameH);
    await expect.poll(async () => Object.keys((await savedStyle(stub, job.id)).overrides.captions ?? {}).length, { timeout: 10_000 }).toBe(1);
  });

  test("Escape elsewhere is not the caption's: renaming the title can still be cancelled", async ({ page, stub }, info) => {
    test.skip(info.project.name !== "desktop", "keyboard");
    const job = await stub.seed("review_speech");
    await openLive(page, job.id);
    await showCaption(page);
    await page.getByTestId("caption-hit").click();
    const before = await page.getByTestId("ed-title").innerText();
    await page.getByTestId("ed-title").click();
    await page.keyboard.press("ControlOrMeta+a");
    await page.keyboard.type("Changed title");
    await page.keyboard.press("Escape");
    await expect(page.getByTestId("ed-title")).toHaveText(before);
  });
});

test.describe("editor v2: the first frame before playback", TAG, () => {
  /** The video has a decoded frame of its own (not only the poster), and where. */
  const frameState = (page: Page) =>
    page.getByTestId("editor-video").evaluate((v) => {
      const el = v as HTMLVideoElement;
      return { ok: el.readyState >= 2 && el.videoWidth > 0, t: el.currentTime, paused: el.paused };
    });
  /** Mean luma of the preview as painted (the video is cross-origin: a screenshot, not getImageData). */
  async function luma(page: Page): Promise<number> {
    const img = await loadImage(await page.getByTestId("editor-video").screenshot());
    const c = createCanvas(img.width, img.height);
    const ctx = c.getContext("2d");
    ctx.drawImage(img, 0, 0);
    const d = ctx.getImageData(0, 0, img.width, img.height).data;
    let sum = 0;
    for (let i = 0; i < d.length; i += 4) sum += 0.299 * d[i] + 0.587 * d[i + 1] + 0.114 * d[i + 2];
    return sum / (d.length / 4);
  }

  test("with the analysis' poster: shown until the video has its frame at the first clip", async ({ page, stub }) => {
    const job = await stub.seed("review_speech");
    let posterAsked = false;
    page.on("request", (r) => {
      if (r.url().includes(`/jobs/${job.id}/poster`)) posterAsked = true;
    });
    // no caption opt-in: every v2 editor gets the still
    await openWithStorage(page, `/app/edit/${job.id}`, { "cleocuts.editor.tourDone.v1": "1" });
    await expect(page.getByTestId("editor-v2")).toBeVisible({ timeout: 45_000 });
    await expect(page.getByTestId("editor-video")).toHaveAttribute("preload", "metadata");
    await expect.poll(() => posterAsked, { timeout: 15_000 }).toBe(true);
    const first = (await stub.job(job.id))!.edit_segments[0]?.start ?? 0;
    await expect.poll(() => frameState(page), { timeout: 20_000 }).toMatchObject({ ok: true, paused: true });
    expect(Math.abs((await frameState(page)).t - Math.max(0.001, first))).toBeLessThan(0.05);
    // the poster goes once the video has a frame (after edits it may show an old first clip)
    await expect(page.getByTestId("editor-video")).not.toHaveAttribute("poster", /.+/);
    expect(await luma(page)).toBeGreaterThan(20); // a picture, not black
  });

  test("without a poster: the video preloads and seeks to the first clip, captions on the still", async ({ page, stub }) => {
    const job = await stub.seed("review_speech", { poster: false });
    await openLive(page, job.id);
    await expect(page.getByTestId("editor-video")).toHaveAttribute("preload", "auto");
    await expect(page.getByTestId("editor-video")).not.toHaveAttribute("poster", /.+/);
    await expect.poll(() => frameState(page), { timeout: 20_000 }).toMatchObject({ ok: true, paused: true });
    expect(await luma(page)).toBeGreaterThan(20);
    // the caption layer drew that still: the cut's first frame (round 3:
    // the player lands inside a clip's first frame on the render's grid,
    // which ends at most 1.5 frames after the clip's start — wordcuts10)
    await expect
      .poll(async () => {
        const t = (await hook(page))?.t ?? null;
        return t !== null && t >= 0 && t < 1.5 / 30 + 0.001;
      }, { timeout: 15_000 })
      .toBe(true);
  });

  test("a cut on the server's preview: the frame on screen stays while the rebuilt file loads, never black", async ({ page, stub }) => {
    // No proxy (production): each stored cut swaps in a rebuilt preview file.
    const job = await stub.seed("review_speech", { proxy: "off" });
    await openWithStorage(page, `/app/edit/${job.id}`, { "cleocuts.editor.tourDone.v1": "1" });
    await expect(page.getByTestId("editor-v2")).toBeVisible({ timeout: 45_000 });
    await expect.poll(() => frameState(page), { timeout: 20_000 }).toMatchObject({ ok: true, paused: true });
    expect(await luma(page)).toBeGreaterThan(20);
    // The rebuilt file comes slowly (storage), until released.
    let release!: () => void;
    const slow = new Promise<void>((r) => (release = r));
    let asked = false;
    await page.route(`${API}/jobs/${job.id}/preview-video*`, async (route) => {
      if (new URL(route.request().url()).searchParams.get("v") !== "1") {
        asked = true;
        await slow;
      }
      await route.fallback();
    });
    await cutWords(page, "Nobody", "point.");
    await expect.poll(() => asked, { timeout: 60_000 }).toBe(true);
    await expect(page.getByTestId("editor-video")).not.toHaveAttribute("src", /[?&]v=1$/);
    // the frame it had, held over the video while the new file loads
    await page.waitForTimeout(500);
    expect(await luma(page)).toBeGreaterThan(20);
    const hold = page.getByTestId("ed-hold");
    await expect(hold).toHaveAttribute("data-on", "");
    // the new file's frame: the hold goes, a picture all along
    release();
    await expect.poll(() => frameState(page), { timeout: 20_000 }).toMatchObject({ ok: true });
    await expect(hold).not.toHaveAttribute("data-on");
    expect(await luma(page)).toBeGreaterThan(20);
  });
});
