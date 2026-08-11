# VERITAS — demo site

Static page plus four serverless functions. Fabricates nothing: the pre-exported
numbers come from the real engine via `python tools/export_web_data.py` (which
writes **both** `data.json` and `data.js` from one payload, and measures the test
and theorem counts rather than hardcoding them), and the playground calls the
engine live.

## Deploy

Deploy from the **repository root**, not from this directory — the functions in
`/api` import the `veritas` package, and root `vercel.json` wires both together:

    npx vercel            # preview
    npx vercel --prod     # production

Or import the repo at vercel.com/new. No build step and no framework: the page
is served statically and the Python functions install the package itself
(`requirements.txt` is `.`). The deterministic plane has zero third-party
dependencies, so the function bundle is small and cold starts are fast.

## Environment variables

All optional. With none set, the deterministic N=3 fleet runs at full strength.

| Variable | Effect |
|---|---|
| `OPENAI_API_KEY` | Adds the OpenAI formalizer to the fleet as one untrusted voter |
| `ANTHROPIC_API_KEY` | Adds the Anthropic formalizer on the same terms |

Neither can produce a verdict. They propose candidate *readings*; the
deterministic core adjudicates, and anything they touch is capped at
`UNTRUSTED`.

## Local preview

Static only (the playground will report `static` mode and print the offline
command instead of inventing a verdict):

    cd web && python -m http.server 8000

With the API live, use the Vercel CLI from the repository root:

    npx vercel dev

## Refreshing the data

    python tools/export_web_data.py

`tests/test_web_data_is_honest.py` fails the build if `data.js` and `data.json`
drift, if the exported theorem count disagrees with `docs/THEOREMS.md`, if a
documented theorem has no test pinning it, or if the page cites a CLI command
that does not exist.
