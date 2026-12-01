# Topple Live samples

Sample paragraphs for `POST /claims/check` (the browser extension's endpoint), written the way a chatbot answers: claims with no citation, author-year citations with no title or DOI, a made-up DOI, a mixed literature. Run them against a server:

```sh
topple serve                                  # in one terminal (needs ANTHROPIC_API_KEY)
python -m topple_pipeline.live_eval           # in another; prints time, cost and verdicts per claim
python -m topple_pipeline.live_eval --only fake-doi
python -m topple_pipeline.live_eval --api https://<deployed server>
```

Each check spends real Claude money (a few cents; the server caps one check at $0.50). Set `TOPPLE_KEY` (and `TOPPLE_PROVIDER`, default `anthropic`) to use your own key.

## Expectations

A sample can say what verdict a claim should get, by a piece of its text:

```json
"expect": { "Mindfulness meditation reduces": "unsupported" }
```

Verdicts: `supported`, `shaky`, `unsupported`, `unverified`. The report marks each as met or missed and counts them at the end. Only `fake-doi` has one so far, because it is the only case with a certain answer (a DOI no registry knows must sink the claim). Add the others after reading real results and checking the quoted abstracts yourself, never from memory.

## Demo result for the extension

`--save-sample extension/static/sample.json --only ai-tutoring` saves a real result as the extension's "Try a sample", replacing the illustrative one. Rebuild the extension afterwards.
