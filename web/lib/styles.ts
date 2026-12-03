/** Shared page typography, so every page has the same titles, sections and rules. */
export const PAGE = "mx-auto box-border w-full max-w-[1200px] px-4 sm:px-8";
export const PAGE_TITLE = "text-balance mb-3 mt-8 text-[clamp(28px,4vw,42px)] font-bold leading-[1.08] tracking-[-0.015em]";
/** A checked paper's own title: smaller than PAGE_TITLE, because titles run long. */
export const PAPER_HEADING = "text-balance mb-2 mt-8 max-w-[30em] text-[clamp(22px,2.6vw,30px)] font-bold leading-[1.2] tracking-[-0.01em]";
export const SECTION_TITLE = "m-0 text-2xl font-bold leading-tight";
export const LEDE = "m-0 max-w-[34em] font-serif text-[19px] leading-[1.55] text-muted max-sm:text-[17px]";
/** A heading column beside its content from `md` up. */
export const SPLIT = "grid gap-x-6 gap-y-4 md:grid-cols-[240px_minmax(0,1fr)]";
/** A list separated by rules instead of boxed cards. */
export const RULED = "m-0 list-none border-0 border-b border-solid border-line p-0";
export const RULED_ITEM = "border-0 border-t border-solid border-line py-4";
