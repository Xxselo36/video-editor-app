/**
 * English — the default language and the source of truth for all keys,
 * split by where the strings are used:
 *   site.ts    landing page, library, legal notes, shared components
 *   app.ts     the /app screens outside the editor
 *   mail.ts    emails
 *   landing.ts, editor.ts, deleting.ts   only where they are shown
 * English is bundled with every page (the fallback), but for the last line:
 * whoever shows those registers them (i18n registerEnglish; parts.test.ts
 * looks after it). The other languages are loaded on first use, whole
 * (i18n/index.tsx). They are Partial<> of this; missing keys fall back here.
 */
import { enApp } from "./app";
import { enMail } from "./mail";
import type { enDeleting } from "./deleting";
import type { enEditor } from "./editor";
import type { enLanding } from "./landing";
import { enSite } from "./site";

/** Bundled with every page. */
export const en = { ...enSite, ...enApp, ...enMail };
export type LandingKey = keyof typeof enLanding;
export type DeletingKey = keyof typeof enDeleting;
export type MessageKey = keyof typeof en | LandingKey | EditorKey | DeletingKey;
export type SiteKey = keyof typeof enSite;
export type AppKey = keyof typeof enApp;
export type EditorKey = keyof typeof enEditor;
export type MailKey = keyof typeof enMail;
/** A language's messages (the other languages: every key, CI-checked). */
export type Dict = Partial<Record<MessageKey, string>>;
