# rag-pipeline

A retrieval-augmented generation system built **from scratch** — no LangChain,
no LlamaIndex, no vector database — targeting **structured API documentation**
(Klaviyo/HubSpot OpenAPI specs and hand-authored behavioral skill guides)
rather than prose. The point isn't just "RAG that works," it's a from-scratch
implementation of every stage — chunking, embedding, retrieval, and prompt
assembly — using only Python, NumPy, and direct Gemini API calls, so every
design decision is visible and attributable to project code, not a framework
default.

The core problem this targets: naive fixed-size text splitters sever a JSON
schema's `requestBody`/`responses`/`parameters` from the HTTP method and path
that give them meaning — exactly the wrong failure mode for reference
documentation. This project's custom parser chunks OpenAPI specs at the
operation level (path + method, bundled together) and Markdown at heading
boundaries, so structurally related content stays together. New to how RAG
works? Start with [`notes/rag-primer.md`](notes/rag-primer.md) — a
no-background-required explainer grounded in this project's real numbers
throughout. For the engineering process as it actually happened, including a
real mid-project chunking bug and its fix, see
[`notes/build-log.md`](notes/build-log.md).

## Architecture

```
corpus/klaviyo-openapi/*.json  --+
corpus/skills/*.md              -+--> phase_1_parser.py
                                                     |
                                     Chunk = {
                                       id, source_file, format ("openapi"|"markdown"),
                                       parent_context, text
                                     }
                                                     |
                                                     v
                                          phase_2_embed.py
                              (gemini-embedding-001, one call per chunk)
                                     |                                |
                                     v                                v
                           data/vectors.npy                 data/metadata.jsonl
                        (N x 3072 float32 matrix,          (N lines, row i <-> chunk i:
                         row order = insertion order)       id, source_file, format,
                                                             parent_context, text)
                                                     |
                                                     v
                                          phase_3_search.py
                            (embed query -> cosine similarity vs. matrix -> top-K rows)
                                                     |
                                                     v
                                          phase_4_app.py
                          (assemble prompt with retrieved context -> gemini-2.5-flash)
```

One wrinkle not obvious from the diagram: Klaviyo's OpenAPI spec expresses its
request/response schemas as `{"$ref": "#/components/schemas/Name"}` pointers
rather than inlining them. A bare, unresolved `$ref` isn't a self-contained
chunk — it's a pointer to one, which defeats the point of operation-level
chunking. `phase_1_parser.py` recursively resolves these `$ref`s and inlines
the resolved schema directly into each operation's chunk, bounded by a 4-hop
depth limit (with a cycle guard) and a 6,000-character truncation cap as a
last-resort backstop against schemas that are shallow but very wide — both
bounds were discovered necessary against the real corpus, not designed in from
the start. The full story, including the bug this was found and fixed under,
is in [`notes/build-log.md`](notes/build-log.md) and
[`notes/pipeline-notes.md`](notes/pipeline-notes.md).

## Quickstart

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt

cp .env.example .env
# edit .env and set GEMINI_API_KEY=<your key from https://aistudio.google.com/apikey>

python -m src.phase_2_embed   # parses corpus/, embeds every chunk, writes
                               # data/vectors.npy + data/metadata.jsonl
python -m src.phase_4_app     # interactive terminal Q&A loop
```

You can also query the vector store directly, without the generation step:

```bash
python -m src.phase_3_search "your question here"
```

## Testing

```bash
pytest tests/ -v
```

15 tests — 12 covering `phase_1_parser.py` (operation bundling, `$ref`
resolution, cycle/depth-limit guards, truncation ordering, markdown
parent-context stitching, unique chunk IDs) and 3 covering
`phase_3_search.py`'s cosine similarity math — all pure logic against
hand-built fixtures. No network access or `GEMINI_API_KEY` required; a fresh
clone can run the full suite with zero credentials.

## Results

On the real corpus — 4 Klaviyo OpenAPI specs plus 8 Klaviyo/HubSpot skill
guides, parsing to 124 chunks (61 OpenAPI + 63 Markdown), embedded at 3,072
dimensions with `gemini-embedding-001` — the pipeline was verified against two
milestones: a **Context Fragmentation Test** (does the retrieved chunk contain
an endpoint's full nested schema, or just a bare `$ref`?) and a **Direct
Comparison** against ungrounded Gemini. Both passed: the RAG-augmented answer
correctly cited the real JSON:API-style envelope (`data` → `type`/
`attributes`) for Klaviyo's create-profile payload, while the unaugmented
model fabricated a plausible but entirely fictional "social profile" schema
with no relationship to the real API. Full methodology, numbers, and complete
transcripts: [`notes/pipeline-notes.md`](notes/pipeline-notes.md).

## Read more

- [`notes/rag-primer.md`](notes/rag-primer.md) — a "200-level" explainer of
  how RAG works (chunking, embeddings, cosine similarity, retrieval, prompt
  assembly), with an "In this project" box for each concept tying it to a
  specific number or decision from this repo.
- [`notes/build-log.md`](notes/build-log.md) — the chronological build
  record: what was built, in what order, including the real chunking bug and
  its fix.
- [`notes/pipeline-notes.md`](notes/pipeline-notes.md) — a rigorous technical
  report on methodology, the two verification milestones, and limitations.

## License

MIT — see [`LICENSE`](LICENSE).
