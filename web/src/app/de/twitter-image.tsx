import { renderShareImage } from "@/lib/shareImage";
import { SHARE_IMAGE_ALT_DE } from "@/lib/site";

// /de's link previews (X / Twitter card): the share image in German. A segment's
// image file wins over the images its page's generateMetadata takes over
// from the root (lib/seo.ts), so /de previews in German and / in English.
export const alt = SHARE_IMAGE_ALT_DE;
export const size = { width: 1200, height: 630 };
export const contentType = "image/png";

export default async function Image() {
  return renderShareImage("de");
}
