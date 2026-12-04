const tab =
  "inline-flex min-h-11 items-center rounded-t-lg border border-b-0 border-solid px-4 text-sm font-semibold no-underline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent";

/** Two links styled as tabs: the example paper (selected) and the upload section further down. */
export default function ExampleTabs() {
  return (
    <nav aria-label="Example papers" className="flex flex-wrap gap-1">
      <a href="#demo" aria-current="true" className={`${tab} border-line bg-stage text-ink`}>
        Example paper
      </a>
      <a href="#check" className={`${tab} border-transparent bg-transparent text-muted hover:border-line hover:text-ink`}>
        Your paper
      </a>
    </nav>
  );
}
