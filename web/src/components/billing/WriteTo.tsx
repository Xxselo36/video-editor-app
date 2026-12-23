"use client";
import { useBillingConfig } from "@/lib/account";
import { mailto, OPERATOR } from "@/lib/legal";
import { LINK } from "./Message";

/** A sentence whose "{email}" is whom to write to, as a link: the address the
 *  contracts name (the server's), else the imprint's. */
export function WriteTo({ children }: { children: string }) {
  const address = useBillingConfig()?.operator?.email ?? OPERATOR.email;
  const [before, after] = children.split("{email}");
  return (
    <>
      {before}
      <a href={mailto(address)} className={LINK}>
        {address}
      </a>
      {after}
    </>
  );
}
