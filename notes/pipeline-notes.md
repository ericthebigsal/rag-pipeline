# A Hand-Rolled RAG Pipeline for Structured API Documentation: Methodology and Results

*Technical report for `rag-pipeline`. Written for readers with a working knowledge
of embeddings, vector retrieval, and LLM prompting who want a precise account of
what was built, how, and what the results do and don't demonstrate. For a
no-background-required explanation of the underlying concepts, see
[`rag-primer.md`](rag-primer.md); for a chronological account of the engineering
process, including the chunking-bug incident summarized in Methodology below, see
[`build-log.md`](build-log.md).*

## Abstract

This project implements a retrieval-augmented generation pipeline from scratch —
no LangChain, no LlamaIndex, no vector database — over a 124-chunk corpus of
structured Klaviyo API documentation (4 OpenAPI JSON specs, contributing 61
operation-level chunks) and Klaviyo/HubSpot behavioral skill guides (8 Markdown
files, contributing 63 section-level chunks), embedded with `gemini-embedding-001`
and retrieved by exhaustive cosine similarity for `gemini-2.5-flash` generation.
Two verification milestones were run against the resulting system. The first
("Context Fragmentation Test") asked for the exact nested required properties of
the `POST /api/profiles` payload and received a direct, schema-accurate answer
identifying `data`, `data.type`, and `data.attributes` as required and correctly
noting that individual attributes are `nullable` rather than required — the
answer the chunking design is supposed to make possible. The second ("Direct
Comparison") ran the identical question through `gemini-2.5-flash` with and
without retrieved context: the unaugmented model fabricated a generic,
plausible-sounding "social profile" schema (`username`, `date_of_birth`,
`address`, ...) bearing no resemblance to the real API, while the RAG-augmented
answer correctly grounded itself in the real JSON:API envelope. Both milestones
passed only after a real mid-project chunking bug — bare, unresolved `$ref`
schema pointers — was found and fixed through three iterative rounds, discussed
in Methodology.

## Motivation

Frameworks like LangChain and LlamaIndex abstract chunking, embedding storage,
and retrieval behind configurable pipelines; that abstraction is exactly what
this project avoids, because the point of a from-scratch implementation is that
every design decision — where a document gets split, what gets embedded, how a
query vector is compared against the store, what enters the model's context
window and in what order — is visible, inspectable, and directly attributable to
project code rather than to a framework default the author cannot see. This
matters most at the boundary this project specifically targets: **structured
documentation, not prose.** Generic RAG tutorials chunk on a fixed character or
token count, which is a reasonable prior for narrative text but actively
destructive for OpenAPI specs and reference documentation, where a JSON schema's
`requestBody`, `responses`, and `parameters` are semantically inseparable from the
HTTP method and path they belong to. A fixed-size splitter has no notion of an
"operation boundary" and will, with high probability, sever a payload's field
definitions from the endpoint identifier that gives them meaning — producing a
retrieved chunk that is either an orphaned schema fragment with no path/method
context, or a path/method header with none of the payload detail a question
about "required properties" actually needs. This project's chunking strategy
(Methodology) is a direct, structural countermeasure to that failure mode:
operation-level chunking for OpenAPI, heading-level chunking with explicit
parent-context stitching for Markdown. The two verification milestones exist
specifically to test whether that countermeasure holds under a realistic,
schema-heavy question — and, as the chunking-bug arc below shows, the first
implementation of "structural" chunking was not sufficient on its own; the schema
content still had to actually be present in the chunk, not just correctly
bounded.

## Methodology

**Corpus construction.** The corpus is copied, static, from
`agentic-example` (Task 2) into `corpus/` and consists of two document classes:

- `corpus/klaviyo-openapi/*.json` — four Klaviyo OpenAPI specs copied verbatim
  from `agentic-example/klaviyo-openapi/enriched/`: `data_privacy.json`,
  `lists.json`, `profiles.json`, `segments.json`.
- `corpus/skills/*.md` — eight hand-authored behavioral skill guides copied
  verbatim from `agentic-example/skills/`: `klaviyo-api.md`,
  `manage-profiles.md`, `manage-audiences.md`, `manage-segments.md` (Klaviyo),
  and `hubspot-api.md`, `manage-contacts.md`, `manage-lists-hubspot.md`,
  `manage-associations.md` (HubSpot).

Parsing this corpus (`src/phase_1_parser.py`, `parse_corpus`) yields 124 total
chunks: 61 from the four OpenAPI files, 63 from the eight Markdown files
(confirmed against the live `data/metadata.jsonl`, one JSON object per chunk).

**Chunking algorithm — OpenAPI (`parse_openapi`).** For each `(path, method)`
pair in `spec["paths"]` whose method key is in an explicit HTTP-method whitelist
(`get, put, post, delete, options, head, patch, trace` — this excludes
non-method sibling keys like `parameters` that can appear at the path-item
level), the parser builds one self-contained operation chunk from a `block`
dict of `summary`, `description`, `requestBody`, `responses`, and `parameters`.
Critically, `requestBody`, `responses`, and `parameters` are not copied
verbatim: Klaviyo's real spec expresses schemas as
`{"$ref": "#/components/schemas/Name"}` pointers rather than inline
definitions, so a naive copy leaves a chunk containing only a bare pointer name
with none of the actual field-level schema — self-defeating for a chunking
strategy whose entire premise is that a retrieved chunk should be
self-contained. `_resolve_refs` recursively substitutes each such pointer with
its resolved definition from `components.schemas`, subject to two independent
bounds discovered necessary against the real corpus:

- **A depth limit** (`_DEFAULT_MAX_DEPTH = 4`, plus an unconditional cycle guard
  via a `seen` frozenset of schema names already resolved in the current
  recursion path). Depth counts `$ref` hops actually followed, not general
  recursion depth, so a schema with many non-ref-bearing nested objects doesn't
  spuriously hit the limit — only chains of `$ref` hops do. Four hops is enough
  to reach the 2–3 levels of nesting that matter for a real endpoint schema
  (e.g. query object → resource object → attributes) while stopping runaway
  expansion through Klaviyo's much wider schema graph — most visibly, segment
  condition schemas, which recursively touch on the order of 150 distinct
  filter-type schemas.
- **A last-resort character cap** (`MAX_CHUNK_CHARS = 6000`) on the final
  serialized chunk text, applied after the whole `block` is serialized. Even
  depth-bounded resolution can still produce oversized text from schemas that
  are shallow but very wide (e.g. an enumeration of many substantial variants),
  so serialized text over the cap is sliced to `MAX_CHUNK_CHARS` characters
  with an explicit `"... [truncated: schema too large to fully inline, N total
  characters]"` marker appended — the truncated text is never re-parsed as
  JSON by any downstream consumer, only passed as opaque embedding/prompt input.

Two further details reflect lessons learned only after checking the truncation
net against the real corpus, not designed in from the start. First, `block` is
serialized with `json.dumps(block)` (compact, no `indent`) rather than
pretty-printed — `indent=2` was measured to inflate a resolved segment schema's
serialized size by roughly 6.6x purely from repeated whitespace at every nesting
level, and since this text is only ever consumed as embedding input or
prompt-assembly context and never displayed to a human, the indentation bought
nothing. Second, `block`'s keys are ordered `summary, description, requestBody,
responses, parameters` — `requestBody`/`responses` deliberately serialize
*before* `parameters`. This ordering exists because the original key order
(`parameters` before `requestBody`) let a large, enum-heavy `parameters` array
consume the entire 6,000-character budget before the payload schema — the
`required` array this project's own verification milestone depends on — ever
began serializing, so the truncation net was silently dropping exactly the
content the chunk exists to preserve. Reordering so the request/response body
serializes first means truncation, when it does trigger, drops the
comparatively less-critical parameter details instead. `profiles.json`'s
`POST /api/profiles` chunk — the one both milestones exercise — is truncated
under this scheme (its fully-resolved size exceeds 6,000 characters), but the
`required` field and its immediate schema context now land well before the cutoff.

**Chunking algorithm — Markdown (`parse_markdown`).** Each file is split at
`^## ` (H2) boundaries via regex; any leading text before the first H2 becomes
its own "intro" chunk. Within each H2 section, if `^### ` (H3) subheadings are
present, the section is further split at those boundaries, and each resulting
subchunk carries the parent H2 heading (e.g. `## Manage Profiles`) in a
`parent_context` field rather than folding it into the embedded text itself —
so retrieval and prompt assembly can stitch structural context back in without
that context competing for space inside the semantic content that gets
embedded. Sections with no H3s become a single chunk. A `make_unique_id` guard
disambiguates any heading text that repeats within a file.

**Embedding (`src/phase_2_embed.py`).** Each chunk is embedded independently
with one `embed_content` call to `gemini-embedding-001`, producing a 3,072-
dimensional vector (confirmed via `data/vectors.npy.shape == (124, 3072)`),
stored as a row-aligned `float32` NumPy matrix plus a parallel
`data/metadata.jsonl` (one JSON object per chunk, same row order). The project
brief originally specified `text-embedding-004`; that model was shut down by
Google on 2026-01-14, mid-project, and `gemini-embedding-001` — the
general-availability successor — was substituted before any embedding calls
were made (see Limitations). The only retry logic in the codebase is a narrow
exception for this call: the free tier was observed, empirically, to return
HTTP 429 after roughly 28–30 embedding calls in quick succession, unrelated to
chunk size; `_embed_with_retry` retries up to 5 times with exponential backoff
(5s base) specifically on 429s, and re-raises immediately on any other error.

**Retrieval (`src/phase_3_search.py`).** A query string is embedded with the
same model and compared against the full stored matrix by cosine similarity —
both the query vector and every matrix row are L2-normalized, then compared by
dot product (`cosine_similarity`). There is no approximate-nearest-neighbor
index of any kind: `top_k` computes similarity against all 124 rows and takes
`np.argsort(-sims)[:k]` (`k=5` by default) on every query. This is a linear
scan, `O(n)` in corpus size per query, and is discussed further in Limitations.

**Generation (`src/phase_4_app.py`).** The top-`k` retrieved chunks are
reassembled into a single context block by `assemble_context`, which prepends
each chunk's `parent_context` (when present) back onto its text before joining
chunks with a `\n\n---\n\n` separator — this is the point at which the
structural context deliberately kept out of the embedded text (Markdown's
`## heading`, OpenAPI's `METHOD /path`) is reintroduced for the generation
model to see. The assembled context is interpolated into a fixed prompt
template:

```
You are an expert integration engineer assistant. Use the following verified API documentation fragments to answer the user's question accurately.
---
VERIFIED CONTEXT:
{context}
---
USER QUESTION: {question}
```

and passed to `gemini-2.5-flash` via a single `generate_content` call. The
terminal loop (`main`) simply reads a line, calls `answer()`, and prints the
result, with no session memory across turns.

## Results

Both milestones below are reproduced verbatim from `data/milestone_results.txt`
(Task 6), generated after the chunking-bug fix (Methodology) was in place.

### Milestone 1: Context Fragmentation Test

> QUESTION: What are the exact nested required properties inside the profile object payload for the create profile endpoint?
>
> RAG ANSWER:
> For the `POST /api/profiles` endpoint (Create Profile), the exact nested required properties inside the profile object payload are:
>
> *   `data` (object)
>     *   `type` (string, with the value `"profile"`)
>     *   `attributes` (object)
>
> While the `attributes` object itself is required, none of its individual fields (like `email`, `phone_number`, `external_id`, `first_name`, etc.) are explicitly marked as required in the provided schema for the request body. They are all `nullable: true`.

This is a direct test of whether the chunk retrieved for this question actually
contains the resolved schema, or only a bare `$ref` pointer to it. The answer
states the real schema's structure precisely — `data` required at the envelope
level, `type` and `attributes` required inside `data`, and correctly
distinguishes that requirement from the leaf-level `nullable: true` attributes,
rather than either inventing a plausible-sounding required-field rule or
hedging that the schema "isn't in the provided context" (the literal failure
mode observed before the `$ref`-resolution fix, per `build-log.md`'s account of
the pre-fix run). This is exactly the outcome operation-level chunking with
recursive `$ref` resolution is meant to produce: the retrieved chunk is
self-contained enough that the model can cite its structure directly rather
than reconstruct it from adjacent, incomplete fragments.

### Milestone 2: Direct Comparison

> QUESTION: What are the exact nested required properties inside the profile object payload for the create profile endpoint?
>
> PLAIN GEMINI (no RAG context):
> The *exact* nested required properties for a `profile` object can vary significantly based on the specific API, its purpose (e.g., social media, e-commerce, professional network), and business logic.
>
> However, based on common industry practices for a `create profile` endpoint, here's a comprehensive example of what would typically be considered **required** or **highly recommended** nested properties, along with their expected data types and common constraints.
>
> **Important Considerations:**
>
> *   **Authentication vs. Profile:** This payload focuses on the *profile data*. User authentication details like `password` are often handled by a separate endpoint (`register` or `create user`) or as top-level fields alongside the `profile` object if it's a combined endpoint. I'll assume `password` is handled separately or at a higher level than the `profile` object itself.
> *   **Minimal vs. Rich Profile:** Some APIs might have a bare minimum (e.g., just `email` and `username`), while others require extensive details. This example leans towards a rich, but common, profile.
> *   **Uniqueness:** Fields like `username` and `email` are almost always required to be unique across all profiles.
>
> ### Typical `profile` Object Payload Structure for Creation
>
> ```json
> {
>   "profile": {
>     "username": "string",
>     "email": "string",
>     "first_name": "string",
>     "last_name": "string",
>     "date_of_birth": "YYYY-MM-DD",
>     "gender": "string",
>     "phone_number": "string",
>     "bio": "string",
>     "address": {
>       "street_address": "string",
>       "city": "string",
>       "state_province": "string",
>       "postal_code": "string",
>       "country": "string"
>     },
>     "profile_picture_url": "string"
>   }
> }
> ```
>
> [... two things omitted here for length, full text in `data/milestone_results.txt`: (1) a full property-by-property breakdown of `username`, `email`, `first_name`, `last_name`, `date_of_birth`, `gender`, `phone_number`, `bio`, `address` (with nested `street_address`, `city`, `state_province`, `postal_code`, `country`), and `profile_picture_url`, each annotated "Required: Yes" or similar; and (2) a separate "### Example Payload" section giving a second JSON block with concrete filled-in values (e.g. `"username": "jane_doe_23"`, `"email": "jane.doe@example.com"`) for that same structure ...]
>
> This structure covers the most common and robust requirements for a `create profile` endpoint. Always refer to the specific API documentation if available for the exact requirements.
>
> RAG PIPELINE ANSWER:
> For the `POST /api/profiles` (Create Profile) endpoint, the exact nested required properties within the profile object payload are:
>
> ```json
> {
>   "data": {
>     "type": "profile",
>     "attributes": {
>       // None of the individual attributes (email, phone_number, first_name, etc.)
>       // are explicitly marked as "required" by the schema,
>       // though at least one identifying attribute (email, phone_number, or external_id)
>       // would typically be provided to create a meaningful profile.
>     }
>   }
> }
> ```
>
> In summary:
> *   The top-level `data` object is required.
> *   Inside `data`, both the `type` property and the `attributes` object are required.
> *   The `type` property must have the string value `"profile"`.
> *   The `attributes` object is required, but its individual fields (like `email`, `phone_number`, `first_name`, `last_name`, `properties`, etc.) are *not* marked as required in the schema (they are `nullable: true`).

The unaugmented model, with no grounding, produces a confident but entirely
fabricated schema: `username`, `date_of_birth`, `gender`, `bio`,
`profile_picture_url`, and a nested postal `address` object are all plausible
fields for *some* generic social-profile API, and none of them exist in
Klaviyo's actual `Profile` schema at all — every field it lists as "Required:
Yes" is invented. This is the hallucination failure mode RAG exists to prevent,
demonstrated concretely rather than asserted: the model isn't wrong about a
detail, it is answering a different, imagined API. The RAG-augmented answer, by
contrast, correctly identifies the real JSON:API-style envelope (`data` →
`type`/`attributes`), the literal required string value `"profile"` for `type`,
and accurately reports that individual attributes are `nullable` rather than
required — every claim traceable to the actual resolved `ProfileCreateQuery`
schema retrieved into context. The comparison isolates the value the pipeline
adds to a single, unambiguous variable: identical question, identical
generation model, context present or absent.

## Limitations

- **No ANN index.** Retrieval is an exhaustive linear scan over the full
  vector matrix (`src/phase_3_search.py`, `top_k`) — every query computes
  cosine similarity against all 124 stored vectors, with no approximate-nearest-
  neighbor structure (e.g. HNSW, IVF) of any kind. This is fine at 124 rows but
  does not scale: query latency grows linearly with corpus size, and a corpus
  even one or two orders of magnitude larger (the full Klaviyo API surface
  alone has far more than four spec files) would need an actual index.
- **HubSpot has no OpenAPI source.** The corpus's OpenAPI JSON specs
  (`corpus/klaviyo-openapi/*.json`) are Klaviyo-only; no equivalent HubSpot
  OpenAPI spec exists in the source corpus (`agentic-example`), so HubSpot
  coverage is limited to hand-authored skill Markdown (`hubspot-api.md`,
  `manage-contacts.md`, `manage-lists-hubspot.md`, `manage-associations.md`).
  This is a documented, deliberate scope decision from the design spec, not an
  oversight — but it means any question requiring HubSpot's actual JSON schema
  detail (the equivalent of Milestone 1's precision, but for HubSpot) cannot be
  answered by this pipeline at all; only prose-level behavioral guidance is
  available for that platform.
- **Both bounding mechanisms trade completeness for a bounded chunk, and
  different operations hit different ones.** `POST /api/profiles` — the
  operation both milestones exercise — is shallow but textually wide: its
  depth-limited resolution still serializes past 6,000 characters, so it hits
  the truncation net (final chunk: 6,074 characters, ending mid-structure with
  the `"... [truncated ...]"` marker; Methodology). `POST /api/segments` is the
  opposite case: its `requestBody` resolves through Klaviyo's segment
  condition-type schema graph (on the order of 150 interrelated filter-type
  schemas) and, left fully unbounded, would serialize to well over 100,000
  characters — 783,502 characters was the figure originally measured before
  any bounding existed (`indent=2`-formatted; the equivalent compact-JSON
  figure is roughly 118,000). In the current corpus this operation's chunk
  (5,870 characters) never reaches the truncation net at all, because the
  4-hop `$ref` depth limit (`_DEFAULT_MAX_DEPTH`) stops resolution first,
  leaving parts of that schema graph as literal, unresolved
  `{"$ref": "#/components/schemas/..."}` markers (confirmed present in the
  live chunk text) rather than expanded content. Either way, the stored chunk
  for a sufficiently large/wide schema is not a complete representation of
  that endpoint's real schema — a question depending on detail past either
  bound (truncated text, or a `$ref` the depth limit refused to follow) would
  not be answerable from the stored chunk alone.
- **Single, uncached embedding call per query.** Every call to `search()`
  issues one live `embed_content` call for the query text before any
  similarity math runs; there is no query-embedding cache, so repeated or
  near-duplicate questions re-embed from scratch each time, and query latency
  includes a network round trip to the embedding API on every turn.
- **The embedding model itself was not static during the project.** The
  project brief and initial implementation plan specified `text-embedding-004`;
  Google shut that model down on 2026-01-14, before any embedding calls in
  this project were made, forcing a switch to `gemini-embedding-001` (the
  spec/plan update in commit `0edb3ae`) prior to Task 4. No pipeline code had
  been written against the old model yet, so the migration cost here was low,
  but it is a concrete instance of a general risk for any system built on a
  hosted model: model availability is not a fixed assumption a design can
  permanently rely on, and a production version of this pipeline would need an
  explicit plan for re-embedding the entire corpus (and invalidating any
  cached query embeddings) if its embedding model is ever deprecated again.
