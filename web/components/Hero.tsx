import { DEMO_VIDEO_URL, TAGLINE } from "../lib/site";
import { LEDE } from "../lib/styles";
import { btnPrimary, btnSecondary } from "./SiteHeader";

export default function Hero() {
  return (
    <section className="grid gap-4 pb-6 pt-6 sm:pb-8 sm:pt-10 min-[960px]:grid-cols-[max-content_minmax(0,1fr)] min-[960px]:items-end min-[960px]:gap-14">
      <h1 className="m-0 text-[clamp(24px,7.4vw,44px)] font-bold leading-[1.06] tracking-[-0.015em] min-[960px]:text-[clamp(30px,3.9vw,48px)]">
        <span className="block whitespace-nowrap">Read the paper.</span>
        <span className="block whitespace-nowrap">Check the foundation.</span>
      </h1>
      <div className="flex flex-col gap-4">
      <p className={LEDE}>{TAGLINE}</p>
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
      </div>
    </section>
  );
}
