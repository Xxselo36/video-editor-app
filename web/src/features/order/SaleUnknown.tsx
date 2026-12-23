"use client";
/**
 * An order page while nobody knows yet whether plans are for sale to this
 * visitor: its place, without a word about plans. If the server can't be
 * reached, that.
 */
import { CircleAlert } from "lucide-react";
import { ActionButton, Message, MessagePage, Say } from "@/components/billing/Message";
import { useT } from "@/i18n";
import { loadBillingConfig, refreshMe, useBillingLoadFailed, useMe } from "@/lib/account";
import { Frame, OrderSkeleton } from "./Frame";

export function SaleUnknown() {
  const t = useT();
  const failed = useBillingLoadFailed();
  // (With a test key the account says whether it may buy.)
  const { status } = useMe();
  return (
    <Frame>
      {failed || status === "error" ? (
        <MessagePage>
          <Message icon={CircleAlert} tone="bad" title={t("common.error.title")}>
            <Say>{t("app.notice.offline")}</Say>
            <ActionButton
              variant="tint"
              onClick={() => {
                void loadBillingConfig();
                void refreshMe();
              }}
            >
              {t("app.errors.tryAgain")}
            </ActionButton>
          </Message>
        </MessagePage>
      ) : (
        <OrderSkeleton />
      )}
    </Frame>
  );
}
