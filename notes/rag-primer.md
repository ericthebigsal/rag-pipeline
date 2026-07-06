# How This RAG Pipeline Works: A Primer

*Pitched at roughly a "200-level" college course — assumes no machine learning or
programming background, but doesn't oversimplify. If you can follow a decent
explainer article, you can follow this.*

This document explains the ideas behind the "Living API" RAG pipeline for readers
who want to understand **how retrieval-augmented generation actually works**,
without reading code. It's a companion to two other documents in this repo, each
aimed at a different reader:

| Document | Audience | What it covers |
|---|---|---|
| **`rag-primer.md`** (this doc) | Anyone curious how RAG works, no background assumed | The concepts, explained from first principles |
| [`build-log.md`](build-log.md) | Engineers/reviewers interested in process | What was actually done, in what order, including bugs and dead ends |
| [`pipeline-notes.md`](pipeline-notes.md) | Technical reviewers | A rigorous, cited technical report on this specific implementation and its results |

Each module below ends with an **"In this project"** box connecting the concept to
a real, specific choice or number from this repo — so the ideas aren't abstract.

---

## Module 1: What Is RAG, and Why Not Just Prompt the Model?

Large language models like Gemini are trained on a huge, fixed snapshot of text.
They're extraordinarily fluent, but they have two structural problems the moment
you ask them something specific and current:

- **They don't know what they weren't trained on.** A model has no built-in access
  to your company's private API docs, this week's changelog, or any document that
  didn't happen to be part of its training data.
- **They hallucinate with total confidence.** When a model doesn't actually know an
  answer, it doesn't reliably say "I don't know" — it generates the most
  *statistically plausible-sounding* answer instead, which for a technical question
  (an exact field name, an exact required parameter) can look completely authoritative
  while being subtly or entirely wrong.

**Retrieval-Augmented Generation (RAG)** sidesteps both problems by changing what
you ask the model to do. Instead of asking it to recall an answer from memory, you:

1. Find the specific passages of *real, verified source documents* that are
   relevant to the question (**retrieval**).
2. Hand those passages to the model directly, inside the prompt, alongside the
   question (**augmentation**).
3. Ask the model to answer *using only what you just gave it* (**generation**).

The model is no longer guessing from a fuzzy memory of its training data — it's
doing reading comprehension over text you handed it a moment ago, sourced from
documents you know to be current and correct. This doesn't make hallucination
impossible (the model can still misread the passage you gave it), but it collapses
the failure mode from "invents a plausible-sounding fact from nowhere" down to
"misreads a document that was right in front of it" — a much smaller, more
checkable kind of error.

> **In this project:** the source of truth is Klaviyo's real OpenAPI specification
> and a set of internal "skill" docs — not Gemini's training data about REST APIs
> in general. Module 6 shows this distinction concretely: the same question asked
> of plain Gemini (no retrieval) versus this RAG pipeline produces two very
> different answers, and only one of them matches Klaviyo's actual schema.

---

## Module 2: The Chunking Trap

Before you can retrieve anything, you have to break your source documents into
pieces small enough to search and hand to a model — this is called **chunking**.
The naive approach is to split every document into fixed-size blocks (say, every
500 characters), regardless of what's on the page. For prose, that's often good
enough. For structured technical documents, it's a trap.

Consider an OpenAPI spec describing a `POST /api/profiles` endpoint. The document
has real structure: an operation summary, a description, a request body schema
with nested required fields, response schemas, parameters — and that structure
*means something*. A fixed-size splitter doesn't know any of that. It might slice
straight through the middle of a JSON object, separating a field's name from its
type, or — worse — separating the endpoint's method and path entirely from the
payload schema that field belongs to. A retrieval query about "the create profile
payload" could then surface a JSON fragment with no idea which endpoint it came
from, or the endpoint summary with no idea what its payload actually requires.
Either way, the meaning that lived in the *structure* of the document is gone —
that's **fragmentation**.

This project's parser (`src/phase_1_parser.py`) avoids fixed-size splitting
entirely. Instead it chunks along the document's *actual* structural boundaries:

- **OpenAPI JSON specs** are chunked one whole operation at a time — one chunk per
  HTTP method + path pair (e.g. `POST /api/profiles`), holding the summary,
  description, request body schema, response schema, and parameters together as
  one self-contained block. Every chunk also carries a `parent_context` field
  (the method + path string) so downstream code always knows which endpoint a
  retrieved fragment belongs to, even if the chunk itself gets truncated.
