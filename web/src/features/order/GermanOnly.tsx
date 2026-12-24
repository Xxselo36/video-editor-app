"use client";
/**
 * The order page, the contract and its mail are the server's, in German. Who
 * reads the app in another language is told so before they order, on the page
 * itself, and where an order waits to be paid: in English, as everything
 * around an order is for them (./messages).
 */
import { useLang } from "@/i18n";

export function GermanOnly({ className }: { className?: string }) {
  if (useLang() === "de") return null;
  return (
    <p lang="en" className={className}>
      Orders and contracts are in German only.
    </p>
  );
}
