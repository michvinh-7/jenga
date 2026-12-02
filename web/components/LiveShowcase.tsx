import Image from "next/image";
import Link from "next/link";
import { LIVE_CREDIT, LIVE_DECK_URL, REPO_URL } from "../lib/site";
import { btnPrimary, btnSecondary } from "./SiteHeader";

const STEPS = [
  { title: "Select text", body: "Highlight a paragraph on any page: a ChatGPT answer, a Google Doc, a draft. Or paste it into the side panel." },
  { title: "Right-click, or press the shortcut", body: "Choose “Check claims with Topple”, or press Ctrl+Shift+Y (Cmd+Shift+Y on a Mac)." },
  { title: "Read the side panel", body: "Each claim gets a verdict, its sources, the deciding quote from each abstract, and a mini tower you can pull apart." },
];

const VERDICTS = [
  { name: "Supported", body: "Its sources back it up.", dot: "var(--block-holds)" },
  { name: "Shaky", body: "The evidence is mixed, weak or only partly matches.", dot: "var(--block-wobbling)" },
  { name: "Unsupported", body: "A source it relies on fails it (retracted, missing or contradicting).", dot: "var(--block-fallen)" },
  { name: "Couldn't verify", body: "No source could confirm or deny it from the abstracts available.", dot: "var(--block-unscored)" },
];

export const SHOTS: { src: string; w: number; h: number; alt: string; caption: string; crop?: boolean }[] = [
  { src: "/live/page-highlights.png", w: 1240, h: 660, alt: "A ChatGPT answer with each checked claim highlighted green, amber or red.", caption: "Claims are highlighted on the page in their verdict's colour. Your own text boxes are never changed." },
  { src: "/live/side-panel.png", w: 760, h: 3290, alt: "The Topple Live side panel showing three claims: one shaky, one unsupported and one supported, each with a mini tower and its sources.", caption: "The side panel: a verdict per claim, with sources and quotes. Cropped here; it keeps scrolling.", crop: true },
  { src: "/live/pull-a-source.png", w: 760, h: 1288, alt: "A claim with one of its two sources pulled out: the claim tilts and drops to 0%, and the text says it would go from shaky to unsupported.", caption: "Pull a source out to see whether the claim wobbles or falls without it." },
  { src: "/live/number-check.png", w: 760, h: 940, alt: "A warning that the figure “45%” isn't in any abstract that backs the claim, so it may be invented or misquoted.", caption: "The number check flags a figure that none of the backing abstracts contain." },
];

