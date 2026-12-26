"use client";
/**
 * What the finger touches where a tap opens a file chooser, on an iPhone
 * or iPad (nothing elsewhere).
 *
 * Safari grows its menu (Photo Library, Take Video, Choose File) out of the
 * element that was touched, and draws that element's box first, all black:
 * on the start card a black slab as large as the card, then the menu (the
 * owner's recording, Dec 2026; WebKit's createFallbackTargetedPreview with
 * the bounds of the touched element, seen in Safari 26.4). This is touched
 * instead and has no box: 0 × 0, only its ::after lies over what it is in.
 * With nothing to draw the menu grows out of the finger.
 *
 * In a button (which must be positioned, the ::after covers it) the click
 * goes on to the button; put it inside the label, not beside it, or a flex
 * gap makes room for it. Over a button (the start card's), `onTap` does
 * what that button does; the button itself stays for the keyboard and
 * VoiceOver.
 *
 * The file input itself is display: none: newer WebKit (Sep 2026) opens the
 * menu at the input where it has a box, and at the finger where it has none.
 */
import s from "./chooserTap.module.css";
import { useIsIOS } from "./videoPicker";

export function ChooserTap({ onTap }: { onTap?: () => void }) {
  return useIsIOS() ? <span aria-hidden data-chooser-tap className={s.tap} onClick={onTap} /> : null;
}
