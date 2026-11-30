import Link from "next/link";
import LivePaper from "../../../components/LivePaper";
import SiteHeader, { btnPrimary } from "../../../components/SiteHeader";

export default async function PaperPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  const apiUrl = process.env.NEXT_PUBLIC_API_URL;
  return (
    <main className="mx-auto box-border w-full max-w-[1200px] px-4 sm:px-8">
      <SiteHeader />
      {apiUrl ? (
        <>
          <h1 className="mb-4 mt-0 text-2xl font-extrabold tracking-tight">Paper {id}</h1>
          <LivePaper apiUrl={apiUrl} id={id} />
        </>
      ) : (
        <section className="mx-auto my-16 flex max-w-[560px] flex-col items-start gap-4 rounded-xl border border-solid border-line bg-panel p-8">
          <h1 className="m-0 text-2xl font-extrabold tracking-tight">This paper needs the pipeline API</h1>
          <p className="m-0 text-muted">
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
