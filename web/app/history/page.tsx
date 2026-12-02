import type { Metadata } from "next";
import HistoryList from "../../components/HistoryList";
import SiteHeader from "../../components/SiteHeader";

export const metadata: Metadata = { title: "History · Topple" };

export default function HistoryPage() {
  return (
    <main className="mx-auto box-border w-full max-w-[1200px] px-4 pb-16 sm:px-8">
      <SiteHeader />
      <h1 className="mb-2 mt-4 text-[32px] font-extrabold tracking-[-0.02em]">History</h1>
      <p className="mb-6 mt-0 max-w-[640px] text-muted">
        The papers you checked from this device. This list is stored in your browser only, so it isn&apos;t shared and doesn&apos;t follow you to another device. The server keeps each paper for 7 days.
      </p>
      <HistoryList />
    </main>
  );
}
