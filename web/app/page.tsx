import type { Graph } from "@jenga/core";
import demoJson from "../public/papers/demo.json";
import PaperView from "../components/PaperView";

const graph = demoJson as Graph;

export default async function Home() {
  const title = typeof graph.paper.title === "string" ? graph.paper.title : "Untitled paper";
  return (
    <main className="page">
      <header>
        <span className="badge">Demo paper</span>
        <h1>{title}</h1>
      </header>
      <PaperView graph={graph} />
    </main>
  );
}
