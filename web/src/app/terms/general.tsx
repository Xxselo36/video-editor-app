/**
 * What the English terms say with and without paid plans. Those are sold in
 * German only: while they are, the English text is these parts and no others
 * (./SoldTerms); the beta's has its own between them (./BetaTerms).
 */
import Link from "next/link";
import { H, Mail, Ul } from "@/components/legal/LegalPage";
import { AUTH_ENABLED } from "@/lib/auth";
import { OPERATOR, STORAGE_DAYS } from "@/lib/legal";

export const SCOPE = (
  <>
    These terms apply to the use of CleoCuts (cleocuts.com), operated by {OPERATOR.name} (details in the{" "}
    <Link href="/imprint" className="underline underline-offset-2">imprint</Link>). Different terms of users do not
    apply.
  </>
);

export const SERVICE = (
  <>
    CleoCuts edits videos you upload: it recognises the speech, removes pauses, filler words and failed takes, adds
    captions and renders the result. Results are produced automatically with AI and may contain mistakes — please check
    them before publishing.
  </>
);

/** Sections 3 to 7: under these numbers in every version, in German too
 *  (the imprint names section 6, the note for other languages 3 and 5). */
export const AGE_TO_STORAGE = (
  <>
    <H>3. Minimum age and account</H>
    <p>
      You must be at least 16 years old; by uploading, you confirm that you are.{" "}
      {AUTH_ENABLED
        ? "If you create an account, keep your sign-in details confidential; you are responsible for activity under your account. An account is personal and may not be shared. You can delete it at any time."
        : "You don't need an account."}
    </p>

    <H>4. Your content and our right to process it</H>
    <p>
      You keep all rights to your videos. You grant us the simple (non-exclusive) right, limited to the time we
      store them, to store, copy, edit (cut, transcribe, caption, convert) and provide your content to you — only
      to provide the service to you, including through our service providers (see the{" "}
      <Link href="/privacy" className="underline underline-offset-2">privacy policy</Link>). We do not publish
      your content and do not use it for advertising.
    </p>

    <H>5. Your assurances</H>
    <p>
      You only upload content you have the necessary rights to. In particular, you assure that every person who
      can be seen or heard in your videos (face, voice) has agreed to the recording and to its editing, and that
      you hold the rights to any music and other third-party material you use. If you culpably breach these
      assurances, you indemnify us against the resulting claims of third parties.
    </p>

    <H>6. Prohibited content and use</H>
    <p className="mb-2">In particular, content is not allowed that</p>
    <Ul>
      <li>breaks the law or infringes the rights of others (such as copyright, trademarks or personality rights);</li>
      <li>contains sexual depictions of minors, non-consensual intimate imagery or pornographic content;</li>
      <li>glorifies violence, incites hatred or violence, or degrades people for protected characteristics;</li>
      <li>supports terrorism or spreads unconstitutional symbols;</li>
      <li>harasses or threatens others or discloses private data of third parties;</li>
      <li>deceptively imitates real people without their consent (deepfakes).</li>
    </Ul>
    <p className="mt-2">
      It is also prohibited to disrupt or overload the service, circumvent limits, upload malware or use the
      service in an automated way without our permission.
    </p>
    <p className="mt-2">
      We do not scan uploaded content automatically for violations. Anyone can notify us of illegal content by
      e-mail (see the{" "}
      <Link href="/imprint#report" className="underline underline-offset-2">
        imprint, “Report illegal content”
      </Link>
      ); a person reviews every notice. If content breaks the law or these terms, we may delete the project and
      block further uploads.
    </p>
    <p className="mt-2">
      If you disagree with our decision — whether you sent the notice or are affected by it&nbsp;— write to{" "}
      <Mail address={OPERATOR.email} />; we will then review it again. You can also go to court.{" "}
      {AUTH_ENABLED
        ? "If we delete or block your content, we send you the reasons by e-mail (Art.\u00a017\u00a0DSA)."
        : "As long as CleoCuts is used without an account, we know no contact details of uploaders; once there are accounts with an e-mail address, we will send those affected the reasons for every such decision by e-mail (Art.\u00a017\u00a0DSA)."}
    </p>

    <H>7. Storage and deletion</H>
    <Ul>
      <li>
        Every project shows you until when you can edit it. Once you have exported it, it also says how long the
        finished video stays. The day shown there counts; for older projects it can be later than described here.
      </li>
      <li>
        <b>Project:</b> We delete your recording and the project {STORAGE_DAYS.edit}&nbsp;days after the upload. After
        that you can no longer edit or export it.
      </li>
      <li>
        <b>Finished video:</b> We delete it {STORAGE_DAYS.keep}&nbsp;days after the last export, together with its
        title, the text for your post and the caption files.
      </li>
      <li>If you never exported a project, everything is gone after the {STORAGE_DAYS.edit}&nbsp;days.</li>
      <li>
        We only delete once the day shown is over. We can&apos;t restore what has been deleted, so download finished
        videos in time.
      </li>
    </Ul>
  </>
);

export const LIABILITY = (
  <p>
    We are liable without limitation for intent and gross negligence and for injury to life, body or health.
    For slight negligence we are only liable for breach of essential contractual obligations, limited to the
    typical, foreseeable damage. Liability under the Product Liability Act remains unaffected.
  </p>
);

export const FINAL = (
  <p>
    German law applies, excluding the UN Convention on Contracts for the International Sale of Goods; mandatory
    consumer protection rules of the country where you live remain unaffected. Contact:{" "}
    <Mail address={OPERATOR.email} />
  </p>
);
