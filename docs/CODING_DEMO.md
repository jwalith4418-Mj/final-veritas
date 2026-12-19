# A three-minute evidence demo

1. Open the delivered `patch-review/index.html` offline. The featured
   humanize Super run shows a real upstream rounding bug and its baseline failure.
2. Inspect the actual Nemotron candidate diff. Expand the candidate's check logs
   and compare the failure-to-pass transition. Open the Model tab to see the
   served NVIDIA model, request IDs, usage and explanation.
3. Choose an initial failed humanize run. Its patch is rejected by the
   custom-precision preservation case. Show that the failure remains visible.
4. Inspect the successful Super boltons and humanize results. Their patches also
   passed 82 upstream module tests in the additional validation artifact. Open
   Evaluation to compare all nine protocols and inspect the still-unresolved dotenv
   runs. Point out the fixed multiple-edit restriction and the expanded whitespace and quote
   preservation matrix. Never imply that a
   selected historical sample establishes performance on unseen issues.
5. Write a local review note. Mark reviewed or request changes, then download the
   chosen patch. These actions never apply source changes or alter check status.

The offline review and saved-candidate replay use no inference API. The recorded
live runs used verified free trial/promotional credits, with no paid top-up.
For a fresh live demonstration, set the API key privately, prepare the Docker
image, and run the benchmark command in `CODING_EVALUATION.md` against a new output
directory. Runtime cost and duration depend on Nemotron output. Preserve failures
as well as successful runs; the offline viewer faithfully presents either.
