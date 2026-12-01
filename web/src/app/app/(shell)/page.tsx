// /app: the dashboard, or on the v2 opt-in the Projects page (UX12,
// features/jobs/AppHome). Route files only mount a feature (UX5,
// PLAN_TECH §1.2).
import type { Metadata } from "next";
import { AppHome as Home } from "@/features/jobs/AppHome";

// The server's English title is the screen's heading (the client shows
// it in the UI language: PageTitle).
export const metadata: Metadata = { title: "Projects" };

export default function AppHome() {
  return <Home />;
}