export default function LiveShowcase() {
  return (
    <>
      <section className="flex flex-col gap-5 pb-10 pt-6 sm:pt-12">
        <p className="m-0 font-mono text-xs uppercase tracking-[0.06em] text-muted">Chrome extension</p>
        <h1 className="m-0 max-w-[900px] text-[clamp(36px,7vw,64px)] font-extrabold leading-[1.04] tracking-[-0.03em]">
          Topple Live.
          <span className="block font-serif text-[1.055em] font-normal italic tracking-[-0.01em]">See what each claim stands on.</span>
        </h1>
        <p className="m-0 max-w-[640px] text-[19px] leading-relaxed text-muted">
          The web app checks a finished paper. Topple Live checks the text in front of you, wherever you read or write it, with the same registry lookups, retraction checks, word-for-word quotes and weakest-link scoring.
        </p>
        <div className="flex flex-col gap-3 sm:flex-row sm:flex-wrap">
          <a href="#install" className={`${btnPrimary} w-full sm:w-auto`}>
            Install it
          </a>
          <a href={LIVE_DECK_URL} className={`${btnSecondary} w-full sm:w-auto`}>
            Read the pitch deck (PDF)
          </a>
        </div>
      </section>

      <section id="how" className="scroll-mt-6 pb-10" aria-labelledby="how-h">
        <h2 id="how-h" className="mb-4 mt-0 text-[28px] font-extrabold tracking-[-0.02em]">How it works</h2>
        <ol className="m-0 grid list-none grid-cols-[repeat(auto-fit,minmax(240px,1fr))] gap-4 p-0">
          {STEPS.map((s, i) => (
            <li key={s.title} className="border-0 border-t-2 border-solid border-line pt-3.5">
              <p className="m-0 mb-1.5 font-mono text-xs uppercase tracking-[0.06em] text-muted">Step {i + 1}</p>
              <h3 className="m-0 mb-1.5 text-lg">{s.title}</h3>
              <p className="m-0 text-muted">{s.body}</p>
            </li>
          ))}
        </ol>
      </section>

      <section className="pb-10" aria-labelledby="see-h">
        <h2 id="see-h" className="mb-2 mt-0 text-[28px] font-extrabold tracking-[-0.02em]">What it looks like</h2>
        <p role="note" className="m-0 mb-5 rounded-lg border border-solid border-warn bg-warn/10 px-3 py-2 text-sm text-warn">
          These screenshots show the extension&apos;s built-in sample. Its papers and quotes are invented to show the layout. They are not a live check.
        </p>
        <div className="grid grid-cols-[repeat(auto-fit,minmax(280px,1fr))] items-start gap-6">
          {SHOTS.map((s) => (
            <figure key={s.src} className="m-0 flex min-w-0 flex-col gap-2">
              <Image src={s.src} width={s.w} height={s.h} alt={s.alt} className={`h-auto w-full rounded-xl border border-solid border-line ${s.crop ? "max-h-[640px] object-cover object-top" : ""}`} />
              <figcaption className="text-sm text-muted">{s.caption}</figcaption>
            </figure>
          ))}
        </div>
      </section>

      <section className="pb-10" aria-labelledby="verdicts-h">
        <h2 id="verdicts-h" className="mb-4 mt-0 text-[28px] font-extrabold tracking-[-0.02em]">What a verdict means</h2>
        <ul className="m-0 grid list-none grid-cols-[repeat(auto-fit,minmax(240px,1fr))] gap-3 p-0">
          {VERDICTS.map((v) => (
            <li key={v.name} className="rounded-xl border border-solid border-line bg-panel p-4">
              <p className="m-0 font-semibold">
                <i aria-hidden="true" className="mr-2 inline-block size-3.5 rounded-sm align-[-2px]" style={{ background: v.dot }} />
                {v.name}
              </p>
              <p className="m-0 mt-1 text-sm text-muted">{v.body}</p>
            </li>
          ))}
        </ul>
        <div className="mt-5 rounded-xl border border-solid border-danger bg-danger/10 p-4">
          <h3 className="m-0 text-lg">The number check</h3>
          <p className="m-0 mt-1 text-muted">
            If a claim contains a figure, say “45%”, and none of the abstracts backing it contain that figure, the panel warns that the figure may be invented or misquoted.
          </p>
        </div>
        <p className="m-0 mt-4 text-sm text-muted">Topple Live shows what the evidence supports, not whether a claim is true.</p>
      </section>

      <section id="install" className="scroll-mt-6 pb-10" aria-labelledby="install-h">
        <h2 id="install-h" className="mb-3 mt-0 text-[28px] font-extrabold tracking-[-0.02em]">Install it</h2>
        <p className="m-0 mb-3 text-muted">It isn&apos;t on the Chrome Web Store yet, so you load it from the repository:</p>
        <ol className="m-0 flex list-decimal flex-col gap-1.5 pl-5">
          <li>
            Get the code from <a href={REPO_URL} className="text-accent">the repository</a>, then run <code className="font-mono text-sm">npm ci</code> and <code className="font-mono text-sm">npm run build -w extension</code>.
          </li>
          <li>
            In Chrome, open <code className="font-mono text-sm">chrome://extensions</code> and turn on Developer mode.
          </li>
          <li>
            Choose Load unpacked and pick <code className="font-mono text-sm">extension/dist</code>.
          </li>
          <li>Open the side panel and choose Try a sample to see a check with no server, or open Settings to point it at a server or your own Anthropic or Gemini key.</li>
        </ol>
      </section>

      <footer className="flex flex-wrap justify-between gap-4 border-0 border-t border-solid border-line pb-12 pt-6 text-[13px] text-muted">
        <p className="m-0">
          {LIVE_CREDIT.name} {LIVE_CREDIT.what}.
        </p>
        <Link href="/" className="text-accent">
          Back to the paper tower
        </Link>
      </footer>
    </>
  );
}
