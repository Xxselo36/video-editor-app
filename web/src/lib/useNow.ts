import { useEffect, useState, useSyncExternalStore } from "react";
import { serverAhead, subscribeServerClock } from "./serverClock";

/** serverNow(), again every `ms` and as soon as the server's clock is known. */
export function useNow(ms: number): number {
  const [here, setHere] = useState(() => Date.now());
  const ahead = useSyncExternalStore(subscribeServerClock, serverAhead, () => 0);
  useEffect(() => {
    const id = setInterval(() => setHere(Date.now()), ms);
    return () => clearInterval(id);
  }, [ms]);
  return here + ahead;
}
