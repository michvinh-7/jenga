import type { Graph } from "@topple/core";
import { DEMO_PAPER } from "../lib/site";
import demoJson from "../public/papers/demo.json";
import ExampleTabs from "../components/ExampleTabs";
import Hero from "../components/Hero";
import HeroNumbers from "../components/HeroNumbers";
import { loadEvalSummary } from "../lib/evalSummary";
import { PAGE, RULED, RULED_ITEM, SECTION_TITLE, SPLIT } from "../lib/styles";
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
    <main className={PAGE}>
      <SiteHeader />
      <Hero />
      <section id="demo" className="scroll-mt-6 pb-4">
        <PaperView
          graph={graph}
          tabs={<ExampleTabs />}
          caption={
            <>
              Real Topple run:{" "}
              <a href={DEMO_PAPER.url} className="text-accent">
                {title}
              </a>{" "}
              ({DEMO_PAPER.credit},{" "}
              <a href={DEMO_PAPER.license.url} className="text-accent">
                {DEMO_PAPER.license.name}
              </a>
              ). {DEMO_PAPER.note} {DEMO_PAPER.checked}
            </>
          }
        />
      </section>
      <HeroNumbers summary={loadEvalSummary()} />
      <p className="m-0 pt-6 text-[15px] text-muted">
        Checking text as you read or write it? Try{" "}
        <a href="/live" className="text-accent">
          Topple Live, the Chrome extension
        </a>
        .
      </p>
      <section id="how" className={`${SPLIT} scroll-mt-6 pt-14`}>
        <h2 className={SECTION_TITLE}>How it works</h2>
        <ol className={RULED}>
          {STEPS.map((s, i) => (
            <li key={s.title} className={`${RULED_ITEM} flex gap-5`}>
              <span aria-hidden="true" className="w-6 shrink-0 text-2xl font-bold leading-none text-muted [font-stretch:115%]">{i + 1}</span>
              <div>
                <h3 className="m-0 mb-1 text-lg">{s.title}</h3>
                <p className="m-0 max-w-[36em] font-serif leading-relaxed text-muted">{s.body}</p>
              </div>
            </li>
          ))}
        </ol>
      </section>
      <section id="check" className={`${SPLIT} scroll-mt-6 py-14`}>
        <h2 className={SECTION_TITLE}>Check your own paper</h2>
        {apiUrl ? <HomeUpload apiUrl={apiUrl} /> : <p className="m-0">Uploads open when the pipeline is live</p>}
      </section>
      <footer id="trust" className="flex scroll-mt-6 flex-wrap justify-between gap-4 border-0 border-t border-solid border-line pb-12 pt-6 text-[13px] text-muted">
        <span>Built for SlayHacks 2026</span>
        <p className="m-0">Scores test the paper&apos;s sources, not its own experiments.</p>
      </footer>
    </main>
  );
}
