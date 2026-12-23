"use client";
/**
 * "Dein Vertrag" in the account: every contract as a file, and the two ways
 * out (lib/selling/waysOut; what a link does stands under it, never in it).
 * "Vertrag widerrufen" leaves after its last day: the footer still has it.
 * Without a contract that runs only the files stay.
 */
import { useState } from "react";
import Link from "next/link";
import { CalendarX2, ChevronRight, Download, FileText, LoaderCircle } from "lucide-react";
import { WithdrawButton } from "@/components/site/ContractLinks";
import { Icon } from "@/components/ui/Icon";
import { cx } from "@/components/ui/cx";
import { Label } from "@/features/settings/parts";
import s from "@/features/settings/settings.module.css";
import { refreshMe, type Me } from "@/lib/account";
import { CANCEL_PATH } from "@/lib/paths";
import { contractDay, contractDayShort, contractToday } from "@/lib/selling/format";
import { saveContract } from "@/lib/selling/orders";
import type { ContractFile, FormLang } from "@/lib/selling/types";
import { useWaysOut } from "@/lib/selling/waysOut";
import { isChange, nameOf, productOf, withdrawUntil } from "./contracts";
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
  return (
    <section className={cx(s.group, a.contract)} aria-labelledby="account-contract" lang={lang} data-testid="account-contract">
      <h2 id="account-contract" className={s.groupTitle}>
        {say("own.title")}
      </h2>
      {files.length > 0 && <Files files={files} />}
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
              {contract.status === "ending"
                ? say("own.cancelled", { date: contractDayShort(contract.ends_at, lang) })
                : say("own.cancel")}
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
function withdrawNote(entries: Parameters<typeof withdrawUntil>[0], say: Say, lang: FormLang): string | null {
  const { contract, change } = withdrawUntil(entries);
  const day = (iso: string) => contractDayShort(iso, lang);
  if (contract === null) return say("own.withdrawFull");
  if (contract && change) return say("own.withdrawBoth", { date: day(contract), change: day(change) });
  if (contract) return say("own.withdraw", { date: day(contract) });
  return change ? say("own.withdrawChange", { change: day(change) }) : null;
}

/** One is "Vertragstext als PDF"; of several each is named by what was
 *  ordered. */
function Files({ files }: { files: ContractFile[] }) {
  const { say, lang } = useSay();
  const [saving, setSaving] = useState<string | null>(null);
  const [failed, setFailed] = useState(false);
  const save = async (file: ContractFile) => {
    if (saving) return;
    setSaving(file.order_id);
    setFailed(false);
    try {
      const day = contractToday(Date.parse(file.ordered_at));
      await saveContract(file.order_id, `CleoCuts-${isChange(file) ? "Tarifwechsel" : "Vertrag"}-${day}`);
      // (A plan whose mail hasn't gone out yet starts with its file.)
      void refreshMe();
    } catch {
      setFailed(true);
    } finally {
      setSaving(null);
    }
  };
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
              onClick={() => void save(file)}
              data-testid="account-contract-file"
            >
              <span className={s.tile} aria-hidden="true">
                <Icon icon={FileText} />
              </span>
              <Label name={name} sub={<span className="normal-nums">{busy ? say("own.saving") : sub}</span>} />
              <Icon icon={busy ? LoaderCircle : Download} className={cx(s.chev, busy && a.spin)} />
            </button>
          );
        })}
      </div>
      {failed && (
        <p role="alert" className={cx(a.note, a.noteFailed)}>
          {say("own.saveFailed")}
        </p>
      )}
    </div>
  );
}