- **Markdown skill docs** are chunked at `##`/`###` header boundaries — one chunk
  per section (or subsection), with the enclosing `##` heading stored as
  `parent_context` for every subsection chunk, so a retrieved snippet about, say,
  a specific caveat still carries the name of the section it lives under.

A concrete illustration of what fragmentation looks like when it goes wrong: this
parser originally copied `requestBody`, `responses`, and `parameters` verbatim out
of each OpenAPI operation. That seemed fine until real testing (Module 6's
milestones) surfaced a bug — Klaviyo's actual spec doesn't inline its schemas, it
points at them with `{"$ref": "#/components/schemas/ProfileCreateQuery"}`. Copying
that verbatim meant the `POST /api/profiles` chunk contained a bare pointer
*string* instead of the actual field list — exactly the failure mode described
above, just produced by a `$ref` instead of a bad split. The fix was
**depth-limited `$ref` resolution**: before building a chunk, the parser now walks
into `components/schemas` and inlines the real schema definition in place of every
pointer, recursing up to a capped depth (with a cycle guard, since schemas can
reference each other) so the chunk actually contains the fields it claims to
describe.

That fix created a second, more subtle problem: once schemas are fully inlined,
some chunks get *large* — large enough that a size cap has to truncate them to
keep chunks embedding-friendly. If truncation just chops off whatever comes last,
it can silently drop the same request-body detail the `$ref` fix was trying to
preserve. The parser addresses this two ways: it serializes each chunk as compact
JSON (no pretty-printing — pure overhead for text no human ever reads directly),
and it orders `requestBody`/`responses` *before* `parameters` in the serialized
block, so if truncation does kick in, it drops the less-critical parameter details
first rather than the payload schema itself.

> **In this project:** `parse_corpus()` produces **124 chunks** total from the
> Klaviyo corpus — **61 OpenAPI operation chunks** and **63 Markdown section
> chunks**. The resolved `POST /api/profiles` chunk is a real example of the size
> problem above: its fully-`$ref`-resolved schema serializes to **11,975
> characters**, well past the parser's 6,000-character cap, so it gets truncated
> with a `"... [truncated: schema too large to fully inline, 11975 total
> characters]"` marker — but only *after* the request body's `data`/`type`/
> `attributes` structure that Module 6's milestone actually needed. A Markdown
> example of the same `parent_context` stitching: the sub-chunk titled `Before
> calling upsert_profile (POST /api/profiles)` carries `parent_context: "##
> Manage Profiles — Skill 1"`, so a retrieved snippet always arrives labeled with
> the section it came from.

---

## Module 3: Embeddings — Turning Text Into Vectors

To let a computer compare "which of these 124 chunks is relevant to this
question?" it needs a way to measure *meaning*, not just matching keywords. The
tool for that is an **embedding**: a model that reads a piece of text and outputs
a long list of numbers (a vector) — a point in a high-dimensional space — such
that texts with similar meaning end up as nearby points, and unrelated texts end
up far apart.

This is a different kind of model from the one that generates answers. An
embedding model isn't trying to write text — it's trying to produce a numeric
"fingerprint" of meaning that's stable and comparable: the same sentence embedded
twice gives (approximately) the same vector, and two sentences that mean similar
things give vectors that are close together, even if they don't share a single
word in common (e.g. "how do I create a contact" vs. "create profile endpoint").

Every chunk produced by Module 2's parser gets embedded once, up front, and the
resulting vectors are stored on disk — this is the project's entire "vector
database": no external service, just a matrix of numbers plus a matching metadata
file. At query time, the user's question gets embedded the same way, and the
question's vector is compared against all 124 stored vectors to find the closest
matches (Module 4).

> **In this project:** every chunk is embedded via Google's
> **`gemini-embedding-001`** model (`src/phase_2_embed.py`), producing one vector
> per chunk. The actual stored matrix at `data/vectors.npy` has shape **(124,
> 3072)** — confirmed by loading it directly — meaning each of the 124 chunks is
> represented as a point in **3,072-dimensional space**.

---

## Module 4: Cosine Similarity

Once every chunk (and the incoming question) is a vector, "find the most relevant
chunks" becomes a math problem: given the question's vector, which stored vectors
point in the *most similar direction*?

