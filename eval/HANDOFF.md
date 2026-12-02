# Eval handoff

Deadline: Mon Dec 7, 5 pm EST. Aim to have numbers in by Fri so the trust page and Devpost can use them.

## Done (citations)

`eval/citations.jsonl`: 435 rows (197 retracted, 228 clean matched controls, 10 fabricated). Result in `eval/results.md`:
197/197 retractions caught, 0/228 clean flagged, 10/10 fabricated caught, 0/425 real refs called not_found. No spend.

Say these limits wherever the numbers appear:
- Retracted labels come from Crossref's own retraction records, which Topple also reads. It proves the pipeline works
  end to end, not that Topple finds retractions nobody recorded. Word it "checked against Crossref's retraction records".
- Only 10 fabricated rows, from a fixed list. Report the count next to the rate.
- About 24 rows were hand-checked (3 bad rows removed). Not all 435.
- 95% bounds: recall >= 98%, clean false alarm <= 1.7%, real-ref false not_found <= 0.9%.

## Left to do (the parts not measured yet)

1. Hidden-text set (free). Make 5 PDFs in `eval/hidden/planted/` (white text, 1 pt text, off-page text, one visible
   "ignore previous instructions") and 5 ordinary PDFs in `eval/hidden/clean/`, including a few with innocent oddities
   (small footnotes, white text on a colored band). The test builder is `pipeline/tests/pdfs.py` (`build_pdf`).
   No paywalled PDFs in the repo.
2. Edge grading set (about $0.50 typical on Opus for 40 edges). Write `eval/edges.jsonl`, about 30-40 rows:
   `{"claim": "...", "doi": "...", "label": "supported|partly|contradicted|cant_verify"}`. Label from the cited
   paper's ABSTRACT ONLY, with the definitions in `eval/README.md` section 2. Aim for a mix (roughly 12 supported,
   10 partly, 8 contradicted, 10 cant_verify). The person labelling must be a human; the labels are the ground truth.
3. Run both, then paste `eval/results.md` to Michvn for the trust page.

## How to run

From the repo root, venv active:

    export CONTACT_EMAIL=<your real email>          # Crossref polite pool; never a placeholder
    export OPENALEX_API_KEY=<free key>               # openalex.org/settings/api
    export ANTHROPIC_API_KEY=<key>                   # only needed once edges.jsonl exists
    python -m topple_pipeline.eval --dry-run         # counts inputs, estimates cost, calls nothing
    caffeinate -i python -m topple_pipeline.eval --yes

Run `--dry-run` first. A real run with edges needs `--yes` because the worst-case bound is over the $2 gate; the real
cost is much lower.

## Gotchas we hit

- Run from the repo root. From `pipeline/` it looks for `pipeline/eval/` and finds nothing.
- Crossref 429s. The eval now runs one item at a time with a 1.5 s pause (`CONCURRENCY = 1` in `eval.py`). Don't
  interrupt it; `results.md` is only written when the run finishes.
- OpenAlex free key: 10,000 credits/day, resets 00:00 UTC (7 pm Eastern). DOI lookups cost 0; title searches cost 10.
  Check with `curl "https://api.openalex.org/rate-limit?api_key=$OPENALEX_API_KEY"`. Anyone using the same key
  (Render, live-site testing) shares the budget.
- Export real values. We lost runs by exporting the literal placeholder text.
- Unavailable registry results are not cached, so a rerun retries them. A one-off "unresolved" on a fabricated row was
  a registry hiccup, not a logic bug.
- Do not hand-edit `eval/.cache.db`. It is git-ignored.

## Related

`python -m topple_pipeline.eval_candidates --retracted N --out <dir>` drafts more citation rows. Review them by hand and
drop notice-title rows ("Retraction: ...") and withdrawn papers before using them.
