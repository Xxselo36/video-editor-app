"use client";
import { SignIn, SignUp } from "@clerk/nextjs";

// As wide as AuthScreen's column (Clerk's own width leaves a phone's card
// narrower than the note above it).
const APPEARANCE = { elements: { rootBox: { width: "100%" }, cardBox: { width: "100%", maxWidth: "100%" } } };

// Path routing under the /sign-in and /sign-up catch-all routes. The
// ?redirect_url= set by AppGate / the pricing page is honoured by Clerk.
export default function ClerkAuthForm({ mode }: { mode: "sign-in" | "sign-up" }) {
  return mode === "sign-in" ? <SignIn appearance={APPEARANCE} /> : <SignUp appearance={APPEARANCE} />;
}
