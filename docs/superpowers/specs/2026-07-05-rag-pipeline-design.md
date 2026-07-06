# Design: "Living API" RAG From Scratch (rag-pipeline)

**Date:** 2026-07-05
**Status:** Approved
**Portfolio repo:** https://github.com/ericthebigsal/rag-pipeline.git

## Overview

A no-framework, syntax-aware Retrieval-Augmented Generation system built from
scratch (custom chunking, Gemini embeddings, NumPy cosine similarity, terminal
Q&A loop) targeting Klaviyo/HubSpot API documentation. Builds on
`/Users/ericsalerno/Documents/RAG-project/project-brief.md`, which defines the
four implementation phases and the two verification milestones. This design
covers the decisions the brief leaves open: repo structure, source corpus
handling, chunk schema, error handling, testing, documentation, and git setup.

Source material is reused from a prior project,
`/Users/ericsalerno/Documents/agentic-example` (an AI-assisted Martech
integration builder), which contains an enriched Klaviyo OpenAPI spec and
hand-authored behavioral "skill" markdown files for both Klaviyo and HubSpot —
exactly the kind of structurally-sensitive content the brief's chunking trap
is about. Note: `agentic-example` has no equivalent HubSpot OpenAPI JSON spec,
only Klaviyo's; see Data Flow & Chunk Schema for how the corpus handles this
asymmetry.

## Repo Structure

```
rag-pipeline/
├── README.md
├── LICENSE                   # MIT, matching nanogpt-scifi
├── requirements.txt
├── .env.example               # GEMINI_API_KEY=
├── .gitignore                 # .venv, __pycache__, .env, data/*.npy, data/*.jsonl
├── project-brief.md
├── corpus/                    # one-time static copy, not a live sync script
│   ├── klaviyo-openapi/       # enriched OpenAPI JSON, copied from agentic-example
│   │                          #   (no equivalent HubSpot OpenAPI JSON exists there)
│   └── skills/                # klaviyo-api.md, hubspot-api.md, manage-*.md (6 files)
├── src/
│   ├── phase_1_parser.py      # structural chunking (JSON + Markdown)
│   ├── phase_2_embed.py       # Gemini embeddings -> vectors.npy + metadata.jsonl
│   ├── phase_3_search.py      # cosine similarity search
│   └── phase_4_app.py         # terminal Q&A loop
├── data/                       # generated artifacts, gitignored
│   ├── vectors.npy
│   └── metadata.jsonl
├── notes/                       # course-notes companion docs (see below)
│   ├── rag-primer.md
│   ├── build-log.md
│   └── pipeline-notes.md
└── tests/
    ├── test_parser.py
    └── test_search.py
```

**Decisions:**
- The corpus is copied into the repo once (Klaviyo's OpenAPI spec, plus all
  skill markdown files for both Klaviyo and HubSpot) so the portfolio repo is
  fully self-contained and doesn't depend on `agentic-example` existing
  alongside it.
- Generated vectors/metadata are gitignored and regenerable via
  `phase_2_embed.py`; the README documents the one-command regen step.
- The flat `src/` layout matches the brief's phase file names exactly, so the
  brief's phase diagram maps 1:1 onto the repo.

## Data Flow & Chunk Schema

```
corpus/klaviyo-openapi/*.json  --+
corpus/skills/*.md              -+--> phase_1_parser.py
                                                     |
                                     Chunk = {
                                       id: str,
                                       source_file: str,
                                       format: "openapi" | "markdown",
                                       parent_context: str | None,
                                       text: str,
                                     }
                                                     |
                                                     v
                                          phase_2_embed.py
                              (gemini-embedding-001, one call per chunk)
                                     |                                |
                                     v                                v
                           data/vectors.npy                 data/metadata.jsonl
                        (N x dim float32 matrix,            (N lines, row i <-> chunk i:
                         row order = insertion order)        id, source_file, format,
                                                              parent_context, text)
                                                     |
                                                     v
                                          phase_3_search.py
                            (embed query -> cosine sim vs. matrix -> top-K rows)
                                                     |
                                                     v
                                          phase_4_app.py
                          (assemble prompt per brief's template -> gemini-2.5-flash)
```

