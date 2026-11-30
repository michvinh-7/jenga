import { DEMO_VIDEO_URL, TAGLINE } from "../lib/site";
import { btnPrimary, btnSecondary } from "./SiteHeader";

export default function Hero() {
  return (
    <section className="flex flex-col gap-6 pb-8 pt-6 sm:pb-10 sm:pt-12">
      <h1 className="m-0 max-w-[900px] text-[clamp(40px,8vw,72px)] font-extrabold leading-[1.02] tracking-[-0.03em]">
        <span className="block">Read the paper.</span>
        <span className="block font-serif text-[1.055em] font-normal italic tracking-[-0.01em]">Check the foundation.</span>
      </h1>
      <p className="m-0 max-w-[640px] text-[19px] leading-relaxed text-muted">{TAGLINE}</p>
      <div className="flex flex-col gap-3 sm:flex-row sm:flex-wrap">
        <a href="#check" className={`${btnPrimary} w-full sm:w-auto`}>
          Check your paper
        </a>
        {DEMO_VIDEO_URL && (
          <a href={DEMO_VIDEO_URL} className={`${btnSecondary} w-full sm:w-auto`}>
            Watch the demo
          </a>
        )}
      </div>
    </section>
  );
}
