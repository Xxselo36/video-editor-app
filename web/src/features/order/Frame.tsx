"use client";
/** The pages around an order stand outside the app shell, as the editor does:
 *  nothing in them but the order, and the box above the button fits on one
 *  screen with it. The legal footer comes after them. */
import type { ReactNode } from "react";
import { AvatarButton } from "@/components/auth/AccountMenu";
import { SubpageHeader } from "@/components/billing/SubpageHeader";
import { cx } from "@/components/ui/cx";
import s from "./order.module.css";

/** `crumb`: what the page is; none while that isn't known. No choice of
 *  language up there: the order page is in German only. */
export function Frame({ crumb, children }: { crumb?: string; children: ReactNode }) {
  return (
    <div className={s.frame}>
      <SubpageHeader
        homeHref="/app"
        title={crumb}
        // (As high before it is known who is signed in.)
        tools={
          <div className="flex min-h-11 items-center">
            <AvatarButton large />
          </div>
        }
      />
      {children}
    </div>
  );
}

/** The place of the order page. It says nothing: there may be none. */
export function OrderSkeleton() {
  return (
    <main className={s.page} aria-busy="true">
      <div aria-hidden="true">
        <div className={cx("skeleton", s.skBack)} />
        <div className={cx("skeleton", s.skTitle)} />
        <div className={s.cols}>
          <div>
            <div className={cx("skeleton", s.skSteps)} />
            <div className={cx("skeleton", s.skFacts)} />
          </div>
          <div className={s.act}>
            {[0, 1, 2].map((i) => (
              <div key={i} className={cx("skeleton", s.skTick)} />
            ))}
          </div>
        </div>
      </div>
    </main>
  );
}
