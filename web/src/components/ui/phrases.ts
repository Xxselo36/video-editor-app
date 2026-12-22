/** Lines of Japanese end at a phrase, not inside a word (Safari ignores it
 *  and breaks as before), Korean ones between words: for running text in
 *  utility classes, as the start screens' styles have it. */
export const PHRASES = "[&:lang(ja)]:[word-break:auto-phrase] [&:lang(ko)]:break-keep";
