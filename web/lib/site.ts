/** Site-wide copy in one place, so a rename or a new link is a one-line change. */
export const WORDMARK = "Topple";
export const TAGLINE =
  "Topple turns a paper's citations into a tower and shows which sources are really holding it up. Pull one out and watch what falls.";
/** The hero's "Watch the demo" button renders only when this is non-empty. */
export const DEMO_VIDEO_URL = "";

/** Topple Live (the Chrome extension) and the pitch deck: who built them and where the files are. */
export const LIVE_CREDIT = { name: "Kishan Rishik Kota", what: "built Topple Live, the Chrome extension, and the pitch deck" };
export const LIVE_DECK_URL = "/live/topple-pitch.pdf";
export const REPO_URL = "https://github.com/michvinh-7/topple";

/** Credit and context for the real paper behind public/papers/demo.json. Update both together. */
export const DEMO_PAPER = {
  url: "https://doi.org/10.1186/s12967-023-04582-w",
  credit: "Zhou et al., J Transl Med 2023",
  license: { name: "CC BY 4.0", url: "https://creativecommons.org/licenses/by/4.0/" },
  note: "It relies on data from a study that was retracted after this paper was published.",
  checked: "Checked 3 Dec 2026 with Claude Sonnet 5.5, mostly from abstracts.",
};
