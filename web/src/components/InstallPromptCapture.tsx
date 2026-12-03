"use client";
/**
 * Loads lib/installPrompt with the /app layout (app/app/layout.tsx): its
 * listener for the browser's install prompt runs from the first /app
 * screen on, so "App installieren" in Einstellungen has the event even
 * when the browser sent it before that screen opened. Renders nothing.
 */
import "@/lib/installPrompt";

export function InstallPromptCapture() {
  return null;
}
