import Link from "next/link";
import LivePaper from "../../../components/LivePaper";
import SiteHeader, { btnPrimary } from "../../../components/SiteHeader";
import { LEDE, PAGE, PAGE_TITLE } from "../../../lib/styles";

export default async function PaperPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  const apiUrl = process.env.NEXT_PUBLIC_API_URL;
  return (
    <main className={`${PAGE} pb-16`}>
      <SiteHeader />
      {apiUrl ? (
        <>
          <h1 className={`${PAGE_TITLE} [overflow-wrap:anywhere]`}>
            Paper <span className="font-mono text-[0.55em] font-normal text-muted">{id}</span>
          </h1>
          <LivePaper apiUrl={apiUrl} id={id} />
        </>
      ) : (
        <section className="flex max-w-[640px] flex-col items-start gap-4 pt-4">
          <h1 className={PAGE_TITLE}>This paper needs the pipeline API</h1>
          <p className={LEDE}>
            This copy of Topple is running in demo mode, so it can show the sample tower but can&apos;t load or check your own papers.
          </p>
          <Link href="/" className={btnPrimary}>
            Back to the demo
          </Link>
        </section>
      )}
    </main>
  );
}