### Chunking strategy: operation/section-level with parent-context stitching

This is the core design decision the brief's "trap" section is about. Chosen
over pure header/path-level chunking (every `##`/`###` or every JSON path as
its own chunk) because that simpler approach risks separating a nested
property from its parent endpoint or section — exactly the failure mode the
brief's Context Fragmentation Test is designed to catch.

- **OpenAPI**: one chunk per operation (`path` + `method`), bundling summary,
  description, request body schema, responses, and parameters together into a
  single self-contained block. Klaviyo's spec references request/response
  schemas indirectly via `{"$ref": "#/components/schemas/Name"}` rather than
  inlining them — discovered during Task 6's milestone verification to be a
  real fragmentation bug: a bare, unresolved `$ref` is not a self-contained
  block, it's a pointer to one, which defeats the point of this chunking
  strategy. `parse_openapi` resolves `$ref` pointers against
  `components/schemas` in the same file and inlines the resolved definition
  directly into the operation's chunk, rather than emitting separate chunks
  per schema — this keeps chunks self-contained without exploding chunk
  count (Klaviyo's `components/schemas` sections run into the hundreds of
  entries, most unrelated to any single operation). Resolution is bounded two
  ways so it can't run away on pathological input: a cycle guard (`seen`)
  refuses to revisit a schema name already in the current resolution path,
  and a hop-count `max_depth` (default 4) stops following otherwise-acyclic
  but very long `$ref` chains once 4 hops deep, leaving the schema at that
  boundary as a bare unresolved `$ref` rather than expanding forever.
  - **Serialization and truncation order**: the chunk's `text` is the block
    serialized as *compact* JSON (`json.dumps(block)`, no `indent`) rather
    than pretty-printed — this text is only ever consumed as embedding input
    and prompt-assembly context, never displayed or re-parsed for human
    readability, and pretty-printing was found to inflate size roughly 6.6x
    for deeply-nested resolved schemas with no benefit. The block's keys are
    ordered `summary, description, requestBody, responses, parameters` — i.e.
    request/response body schemas are serialized *before* parameters. This
    ordering matters because of `MAX_CHUNK_CHARS` (6000), a last-resort
    length cap applied to the serialized text as a backstop against schemas
    that are shallow but very wide (e.g. a large parameter list full of
    enum-bearing sparse-fieldset schemas, or a `oneOf` with many substantial
    variants) and so blow past what the depth limit alone protects against.
    When a chunk's JSON exceeds the cap, it is hard-truncated at
    `MAX_CHUNK_CHARS` characters with a trailing
    `... [truncated: schema too large to fully inline, N total characters]`
    marker — and because `requestBody`/`responses` serialize first, it's the
    (usually less important, more verbose) parameter details that get cut
    off, not the request/response payload schema that answers "what does
    this endpoint's payload look like" questions. On the real corpus this
    still triggers for a few `profiles.json` operations (e.g.
    `POST /api/profiles`, whose resolved payload schema alone is close to
    12,000 characters), but the truncated text still contains the full,
    un-truncated `requestBody` — including its `required` arrays — because
    that content is serialized well before the 6000-character cutoff.
- **Markdown**: chunk at `##` boundaries. If a `##` section is large enough to
  need `###` splitting, each `###` sub-chunk carries its parent `##` heading
  text forward via `parent_context`.
- `parent_context` (`"{METHOD} {path}"` for OpenAPI, nearest `##` heading text
  for markdown) is prepended to `text` at prompt-assembly time in
  `phase_4_app.py`, not baked into the embedded text — so the embedding stays
  focused on the chunk's own content while retrieval still surfaces the full
  structural context.
- Row alignment between `vectors.npy` and `metadata.jsonl` is by insertion
  order only, per the brief's requirement that line indices match matrix rows.
- `phase_1_parser.py` has no API calls and is fully unit-testable.

## Config & Error Handling

Scope is a small batch of one-shot scripts, not a long-running service, so
error handling stays deliberately thin:

