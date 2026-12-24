"use client";
import type { ReactNode } from "react";
import { SignIn, SignUp } from "@clerk/nextjs";

// As wide as AuthScreen's column (Clerk's own width leaves a phone's card
// narrower than the note above it).
const APPEARANCE = { elements: { rootBox: { width: "100%" }, cardBox: { width: "100%", maxWidth: "100%" } } };

// Path routing under the /sign-in and /sign-up catch-all routes. The
// ?redirect_url= set by AppGate / the pricing page is honoured by Clerk.
// withSignUp: an address without an account goes on to the code and gets one
// (steps under /sign-in/create). An approved person has none the first time,
// and every button of the closed beta leads to signing in.
// `fallback`: in the card's place until Clerk has drawn it.
export default function ClerkAuthForm({ mode, fallback }: { mode: "sign-in" | "sign-up"; fallback?: ReactNode }) {
  return mode === "sign-in" ? (
    <SignIn withSignUp appearance={APPEARANCE} fallback={fallback} />
  ) : (
    <SignUp appearance={APPEARANCE} fallback={fallback} />
  );
}
