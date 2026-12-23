"use client";
import { AppPage } from "@/components/AppPage";
import { AppGate } from "@/components/auth/AppGate";
import { OrderCard } from "@/components/billing/OrderCard";
import { PageTitle } from "@/components/PageTitle";
import { AppShell } from "@/components/shell/AppShell";
import { useT } from "@/i18n";
import { useMe } from "@/lib/account";

/** The card where the account has it: in the app shell, below its title, once
 *  GET /me is there. */
export default function CardAlone() {
  return (
    <AppGate>
      <AppShell>
        <Account />
      </AppShell>
    </AppGate>
  );
}

function Account() {
  const title = useT()("app.account.title");
  const { me } = useMe();
  return (
    <AppPage width="2xl">
      <PageTitle bar={title}>{title}</PageTitle>
      {me && <OrderCard me={me} order={me.order ?? null} />}
      <p data-testid="below-the-card">{me?.plan ?? "–"}</p>
    </AppPage>
  );
}
