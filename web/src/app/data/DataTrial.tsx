"use client";
/**
 * /data while the build says that nothing is sold: for whoever tries the sale
 * with a test key, whose terms point here already (lib/account useForSale).
 * Everybody else finds no such page, and none of its words: they are a chunk
 * of their own. Until the server has answered it is a page all the same, as
 * the forms are (features/contract/FormRoute), and says nothing.
 */
import dynamic from "next/dynamic";
import { notFound } from "next/navigation";
import { BarePage } from "@/features/contract/frame";
import { useBillingLoadFailed, useForSale } from "@/lib/account";

const DataText = dynamic(() => import("./DataText").then((m) => m.DataText), { ssr: false });

export function DataTrial() {
  const forSale = useForSale();
  const failed = useBillingLoadFailed();
  if (forSale) return <DataText />;
  if (forSale === false || failed) notFound();
  return (
    <BarePage>
      <div aria-busy="true">
        {[32, 96, 160, 160].map((height, i) => (
          <div key={i} className="skeleton mb-4" style={{ height }} />
        ))}
      </div>
    </BarePage>
  );
}
