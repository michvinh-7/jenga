# Topple eval results

- Date: 2026-12-02 02:58 UTC
- Model (edge grading): claude-opus-5-5
- Inputs: 0 edges, 61 citations, 0 planted PDFs, 0 clean PDFs
- Spend (USD): $0.0000 (metered this run; cached items cost nothing)
- Tool version: topple_pipeline 0.1.0 (eval format 1)
- Edge labels were judged against the cited abstract only, which is all the pipeline sees.
- Items are scored as a user would see them, outage-dependent ones included; only unexpected crashes are 'errors', and a headline figure shows a 'strict' value (errors and outage-dependent items as misses) beside it when there are any.

Skipped inputs:
- edges: eval/edges.jsonl not found, skipped
- hidden/planted: eval/hidden/planted not found, skipped
- hidden/clean: eval/hidden/clean not found, skipped


## Citations (resolve + retraction notices)

61 items: 61 evaluated, 0 errored

- Retraction recall: 23/23 = 100.0%
- Clean-flagged-retracted rate: 0/28 = 0.0% (labelled ok but predicted retracted)
- Clean flagged corrected/concern: 0/28 = 0.0% (labelled ok but predicted corrected or concern)
- Fabrication catch rate: 9/10 = 90.0% (strict: 9/10 = 90.0%) (labelled fabricated and resolve says not_found)
- False not_found rate on real references: 0/51 = 0.0% (labelled ok or retracted but resolve says not_found)
- Unresolved rate (labelled retracted): 0/23 = 0.0%
- Unresolved rate (labelled ok): 0/28 = 0.0%
- Unresolved rate (labelled fabricated): 1/10 = 10.0% (strict: 1/10 = 10.0%)
- Notice check unavailable: 0 (scored as shown to users, i.e. ok; these are not cached, so rerun to retry)

### Failures

- `10.1016/j.envint.2020.108377x` label fabricated, resolve unresolved, predicted unresolved (fabrication not caught; unresolved): Brandt K, Oyelaran F. Microplastic burden and gut barrier permeability in urban cohorts. Environ Int 2020.

### Outage-dependent items

Items whose result depended on a registry or Claude outage, listed whether or not they matched their label. The strict figures treat them as the worst case (lower success rates, higher failure rates); rerun until none remain (unavailable results are not cached), or report them.

Count: 1

- `10.1016/j.envint.2020.108377x` label fabricated, resolve unresolved, predicted unresolved, cause: registry unresolved: Brandt K, Oyelaran F. Microplastic burden and gut barrier permeability in urban cohorts. Environ Int 2020.
