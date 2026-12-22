/** The cost chart's numbers (sections/CostChart): its scale and its peak. */

const STEPS = [1, 2, 4, 6, 8, 10];

/** The top of the scale: the smallest of 1, 2, 4, 6, 8 times a power of ten
 *  that holds `max`, so that half of it is a plain number too. 0 for no
 *  costs at all. */
export function niceTop(max: number): number {
  if (!(max > 0) || !Number.isFinite(max)) return 0;
  const unit = 10 ** Math.floor(Math.log10(max));
  // (Rounded: 3 * 0.1 is not 0.3 in floating point.)
  const step = STEPS.find((s) => s * unit >= max * (1 - 1e-9)) ?? 10;
  return Number((step * unit).toPrecision(3));
}

/** The index of the largest value, the latest of equal ones; -1 if none is above 0. */
export function peakIndex(values: readonly number[]): number {
  let at = -1;
  values.forEach((v, i) => {
    if (v > 0 && (at < 0 || v >= values[at])) at = i;
  });
  return at;
}
