const tab =
  "inline-flex min-h-11 items-center rounded-lg border border-solid px-4 text-sm font-medium no-underline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent";

/** Two links styled as tabs: the sample tower (selected) and the upload section further down. */
export default function ExampleTabs() {
  return (
    <nav aria-label="Example papers" className="flex flex-wrap gap-2">
      <a href="#demo" aria-current="true" className={`${tab} border-ink bg-ink text-ground`}>
        Sample tower
      </a>
      <a href="#check" className={`${tab} border-line bg-transparent text-muted hover:border-accent hover:text-ink`}>
        Your paper
      </a>
    </nav>
  );
}
