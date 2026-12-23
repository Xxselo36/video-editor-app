"use client";
/**
 * The field above the accounts: somebody writes, and the owner looks for who
 * it is, by a part of an address, the name in the contract or a number (the
 * order's, or one of Stripe's). The list below follows while he types. What
 * he types is mostly an address: it goes into the question (../api getUsers)
 * and nowhere else, not into the page's own address or its attributes.
 */
import { useEffect, useRef, type FormEvent, type KeyboardEvent } from "react";
import { Search, X } from "lucide-react";
import { cx } from "@/components/ui/cx";
import { fieldFrame } from "@/components/ui/field";
import { Icon } from "@/components/ui/Icon";
import { typedEmail } from "@/lib/typedEmail";
import s from "../admin.module.css";
import { useDashboard, useStrings } from "../parts";
import { USERS_FIRST } from "../store";

/** A word is typed in this time: not every letter is a question. */
const PAUSE_MS = 250;
/** What the server takes (backend/admin_api.py SEARCH_MAX). */
const LONGEST = 200;

export function UserSearch() {
  const { t } = useStrings();
  const { store } = useDashboard();
  const input = useRef<HTMLInputElement>(null);
  const timer = useRef<ReturnType<typeof setTimeout>>(undefined);
  useEffect(() => () => clearTimeout(timer.current), []);

  const look = () => {
    clearTimeout(timer.current);
    const q = typedEmail(input.current?.value ?? "");
    const { filter, q: before = "" } = store.users.get().query;
    if (q === before) return;
    // It begins among all of them: who is meant may be under another filter.
    void store.users.ask({ filter: q && !before ? "all" : filter, limit: USERS_FIRST, q });
  };
  const clear = () => {
    if (!input.current) return;
    input.current.value = "";
    input.current.focus();
    look();
  };
  const onInput = () => {
    clearTimeout(timer.current);
    timer.current = setTimeout(look, PAUSE_MS);
  };
  const onSubmit = (e: FormEvent) => {
    e.preventDefault();
    look();
    // The keyboard is in front of what was found.
    if (window.matchMedia("(pointer: coarse)").matches) input.current?.blur();
  };
  const onKeyDown = (e: KeyboardEvent) => {
    if (e.key !== "Escape" || !input.current?.value) return;
    e.preventDefault();
    clear();
  };

  return (
    <form role="search" className={s.search} onSubmit={onSubmit}>
      <Icon icon={Search} size={17} className={s.searchSign} />
      <input
        ref={input}
        type="search"
        className={fieldFrame(false)}
        aria-label={t("users.search")}
        placeholder={t(store.selling ? "users.search.what" : "users.search.email")}
        maxLength={LONGEST}
        enterKeyHint="search"
        autoComplete="off"
        autoCapitalize="none"
        autoCorrect="off"
        spellCheck={false}
        onInput={onInput}
        onKeyDown={onKeyDown}
        data-testid="admin-user-search"
      />
      <button type="button" className={cx(s.iconButton, s.searchClear)} aria-label={t("users.search.clear")} onClick={clear}>
        <Icon icon={X} size={18} />
      </button>
    </form>
  );
}
