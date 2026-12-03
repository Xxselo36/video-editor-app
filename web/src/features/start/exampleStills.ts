/**
 * The example frames' stills (./ExampleFrames), shared with NewVideoPage:
 * it preloads the front one with the page (the screen's largest element;
 * else it is fetched only once the screen's own chunk has rendered). No
 * styles here, so the page's first load stays as it was.
 */
const DIR = "/landing/video";

/** A ring poster's half-size copy (270×480, webp quality 75). */
export const still = (file: string) => `${DIR}/${file}-270.webp`;
/** Its sources: the half-size copy and the poster itself (540×960). */
export const stillSrcSet = (file: string) => `${DIR}/${file}-270.webp 270w, ${DIR}/${file}.webp 540w`;

/** The still in front. */
export const FRONT_STILL = "ring-cafe";
/** The front frame's width (start.module.css .drop --still; the smaller
 *  --still-compact, with an upload offered or a message on the card,
 *  picks the same source). */
export const FRONT_SIZES = "(min-width: 960px) 140px, (min-height: 780px) 160px, (max-height: 600px) 88px, 120px";
