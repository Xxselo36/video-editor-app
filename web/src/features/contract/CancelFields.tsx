"use client";
/**
 * How a contract is to end: the kind of cancellation, the reason for one for
 * good cause, and the day. The same fields wherever a cancellation is filled
 * in: on /cancel, and by the owner for one that came by letter
 * (features/admin/sections/EnterForm). They keep what is typed themselves;
 * ./check reads them out of their form.
 */
import { useState } from "react";
import { Choices } from "@/components/ui/Choices";
import { Select } from "@/components/ui/Select";
import { TextArea } from "@/components/ui/TextArea";
import { TextField } from "@/components/ui/TextField";
import { REASON_MAX } from "@/lib/selling/forms";
import { lastDay } from "./check";
import { useSay } from "./messages";

export function CancelFields({ first, wrong }: { /** The first day it can end. */ first: string; wrong: { reason?: string; end?: string } }) {
  const { say } = useSay();
  const [forCause, setForCause] = useState(false);
  const [onDay, setOnDay] = useState(false);
  return (
    <>
      <Choices
        label={say("cancel.kind")}
        name="type"
        defaultValue="ordinary"
        onChange={(type) => setForCause(type === "extraordinary")}
        options={[
          { value: "ordinary", text: say("cancel.ordinary") },
          { value: "extraordinary", text: say("cancel.extraordinary") },
        ]}
      />
      {/* (Hidden, not gone: what is typed is still there after a change of mind.) */}
      <div hidden={!forCause}>
        <TextArea label={say("cancel.reason")} name="reason" error={wrong.reason} maxLength={REASON_MAX} rows={2} />
      </div>
      <Select label={say("cancel.end")} name="when" defaultValue="soon" onChange={(e) => setOnDay(e.target.value === "day")}>
        <option value="soon">{say("cancel.soon")}</option>
        <option value="day">{say("cancel.onDate")}</option>
      </Select>
      <div hidden={!onDay}>
        <TextField label={say("cancel.date")} name="end" type="date" min={first} max={lastDay(first)} error={wrong.end} />
      </div>
    </>
  );
}
