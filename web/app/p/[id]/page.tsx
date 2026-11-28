import Link from "next/link";
import LivePaper from "../../../components/LivePaper";

export default async function PaperPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  const apiUrl = process.env.NEXT_PUBLIC_API_URL;
  if (!apiUrl) {
    return (
      <main className="page">
        <p>This paper needs the pipeline API.</p>
        <Link href="/">Back to the demo</Link>
      </main>
    );
  }
  return (
    <main className="page">
      <h1>Paper {id}</h1>
      <LivePaper apiUrl={apiUrl} id={id} />
    </main>
  );
}
