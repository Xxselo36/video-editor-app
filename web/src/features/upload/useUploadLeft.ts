/**
 * How long upload `id` of this page still takes, as its screen says it
 * (./uploadSpeed): looked at once a second, since the line must also go when
 * nothing is reported any more (a stalled connection). null: nothing to say.
 */
import { useEffect, useState } from "react";
import { measure, NEW_METER, type UploadLeft } from "./uploadSpeed";
import { getLiveUpload, sentBytes } from "./uploadState";

const LOOK_MS = 1_000;

export function useUploadLeft(id: string): UploadLeft {
  const [left, setLeft] = useState<UploadLeft>(null);
  useEffect(() => {
    let meter = NEW_METER;
    const timer = setInterval(() => {
      const live = getLiveUpload(id);
      const bytes = sentBytes(id);
      const runs = live && bytes && !live.uploaded && !live.starting;
      meter = runs ? measure(meter, { at: performance.now(), ...bytes, waiting: live.paused }) : NEW_METER;
      setLeft(meter.left);
    }, LOOK_MS);
    return () => clearInterval(timer);
  }, [id]);
  return left;
}
