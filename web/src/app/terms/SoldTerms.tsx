/**
 * The terms while plans are sold: the server's German text as it comes
 * (backend/terms_text.py), the same as in the PDF and in every contract. It
 * alone counts, so it is there whatever language the site is in; a site that
 * isn't German has the general part in English above it (./general).
 */
import { Fragment } from "react";
import { FileDown } from "lucide-react";
import { H, LegalHead, LegalShell, Ul } from "@/components/legal/LegalPage";
import { PRESS, buttonClass } from "@/components/ui/Button";
import { Icon } from "@/components/ui/Icon";
import { cx } from "@/components/ui/cx";
import { contractDay, unbroken } from "@/lib/selling/format";
import type { Terms, TermsBlock } from "@/lib/selling/types";
import { AGE_TO_STORAGE, FINAL, LIABILITY, SCOPE, SERVICE } from "./general";

const PDF = `${process.env.NEXT_PUBLIC_BACKEND_URL}/billing/documents/terms.pdf`;

export function SoldTerms({ terms }: { terms: Terms }) {
  return (
    <LegalShell doc="terms">
      <article lang="en" data-legal-lang="en" className="mb-12 border-b border-[var(--border)] pb-12">
        <LegalHead title="Terms of service" updated={{ lang: "en", day: contractDay(terms.version, "en") }} />
        <div className="mt-5 rounded-xl border border-[var(--border)] bg-[var(--surface-2)] px-4 pt-3 pb-1 font-medium text-[var(--text-strong)]">
          <p>Paid plans are sold in German only. The German version applies.</p>
          <a href="#agb" className="inline-flex min-h-11 items-center underline underline-offset-2">
            Read the German version
          </a>
        </div>
        <H>1. Scope</H>
        <p>
          {SCOPE} If you use CleoCuts without a paid plan, the contract is concluded when you upload your first video.
        </p>
        <H>2. The service</H>
        <p>{SERVICE}</p>
        {AGE_TO_STORAGE}
        <H>8. Liability</H>
        {LIABILITY}
        <H>9. Final provisions</H>
        {FINAL}
      </article>

      <article id="agb" lang="de" className="scroll-mt-6">
        <LegalHead title="AGB" updated={{ lang: "de", day: contractDay(terms.version, "de") }} />
        <a href={PDF} className={cx(buttonClass("tint", "md"), PRESS, "mt-3 inline-flex min-h-11 items-center gap-2")}>
          <Icon icon={FileDown} size={17} />
          AGB als PDF
        </a>
        {terms.sections.map(({ key, title, blocks }) => (
          <section key={key}>
            <H id={key}>{unbroken(title)}</H>
            {/* (The first block is the title once more.) */}
            {parts(blocks.slice(1)).map((part, i) =>
              part[0]?.[0] === "h1" ? (
                <div key={i} className="my-4 rounded-xl border border-[var(--border)] px-4 pt-1 pb-4">
                  <Blocks blocks={part} />
                </div>
              ) : (
                <Blocks key={i} blocks={part} />
              ),
            )}
          </section>
        ))}
      </article>
    </LegalShell>
  );
}

/** The notice of the right to withdraw and its form are the law's words and
 *  stand apart from ours: each has a title of its own (h1) and ends with its
 *  page of the PDF (break). */
function parts(blocks: TermsBlock[]): TermsBlock[][] {
  const out: TermsBlock[][] = [[]];
  for (const block of blocks) {
    if (block[0] === "break") out.push([]);
    else if (block[0] === "h1") out.push([block]);
    else out[out.length - 1].push(block);
  }
  return out.filter((part) => part.length > 0);
}

const HEADING = "mt-4 mb-1 font-semibold text-[var(--text-strong)]";

function Blocks({ blocks }: { blocks: TermsBlock[] }) {
  return blocks.map((block, i) => {
    const [kind, text] = block;
    if (kind === "h1" || kind === "h3") {
      return (
        <h3 key={i} className={HEADING}>
          {text}
        </h3>
      );
    }
    if (kind === "h2") {
      return (
        <h4 key={i} className={HEADING}>
          {text}
        </h4>
      );
    }
    if (kind !== "li") {
      return (
        <p key={i} className="mt-2 wrap-break-word">
          <Linked>{text ?? ""}</Linked>
        </p>
      );
    }
    if (blocks[i - 1]?.[0] === "li") return null; // in the list that began before it
    const end = blocks.findIndex((b, j) => j > i && b[0] !== "li");
    return (
      <div key={i} className="mt-2 wrap-break-word">
        <Ul>
          {blocks.slice(i, end < 0 ? undefined : end).map(([, item], j) => (
            <li key={j}>
              <Linked>{item ?? ""}</Linked>
            </li>
          ))}
        </Ul>
      </div>
    );
  });
}

// An address of a page or of a mail, without what the sentence puts after it.
const ADDRESS = /(https?:\/\/[^\s()„“"]*[^\s()„“".,:;!?]|[\w.+-]+@[\w-]+(?:\.[\w-]+)+)/;

/** The text as it is, its addresses as links. */
function Linked({ children }: { children: string }) {
  return unbroken(children)
    .split(ADDRESS)
    .map((piece, i) =>
      i % 2 ? (
        <a key={i} href={piece.includes("://") ? piece : `mailto:${piece}`} className="underline underline-offset-2">
          {piece}
        </a>
      ) : (
        <Fragment key={i}>{piece}</Fragment>
      ),
    );
}
