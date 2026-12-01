import { renderShareImage } from "@/lib/shareImage";
import { SHARE_IMAGE_ALT } from "@/lib/site";

// X / Twitter card (summary_large_image): the same image as Open Graph.
export const alt = SHARE_IMAGE_ALT;
export const size = { width: 1200, height: 630 };
export const contentType = "image/png";

export default async function Image() {
  return renderShareImage();
}
