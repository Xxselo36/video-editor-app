"use client";
/**
 * /data while the build says that nothing is sold: for whoever tries the sale
 * with a test key, whose terms point here already (lib/account useForSale).
 * Everybody else finds no such page, and none of its words: they are a chunk
 * of their own.
 */
import dynamic from "next/dynamic";
import { notFound } from "next/navigation";
import { useForSale } from "@/lib/account";

const DataText = dynamic(() => import("./DataText").then((m) => m.DataText), { ssr: false });

export function DataTrial() {
  const forSale = useForSale();
  if (forSale === false) notFound();
  return forSale ? <DataText /> : <main aria-busy="true" />;
}
