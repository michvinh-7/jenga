import type { Graph } from "@jenga/core";
import demoJson from "../public/papers/demo.json";
import HomeUpload from "../components/HomeUpload";
import PaperView from "../components/PaperView";

const graph = demoJson as Graph;

export default async function Home() {
  const apiUrl = process.env.NEXT_PUBLIC_API_URL;
  const title = typeof graph.paper.title === "string" ? graph.paper.title : "Untitled paper";
  return (
    <main className="page">
      <header>
        <span className="badge">Demo paper</span>
        <h1>{title}</h1>
      </header>
      <PaperView graph={graph} />
      <section>
        <h2>Check your own paper</h2>
        {apiUrl ? <HomeUpload apiUrl={apiUrl} /> : <p>Uploads open when the pipeline is live</p>}
      </section>
      <footer>
        <p>Scores test the paper&apos;s sources, not its own experiments.</p>
      </footer>
    </main>
  );
}
