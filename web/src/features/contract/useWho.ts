/**
 * Who fills in the form, as far as the account says: whoever is signed in
 * needn't say it again (the notes on § 356a BGB, BT-Drs. 21/1856). Held
 * still from the first thing that is typed: an answer that comes later must
 * not take it away.
 */
import { useState } from "react";
import { useAuthState, useMe, type Me } from "@/lib/account";

export type Who = {
  me: Me | null;
  email: string;
  name: string;
  /** Has ordered, and we don't know their name: the form then says who is
   *  signed in and asks for none. */
  nameless: boolean;
};

export function useWho(): Who & { key: string; typing: () => void } {
  const auth = useAuthState();
  const { me } = useMe();
  const now: Who = {
    me: auth.signedIn ? me : null,
    email: (auth.signedIn && (me?.contract?.email ?? auth.email ?? me?.user?.email)) || "",
    name: (auth.signedIn && me?.contract?.name) || "",
    nameless: auth.signedIn && Boolean(me?.legal_buttons) && !me?.contract?.name,
  };
  const [held, setHeld] = useState<Who | null>(null);
  const who = held ?? now;
  return {
    ...who,
    // The fields start from these: a new answer gives new fields.
    key: `${who.email} ${who.name} ${who.nameless}`,
    typing: () => {
      if (!held) setHeld(now);
    },
  };
}