- **API key**: `GEMINI_API_KEY` read from the environment at the start of
  `phase_2_embed.py`, `phase_3_search.py`, and `phase_4_app.py`. Missing key
  fails fast with a clear message before any embedding calls — no fallback.
- **Embedding call failures** (transient network, non-rate-limit errors): the
  exception surfaces with the failing chunk's `id`/`source_file` in the
  message. No retry/backoff machinery.
- **Rate limiting (429) — narrow exception, discovered during implementation**:
  the free-tier `gemini-embedding-001` quota rejects requests after roughly
  ~28-30 calls in quick succession, unrelated to chunk size. `embed_chunks`
  retries a 429 response with a short exponential backoff (fixed small number
  of attempts, honoring a `Retry-After` hint if present) before giving up and
  raising with the failing chunk's `id`. This is the only retry/backoff logic
  in the codebase — it exists solely to survive the free-tier burst limit, not
  as general-purpose resilience.
- **Empty/missing corpus files**: `phase_1_parser.py` raises immediately if
  `corpus/` is empty or a referenced file is missing.
- **Query before embeddings exist**: running `phase_3_search.py` or
  `phase_4_app.py` before `phase_2_embed.py` produces a clear "run the embed
  step first" error rather than a shape-mismatch stack trace.

## Testing Plan

- `tests/test_parser.py` — pure logic, no API calls: OpenAPI operations stay
  bundled (path+method+params+body together), markdown `###` chunks carry the
  correct parent `##` heading, chunk IDs are unique, no chunk is empty.
- `tests/test_search.py` — cosine similarity math against small hand-built
  matrices with known expected rankings. No embedding calls needed.
- `phase_2_embed.py` and `phase_4_app.py` are thin API-calling glue and are
  not unit tested; they're covered by the brief's manual verification
  milestones instead:
  1. **Context Fragmentation Test** — ask the nested-properties question via
     `phase_4_app.py`; confirm the retrieved chunk includes both the endpoint
     and the full nested schema.
  2. **Direct Comparison** — run the same question once against plain Gemini
     (no context) and once through the RAG pipeline; both transcripts are
     saved into `notes/pipeline-notes.md` as documented evidence.
- The `pytest` suite requires no network access or API key, so a reviewer
  cloning the repo can run tests with zero credentials.

## Documentation: `notes/` Companion Docs

Mirrors the three-document pattern used in the `llm-learning/nanogpt-scifi`
portfolio project (`notes/llm-primer.md`, `notes/build-log.md`,
`notes/pipeline-notes.md`), adapted to RAG concepts:

| Document | Audience | Content |
|---|---|---|
| `rag-primer.md` | Anyone curious how RAG works, no ML background assumed | "200-level" concept modules — what is RAG, chunking, embeddings, cosine similarity, retrieval, prompt assembly — each with an "In this project" box tying the concept to a specific choice/number from this repo |
| `build-log.md` | Engineers/reviewers interested in process | Chronological account of what was built, in what order, including bugs and dead ends |
| `pipeline-notes.md` | Technical reviewers | Rigorous technical report: methodology and results for the Context Fragmentation Test and Direct Comparison milestones |

## Git / Portfolio Setup

- The GitHub repo `ericthebigsal/rag-pipeline` already exists (empty).
  Locally: `git init`, `git remote add origin
  https://github.com/ericthebigsal/rag-pipeline.git`, first commit contains
  the full scaffold plus this design doc, then push.
- `README.md` at repo root: project pitch (from `project-brief.md`'s
  overview), the architecture diagram from the Data Flow section above, a
  quickstart (venv -> pip install -> set env var -> run phases in order), and
  links to the three `notes/` docs — same cross-linking pattern as
  `nanogpt-scifi`'s README.
- `.gitignore`: `.venv/`, `__pycache__/`, `.env`, `data/*.npy`,
  `data/*.jsonl`.
- `LICENSE`: MIT, matching `nanogpt-scifi`.

## Out of Scope

- Retry/backoff, structured logging, or other production-service hardening —
  this is a batch of one-shot scripts, not a deployed service.
- A live sync mechanism between `agentic-example` and this repo's `corpus/` —
  the copy is one-time and static.
- CI pipeline — not requested; can be added later without affecting this
  design.
