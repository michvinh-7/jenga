import type { Metadata } from "next";
import type { ReactNode } from "react";
import SiteHeader from "../../components/SiteHeader";
import { LEDE, PAGE, PAGE_TITLE, RULED, RULED_ITEM, SECTION_TITLE } from "../../lib/styles";
import { loadEvalSummary, percent, type EvalSummary } from "../../lib/evalSummary";

export const metadata: Metadata = { title: "Trust · Topple" };

const H2 = `${SECTION_TITLE} mb-3`;

function Item({ title, children }: { title: string; children: ReactNode }) {
  return (
    <li className={RULED_ITEM}>
      <p className="m-0 font-semibold">{title}</p>
      <p className="m-0 mt-1 font-serif leading-relaxed text-muted">{children}</p>
    </li>
  );
}

export function TrustView({ summary }: { summary: EvalSummary | null }) {
  return (
    <main className={`${PAGE} pb-16`}>
      <SiteHeader />
      <div className="max-w-[780px]">
      <h1 className={PAGE_TITLE}>What you can trust, and what you can&apos;t</h1>
      <p className={LEDE}>
        Topple checks a paper&apos;s <strong className="text-ink">sources</strong>. It doesn&apos;t judge the paper&apos;s own experiments or whether its argument is sound.
      </p>

      <section className="mt-12" aria-labelledby="does">
        <h2 id="does" className={H2}>What Claude does, and never does</h2>
        <ul className={RULED}>
          <Item title="Does: reads the paper and grades each link">
            Claude pulls out the references, the claims that cite them and the conclusions, then grades whether each cited source supports its claim, from the source&apos;s abstract.
          </Item>
          <Item title="Does: has to show its evidence">
            Every verdict needs a quote that appears word for word in the abstract. Code checks that, not Claude. If the quote isn&apos;t there, the verdict becomes &quot;can&apos;t verify&quot;.
          </Item>
          <Item title="Never: decides whether a source exists or was retracted">
            Registries answer that (OpenAlex, Crossref, PubMed, Retraction Watch data). A reference is only &quot;not found&quot; with positive evidence, such as a dead DOI. Anything else that fails to resolve is shown grey as unresolved.
          </Item>
          <Item title="Never: sets the score">
            Scores come from fixed code: a claim is only as strong as the weakest source it depends on, and background sources can only dent it. The browser and the server give identical results.
          </Item>
          <Item title="Never: follows instructions inside a paper">
            Paper text is treated as data. White, tiny or off-page text is flagged on the paper&apos;s foundation and never changes a score.
          </Item>
        </ul>
      </section>

      <section className="mt-12" aria-labelledby="limits">
        <h2 id="limits" className={H2}>Known limits</h2>
        <ul className={RULED}>
          <Item title="Abstracts only">Grading uses the abstract, never the full text. A source whose abstract is behind a paywall comes out &quot;can&apos;t verify&quot;.</Item>
          <Item title="Can't verify is left out, not counted against anyone">
            Those links are shown hatched grey and excluded from the score, so missing evidence never props a block up or knocks it down.
          </Item>
          <Item title="Only as good as the registries">Retractions Topple can see are the ones the registries record. A problem nobody has recorded won&apos;t show up.</Item>
          <Item title="Public limits">PDFs up to 20 MB and 300 pages, 60 references per paper, 3 new papers per visitor per hour, and a daily cap on Claude spend. Links beyond the limits are left ungraded and shown as can&apos;t verify.</Item>
          <Item title="Your papers are kept for 7 days">Uploaded files and results are deleted after a week. The demo paper is kept.</Item>
        </ul>
      </section>

      <section className="mt-12" aria-labelledby="protect">
        <h2 id="protect" className={H2}>Protections</h2>
        <ul className={RULED}>
          <Item title="PDFs are parsed in a sandbox">Each PDF is read in a separate process with memory and time limits. A hostile file fails its own check and nothing else.</Item>
          <Item title="Your own API key stays with you">If you use your own Anthropic or Gemini key in Settings, it stays in your browser, is sent with each check over HTTPS and is never saved on our server.</Item>
          <Item title="Every change is logged">Pulls and overrides are what-ifs. The paper is unchanged, and the report lists each change, who made it and why.</Item>
        </ul>
      </section>

      <section className="mt-12" aria-labelledby="report">
        <h2 id="report" className={H2}>The report</h2>
        <p className="m-0 text-muted">
          Each checked paper has a Markdown report you can download. It lists the conclusions that fell, then the sources with problems and the quote behind each verdict, then every override.
        </p>
      </section>

      {summary && (
        <section className="mt-12" aria-labelledby="eval">
          <h2 id="eval" className={H2}>Measured results</h2>
          <p className="m-0 mb-4 text-muted">Run on {summary.date}. These measure the reference and retraction checks only.</p>
          <div className="overflow-x-auto">
            <table className="w-full border-collapse text-left text-sm">
              <thead>
                <tr className="border-0 border-b border-solid border-line text-muted">
                  <th className="py-2 pr-4 font-semibold">Measure</th>
                  <th className="py-2 pr-4 font-semibold">Result</th>
                  <th className="py-2 font-semibold">How it was measured</th>
                </tr>
              </thead>
              <tbody>
                {summary.measures.map((m) => (
                  <tr key={m.id} className="border-0 border-b border-solid border-line align-top">
                    <td className="py-3 pr-4 font-medium">{m.label}</td>
                    <td className="whitespace-nowrap py-3 pr-4 font-bold tabular-nums">
                      {m.numerator} of {m.denominator} ({percent(m.numerator, m.denominator)})
                      {m.strict && (
                        <span className="block text-xs font-normal text-muted">
                          strict: {m.strict.numerator} of {m.strict.denominator}
                        </span>
                      )}
                    </td>
                    <td className="py-3 text-muted">{m.how}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          {summary.limits.length > 0 && (
            <ul className="mt-4 flex list-disc flex-col gap-1 pl-5 text-sm text-muted">
              {summary.limits.map((l) => (
                <li key={l}>{l}</li>
              ))}
            </ul>
          )}
        </section>
      )}
      </div>
    </main>
  );
}

export default function TrustPage() {
  return <TrustView summary={loadEvalSummary()} />;
}
