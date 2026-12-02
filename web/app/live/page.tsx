import type { Metadata } from "next";
import LiveShowcase from "../../components/LiveShowcase";
import SiteHeader from "../../components/SiteHeader";

export const metadata: Metadata = { title: "Topple Live" };

export default function LivePage() {
  return (
    <main className="mx-auto box-border w-full max-w-[1100px] px-4 sm:px-8">
      <SiteHeader />
      <LiveShowcase />
    </main>
  );
}
