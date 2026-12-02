import type { Graph } from "@topple/core";
import demoJson from "../public/papers/demo.json";
import ExampleTabs from "../components/ExampleTabs";
import Hero from "../components/Hero";
import HeroNumbers from "../components/HeroNumbers";
import { loadEvalSummary } from "../lib/evalSummary";
import HomeUpload from "../components/HomeUpload";
import PaperView from "../components/PaperView";
import SiteHeader from "../components/SiteHeader";

const graph = demoJson as Graph;

const STEPS = [
  { title: "Read the paper", body: "Upload a PDF. We find the claims, the conclusions and every cited source, and flag hidden text." },
  { title: "Check every source", body: "Each reference is looked up in public registries and checked for retractions and corrections." },
  {
    title: "Make Claude show its evidence",
    body: "A verdict only stands if its quote appears word for word in the source. Otherwise it says \"can't verify\".",
  },
];

export default async function Home() {
  const apiUrl = process.env.NEXT_PUBLIC_API_URL;
  const title = typeof graph.paper.title === "string" ? graph.paper.title : "Untitled paper";
  return (
    <main className="mx-auto box-border w-full max-w-[1200px] px-4 sm:px-8">
      <SiteHeader />
      <Hero />
      <HeroNumbers summary={loadEvalSummary()} />
      <section id="demo" className="scroll-mt-6 pb-4">
        <PaperView
          graph={graph}
          tabs={<ExampleTabs />}
          caption={
            <>
              Sample data: <span>{title}</span>. The structure comes from the demo paper.
            </>
          }
        />
      </section>
      <p className="m-0 pb-4 text-[15px] text-muted">
        Checking text as you read or write it? Try{" "}
        <a href="/live" className="text-accent">
          Topple Live, the Chrome extension
        </a>
        .
      </p>
      <section id="how" className="flex scroll-mt-6 flex-col gap-5 pb-12 pt-12">
        <h2 className="m-0 text-[32px] font-extrabold tracking-[-0.02em]">How it works</h2>
        <ol className="m-0 grid list-none grid-cols-[repeat(auto-fit,minmax(260px,1fr))] gap-4 p-0">
          {STEPS.map((s, i) => (
            <li key={s.title} className="border-0 border-t-2 border-solid border-line pt-3.5">
              <p className="m-0 mb-1.5 font-mono text-xs uppercase tracking-[0.06em] text-muted">Step {i + 1}</p>
              <h3 className="m-0 mb-1.5 text-lg">{s.title}</h3>
              <p className="m-0 text-muted">{s.body}</p>
            </li>
          ))}
        </ol>
      </section>
      <section id="check" className="scroll-mt-6 pb-12">
        <h2 className="mb-4 mt-0 text-[32px] font-extrabold tracking-[-0.02em]">Check your own paper</h2>
        {apiUrl ? <HomeUpload apiUrl={apiUrl} /> : <p>Uploads open when the pipeline is live</p>}
      </section>
      <footer id="trust" className="flex scroll-mt-6 flex-wrap justify-between gap-4 border-0 border-t border-solid border-line pb-12 pt-6 text-[13px] text-muted">
        <span>Built for SlayHacks 2026</span>
        <p className="m-0">Scores test the paper&apos;s sources, not its own experiments.</p>
      </footer>
    </main>
  );
}
