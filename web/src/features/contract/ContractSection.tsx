"use client";
/**
 * "Dein Vertrag" in the account: every contract as a file, and the two ways
 * out (lib/selling/waysOut; what a link does stands under it, never in it).
 * "Vertrag widerrufen" leaves after its last day: the footer still has it.
 * Without a contract that runs only the files stay.
 */
import Link from "next/link";
import { CalendarX2, ChevronRight, Download, FileText } from "lucide-react";
import { ClickFailed } from "@/components/billing/Message";
import { useSaveContract } from "@/components/billing/useSaveContract";
import { WithdrawButton } from "@/components/site/ContractLinks";
import { Icon } from "@/components/ui/Icon";
import { Turning } from "@/components/ui/Turning";
import { cx } from "@/components/ui/cx";
import { Label } from "@/features/settings/parts";
import s from "@/features/settings/settings.module.css";
import { refreshMe, type Me } from "@/lib/account";
import type { DeEn } from "@/lib/i18n/deEn";
import { CANCEL_PATH } from "@/lib/paths";
import { contractDay, contractDayShort } from "@/lib/selling/format";
import type { ContractFile } from "@/lib/selling/types";
import { useWaysOut } from "@/lib/selling/waysOut";
import { beingChecked, isChange, nameOf, productOf, withdrawUntil } from "./contracts";
import { WAYS_OUT } from "./entry";
import { useSay, type Say } from "./messages";
import a from "./account.module.css";

export function ContractSection({ me }: { me: Me }) {
  const { say, lang } = useSay();
  const ways = useWaysOut();
  const { contract } = me;
  const files = me.documents ?? [];
  // (undefined: the server couldn't read them, so there may be one.)
  const runs = contract !== null;
  if (!files.length && !(runs && ways.cancel)) return null;
  const note = contract && withdrawNote(contract.withdraw, say, lang);
  const checked = contract && beingChecked(contract, lang);
  // It ends, and not because somebody cancelled it.
  const withdrawn = contract?.status === "ending" && contract.withdrawal?.ends;
  return (
    <section className={cx(s.group, a.contract)} aria-labelledby="account-contract" lang={lang} data-testid="account-contract">
      <h2 id="account-contract" className={s.groupTitle}>
        {say("own.title")}
      </h2>
      {checked && (
        <p className={a.checked} data-testid="account-withdrawal">
          {checked}
          {withdrawn && ` ${say("next.endsLatest", { date: contractDayShort(contract.ends_at, lang) })}`}
        </p>
      )}
      {files.length > 0 && <Files files={files} waiting={me.order?.state === "paid" ? me.order.id : null} />}
      {runs && ways.cancel && (
        <div>
          <div className={s.card}>
            <Link href={CANCEL_PATH} className={s.row}>
              <span className={s.tile} aria-hidden="true">
                <Icon icon={CalendarX2} />
              </span>
              <Label name={WAYS_OUT[lang].cancel} />
              <Icon icon={ChevronRight} className={s.chev} />
            </Link>
          </div>
          {contract && (
            <p className={a.note}>
              {contract.status === "ending" && !withdrawn
                ? contract.active_at
                  ? say("own.cancelled", { date: contractDayShort(contract.ends_at, lang) })
                  : say("own.cancelledWaits")
                : say(contract.active_at ? "own.cancel" : "own.cancelWaits")}
            </p>
          )}
        </div>
      )}
      {runs && ways.withdraw === "button" && (
        <div>
          <WithdrawButton size="row" />
          {note && <p className={cx(a.note, a.noteButton)}>{note}</p>}
        </div>
      )}
    </section>
  );
}

/** Until when what can be withdrawn. null: nothing certain to say (an order
 *  that isn't paid yet). */
function withdrawNote(entries: Parameters<typeof withdrawUntil>[0], say: Say, lang: DeEn): string | null {
  const { contract, change } = withdrawUntil(entries);
  const day = (iso: string) => contractDayShort(iso, lang);
  if (contract === null) return say("own.withdrawFull");
  if (contract && change) return say("own.withdrawBoth", { date: day(contract), change: day(change) });
  if (contract) return say("own.withdraw", { date: day(contract) });
  return change ? say("own.withdrawChange", { change: day(change) }) : null;
}

/** One is "Vertragstext als PDF"; of several each is named by what was
 *  ordered. `waiting`: the order whose plan starts with its file. */
function Files({ files, waiting }: { files: ContractFile[]; waiting: string | null }) {
  const { say, lang } = useSay();
  const { save, saving, failed, starting, said } = useSaveContract(lang, refreshMe);
  return (
    <div>
      <div className={s.card}>
        {files.map((file) => {
          const busy = saving === file.order_id;
          const [name, sub] =
            files.length === 1
              ? [say("own.pdf"), nameOf(file, lang)]
              : [productOf(file, lang), say("own.pdfOf", { date: contractDay(file.ordered_at, lang) })];
          return (
            <button
              key={file.order_id}
              type="button"
              className={s.row}
              aria-busy={busy || undefined}
              onClick={() =>
                void save({
                  id: file.order_id,
                  orderedAt: file.ordered_at,
                  change: isChange(file),
                  waits: file.order_id === waiting,
                })
              }
              data-testid="account-contract-file"
            >
              <span className={s.tile} aria-hidden="true">
                <Icon icon={FileText} />
              </span>
              <Label name={name} sub={<span className="normal-nums">{busy ? said.saving : sub}</span>} />
              {busy ? <Turning size={18} className={s.chev} /> : <Icon icon={Download} className={s.chev} />}
            </button>
          );
        })}
      </div>
      {failed && <ClickFailed className={a.noteFailed}>{said.failed}</ClickFailed>}
      {starting && (
        <p role="status" className={a.note}>
          {said.starting}
        </p>
      )}
    </div>
  );
}