**Cosine similarity** answers exactly that. Rather than measuring how far apart
two vectors are (their distance), it measures the *angle* between them — two
vectors pointing in nearly the same direction score close to 1, perpendicular
vectors score 0, and opposite directions score close to -1. This matters because
two embeddings can represent very similar meaning while having different
magnitudes (one text was longer, one shorter); cosine similarity ignores
magnitude entirely and asks only "do these point the same way."

The formula, from this project's brief (`project-brief.md`):

$$\text{Similarity} = \frac{A \cdot B}{\|A\| \|B\|}$$

In plain language: take the **dot product** of the two vectors (multiply their
matching components together and sum the results — a single number that grows
when two vectors point the same way), then divide by the product of their
**lengths** (`‖A‖` and `‖B‖`, each vector's magnitude, computed the same way you'd
find the length of a hypotenuse — square each component, sum, take the square
root). Dividing by both lengths **normalizes** the vectors first — it rescales
each one down to length 1 — so the result depends purely on direction, not on
how "big" either vector happened to be. That's why cosine similarity is often
described as "the dot product of normalized vectors": dividing by `‖A‖ ‖B‖` after
the fact has the same effect as shrinking both vectors to unit length before
multiplying.

> **In this project:** `src/phase_3_search.py` computes this formula with plain
> NumPy — no external vector-database library — between the incoming query's
> 3,072-dimension embedding and every row of the (124, 3072) `vectors.npy`
> matrix at once, then sorts the resulting 124 similarity scores descending to
> pick the top matches.

---

## Module 5: Retrieval + Prompt Assembly

Cosine similarity (Module 4) gives a ranked list of which stored chunks are most
relevant to the question — but a ranked list of JSON blobs isn't something you can
hand to a generation model as-is. The next step, **prompt assembly**, turns the
top matches into a single block of text formatted so the model can use it as
authoritative background.

Two things happen here. First, retrieval takes only the **top `k`** results
(this project defaults to `k=5`) rather than every chunk above some similarity
threshold — a deliberate tradeoff: too few results risks missing a needed detail,
too many results dilutes the prompt with marginally-relevant text and costs more
tokens. Second, each retrieved chunk is re-attached to its `parent_context`
(Module 2) before being inserted into the prompt — so a chunk holding a bare JSON
payload schema still arrives labeled with the endpoint it belongs to, rather than
as context-free JSON.

Those assembled blocks then get dropped into a fixed prompt template, wrapped
around clear delimiters and an explicit instruction to answer *from* the provided
material — the actual mechanism that makes the model prefer the supplied
documentation over whatever it might otherwise guess.

> **In this project:** `assemble_context()` in `src/phase_4_app.py` builds each
> block as `f"{parent_context}\n{text}"` and joins the top-`k` blocks with
> `"\n\n---\n\n"`. That joined string is substituted into the real prompt
> template used for every question:
>
> ```
> You are an expert integration engineer assistant. Use the following verified API documentation fragments to answer the user's question accurately.
> ---
> VERIFIED CONTEXT:
> {context}
> ---
> USER QUESTION: {question}
> ```
>
> The literal string `VERIFIED CONTEXT` is doing real work here: it's the
> instruction that tells the model these retrieved fragments are the trusted
> source of truth for this answer, not just background color.

---

## Module 6: Generation — What `gemini-2.5-flash` Actually Does With All This

The final step hands the fully-assembled prompt from Module 5 — instructions,
retrieved context, and question, all together — to a generation model, which
reads the whole thing and writes an answer. This is the same category of "predict
plausible next text" model that powers any chat interface; the entire point of
the preceding five modules was to control *what it has to work with* when it does
that prediction, so "plausible" and "correct" line up.

The clearest way to see this pipeline's value isn't to describe it abstractly —
it's to look at the actual difference between asking Gemini the same question
with and without this pipeline's retrieved context. Both milestones below are
real, verbatim transcripts from `data/milestone_results.txt` — not paraphrased or
reconstructed.

**Milestone 1 (context fragmentation test).** Asked *"What are the exact nested
required properties inside the profile object payload for the create profile
endpoint?"*, the RAG pipeline answered:

> "For the `POST /api/profiles` endpoint (Create Profile), the exact nested
> required properties inside the profile object payload are:
>
> * `data` (object)
>     * `type` (string, with the value `"profile"`)
>     * `attributes` (object)
>
> While the `attributes` object itself is required, none of its individual
> fields (like `email`, `phone_number`, `external_id`, `first_name`, etc.) are
> explicitly marked as required in the provided schema for the request body.
> They are all `nullable: true`."

