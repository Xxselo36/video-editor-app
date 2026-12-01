import { renderShareImage } from "@/lib/shareImage";
import { SHARE_IMAGE_ALT } from "@/lib/site";

// Link previews (WhatsApp, iMessage, Slack, LinkedIn, …): one image for
// the whole site, generated at build time. The public pages name it in
// their own Open Graph tags (lib/seo.ts).
export const alt = SHARE_IMAGE_ALT;
export const size = { width: 1200, height: 630 };
export const contentType = "image/png";

export default async function Image() {
  return renderShareImage();
}
