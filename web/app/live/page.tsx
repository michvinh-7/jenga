import type { Metadata } from "next";
import LiveShowcase from "../../components/LiveShowcase";
import SiteHeader from "../../components/SiteHeader";
import { PAGE } from "../../lib/styles";

export const metadata: Metadata = { title: "Topple Live" };

export default function LivePage() {
  return (
    <main className={PAGE}>
      <SiteHeader />
      <LiveShowcase />
    </main>
  );
}
