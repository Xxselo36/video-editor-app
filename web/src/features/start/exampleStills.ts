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
/** The front frame's width (start.module.css .examples --w; 104 px on a
 *  tall phone with an interrupted upload offered picks the same source). */
export const FRONT_SIZES = "(min-width: 960px) 120px, (min-height: 780px) 128px, (max-height: 600px) 72px, 104px";