That answer correctly names the real endpoint, the real nested-object shape, and
correctly distinguishes "the `attributes` object is required" from "none of its
individual fields are" — a distinction only visible if the retrieved chunk
actually contains the resolved schema (Module 2's `$ref` fix is what makes this
answer possible at all).

**Milestone 2 (direct comparison).** The exact same question, asked of **plain
Gemini with no retrieved context**, produced a fluent, confident, and entirely
invented answer:

> "However, based on common industry practices for a `create profile` endpoint,
> here's a comprehensive example of what would typically be considered
> **required**... `username` ... **Required:** Yes ... **Uniqueness:** Must be
> unique across all users... `date_of_birth` ... **Required:** Yes (or highly
> recommended)... `address`... **Required:** Yes (for many profile types,
> especially e-commerce...)"

Every field name here — `username`, `date_of_birth`, `gender`, `bio`, a nested
`address` object with `street_address`/`postal_code` — is a generic guess at what
a "typical" profile-creation API might look like. None of it matches Klaviyo's
actual schema, which uses `data.type`/`data.attributes` with fields like
`phone_number` and `external_id`, none of them individually required. This is
Module 1's hallucination problem made concrete: the plain-Gemini answer isn't
nonsense, it's *plausible* — which is exactly what makes it dangerous to trust for
a real integration.

> **In this project:** generation runs on **`gemini-2.5-flash`**
> (`src/phase_4_app.py`, `GENERATION_MODEL`), receiving the Module 5 prompt via a
> single `client.models.generate_content(model=GENERATION_MODEL, contents=prompt)`
> call. Both milestone transcripts above (Milestone 1 and Milestone 2) are
> preserved verbatim in `data/milestone_results.txt` as the project's local
> verification evidence — the same question run three ways (RAG, plain Gemini,
> RAG again for direct comparison), with the retrieved-context version the only
> one that matches Klaviyo's real API.

---

## Glossary

| Term | Plain-language definition |
|---|---|
| **RAG (Retrieval-Augmented Generation)** | Answering a question by first retrieving relevant real documents, then generating an answer grounded in them, instead of relying on the model's memory alone. |
| **Hallucination** | A model producing a fluent, confident-sounding answer that isn't actually true or sourced from anything real. |
| **Chunk** | One self-contained piece of a source document, sized and bounded so it can be embedded and retrieved on its own. |
| **Parent context** | A label (e.g. an endpoint's method+path, or a Markdown section heading) attached to a chunk so a retrieved fragment can still be traced back to where it came from. |
| **`$ref` resolution** | Replacing a JSON Schema pointer (`{"$ref": "#/components/schemas/Name"}`) with the actual schema it points to, so a chunk contains real field definitions instead of a bare pointer. |
| **Embedding** | A vector (list of numbers) representing a piece of text's meaning, produced by an embedding model, positioned so similar-meaning texts land near each other. |
| **Vector** | A point in multi-dimensional space, represented as a list of numbers — the output of an embedding model. |
| **Cosine similarity** | A measure of how similar two vectors' *directions* are (ignoring their length), used here to rank stored chunks against a query. |
| **Dot product** | Multiplying two vectors' matching components together and summing the results; the numerator of the cosine similarity formula. |
| **Normalization (vectors)** | Rescaling a vector to length 1 so comparisons depend only on direction, not magnitude. |
| **top-k** | Retrieving only the `k` highest-scoring matches rather than every match above some threshold. |
| **Prompt assembly** | Formatting retrieved chunks and the user's question into the fixed text template actually sent to the generation model. |
| **Generation model** | The model that reads the assembled prompt and writes the final answer — here, `gemini-2.5-flash`. |

---

## Further Reading

- [`project-brief.md`](../project-brief.md) — the original spec this pipeline was
  built against, including the cosine similarity formula and prompt template
  quoted above.
- [Lewis et al., "Retrieval-Augmented Generation for Knowledge-Intensive NLP
  Tasks"](https://arxiv.org/abs/2005.11401) (2020) — the paper that introduced
  the RAG architecture this project implements from scratch.
- [Klaviyo API Reference](https://developers.klaviyo.com/en/reference/api-overview)
  — the real, public source documentation this project's corpus is drawn from.
