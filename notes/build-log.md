# Build Log

A running, chronological record of this project as it was actually built — decisions,
dead ends, and what each step taught, in the order it happened. This is deliberately
separate from [`pipeline-notes.md`](pipeline-notes.md) (the polished, citation-style
methodology writeup) and [`rag-primer.md`](rag-primer.md) (the 200-level explainer).
This document is the opposite of polished on purpose: the mistakes and
course-corrections below are part of the point of a from-scratch project like this
one, not noise to edit out. In particular, Task 3's chunking bug went through a real
review-approved-then-reopened cycle spanning three tasks, and it's worth reading in
full rather than summarized as a clean success.

Each entry follows roughly the same shape: **what** was done, **why**, and **what it
taught**.

---

## Planning — design spec, implementation plan, and a git-identity slip

**What:** Wrote `docs/superpowers/specs/2026-07-05-rag-pipeline-design.md` (repo
structure, chunk schema, error handling, testing/docs plan) and
`docs/superpowers/plans/2026-07-05-rag-pipeline-implementation.md` (the 10-task plan
this build log follows).

**Why:** `project-brief.md` (see below) defined the four phases and two verification
milestones but left the concrete decisions — how to structure the corpus, what a
chunk looks like, how errors are handled — open. The design doc resolves those before
any code gets written.

**A real gap, surfaced early and documented rather than papered over:** while writing
the design spec, review found that the source material
(`/Users/ericsalerno/Documents/agentic-example`) has an enriched Klaviyo OpenAPI JSON
spec but **no equivalent HubSpot OpenAPI JSON** — only Klaviyo has one. Both
platforms *do* have hand-authored skill markdown files. Rather than fake a HubSpot
OpenAPI file or silently drop HubSpot from the corpus, the design spec calls out this
asymmetry explicitly, and the corpus was built to match reality: one platform's
OpenAPI spec plus both platforms' skill docs. This shows up again in Task 8's
Limitations section as a named, accepted asymmetry rather than something discovered
late and rationalized after the fact.

**A small process incident, worth logging honestly:** the very first commit
(`8ccbd80`, the design spec) was made before global git config pointed at the right
identity — it landed with an auto-detected author, `Eric Salerno
<ericsalerno@Mac.wavecable.com>` (a hostname-derived default), rather than the
intended `esalerno86@gmail.com`. This was caught within minutes (reflog shows the
initial commit at 07:44:14 and the fix at 07:52:03, same morning) and corrected by
amending that one commit — `git commit --amend` — to `3b56bbb`, before any other
commit followed it. Every commit after that point (`9c84b5f` onward) used the
correct identity. Amending here, rather than leaving the wrong-identity commit in
history, was a deliberate one-time exception to this project's own "always create a
new commit, don't amend" discipline — justified because it was the very first commit
in the repo's history, nothing depended on it yet, and it fixed metadata (authorship)
rather than hiding a mistake in the actual content.

**Learned:** a wrong git identity on commit #1 is cheap to fix and expensive to
carry forward once other commits stack on top of it — worth a 30-second
`git config --global user.email` check before the first commit of any new repo, not
after.

_Commits: `3b56bbb` (design spec, amended), `9c84b5f` (implementation plan)_

---

## Task 1 — Scaffold repo skeleton

**What:** Created `requirements.txt` (`google-genai`, `numpy`, `pytest`,
`python-dotenv`), `.env.example`, `.gitignore`, MIT `LICENSE`, and an empty
`src/__init__.py`.

**Why:** Standard repo bootstrap — a working, importable `src` package and a pinned
dependency list before any real code gets written.

**Learned:** Nothing eventful here — `pip install -r requirements.txt` succeeded
cleanly (35 packages, no conflicts) on the first try. Worth noting precisely because
several later tasks were *not* this clean; Task 1 is the calibration point for what
"went smoothly" actually looks like in this log.

_Commit: `6ac4e3d`_

---

## Task 2 — Copy source corpus

**What:** Copied 4 Klaviyo OpenAPI JSON files (`corpus/klaviyo-openapi/`) and 8 skill
markdown files covering both Klaviyo and HubSpot (`corpus/skills/`) from
`agentic-example` as static, unmodified source data.

**Why:** This project deliberately reuses real, previously-written API
documentation rather than synthetic test fixtures, so the chunking and retrieval
work has to survive contact with actual messy structure (deep `$ref` graphs,
inconsistent heading depths) rather than a fixture designed to be easy.

**Learned:** The HubSpot OpenAPI gap flagged during spec review was confirmed at
this step exactly as expected — 4 JSON files (Klaviyo only) and 8 markdown files
(4 Klaviyo + 4 HubSpot). No surprises; the design spec's advance documentation of
the asymmetry meant there was nothing to discover here, just to verify.

_Commit: `498baed`_

---

## Task 3 — Structural chunking (first pass): a bug that passed its own tests

**What:** Wrote `src/phase_1_parser.py` via TDD: a `Chunk` dataclass, `parse_openapi`
(bundles each operation's summary/description/parameters/requestBody/responses into
one JSON chunk per path+method), `parse_markdown` (H2-only sections stay single
chunks; H3 subsections become their own chunks carrying `parent_context` back to
their H2 parent), and `parse_corpus` to run both over `corpus/`. Five tests written
first (red), then the implementation (green). Real-corpus sanity check: 124 chunks
(61 OpenAPI, 63 markdown).

Two review-driven fix rounds followed, both real defensive hardening, both clean:

- `30d5ee5` — added a chunk-id collision guard (`make_unique_id`, appends `::2`,
  `::3`, ... on duplicate markdown headings) and an `_HTTP_METHODS` whitelist so
  non-method Path Item Object keys (`servers`, `parameters`, vendor `x-*`
  extensions) can't be misread as operations. A new regression test
  (`test_duplicate_headings_get_unique_ids`) was added; the real corpus's chunk
  count was unchanged (124/61/63), confirming these were defensive fixes, not
  behavior changes.
- `0d95a0a` — added direct test coverage for the method whitelist
  (`test_openapi_method_whitelist_excludes_non_method_keys`).

**All 7 tests passed. The task was reviewed clean and marked complete.**

**Why this entry doesn't end here:** it's tempting to stop the Task 3 story at "7/7
tests green, review clean" — and that's exactly what the project's own bookkeeping
said at the time (`progress.md`: "Task 3: complete ... review clean"). What actually
happened is that this was true and incomplete. The parser's own tests all used
clean, hand-built fixture specs. None of them exercised what Klaviyo's *real* OpenAPI
spec actually does: point at schemas via `{"$ref": "#/components/schemas/Name"}`
instead of inlining them. `parse_openapi` copied `parameters`/`requestBody`/
`responses` verbatim, so every real chunk for an endpoint like `POST /api/profiles`
contained a bare pointer string (`ProfileCreateQuery`) instead of the actual
field-level schema — silently defeating the entire point of "self-contained
operation chunks" the design spec asked for. Nothing in Task 3's test suite could
have caught this, because nothing in Task 3's test suite used a spec with real
`$ref`s. The bug wasn't found until Task 6 (below), two tasks and three commits
later, when someone actually asked the system the milestone question it exists to
answer.

_Commits: `eda7d72` (initial), `30d5ee5` (collision guard + method whitelist),
`0d95a0a` (test coverage)_

---

## Interlude — deprecation, a rate limit, and an untracked brief

Three small, real things surfaced in the gap between Task 3 (chunking) and Task 4
(embedding), each worth its own line:

**`text-embedding-004` deprecation.** Google shut down `text-embedding-004` on
2026-01-14. The original brief and plan specified it as the embedding model; both
were updated to the official generally-available successor, `gemini-embedding-001`,
before Task 4's implementation began — a live-hosted-dependency risk discovered by
checking the model's current status rather than assuming a plan written earlier was
still accurate. (Commit `0edb3ae`.)

**Free-tier 429 rate limiting.** During Task 4 diagnosis, the free tier of
`gemini-embedding-001` started returning `429` errors after roughly 28–30 rapid
embedding calls in a row — unrelated to chunk size or content, purely a burst-rate
limit. The fix, approved by the user, was a narrowly-scoped retry: catch
`google.genai.errors.ClientError`, retry only on `code == 429`, up to
`MAX_429_RETRIES = 5` with exponential backoff (5s/10s/20s/40s/80s); anything else
(a non-429 error, or a 429 that outlives the retry budget) is re-raised as a
`RuntimeError`. This is the only retry logic anywhere in this codebase — a deliberate
choice not to build general-purpose network resilience for a project with no other
observed failure mode to justify it. (Commit `f9ed889`, implemented in `ce93cb1`
below.)

**`project-brief.md` sat untracked.** The original project brief had been present in
the working directory since before `git init` but was never `git add`ed — it rode
along, invisible to `git status`'s tracked-file view, through 8 commits (`3b56bbb`
through `0edb3ae`) before this was noticed and fixed. It carries no code, so nothing
broke, but it's a real bookkeeping gap worth naming rather than quietly folding into
a later commit's diff. (Commit `465bab3`.)

---

## Task 4 — Gemini embedding generation

**What:** Implemented `src/phase_2_embed.py`: embeds all 124 chunks via
`gemini-embedding-001`, persists vectors to `data/vectors.npy` and parallel metadata
to `data/metadata.jsonl`, with the narrow 429 retry/backoff described above wired in.

**What went sideways (small, procedural):** the first run this task was launched as
a backgrounded shell task, and ended up producing nothing at all — a 0-byte log,
no `data/` directory, no live process — apparently stopped before it ran to
completion. Nothing from that run was used. Re-running `python -m src.phase_2_embed`
as a plain synchronous foreground call completed normally in under a minute:
`Embedded 124 chunks -> data/vectors.npy, data/metadata.jsonl`.

**Was the 429 retry actually exercised?** No — this run completed cleanly with no
429s and no backoff pauses observed. The retry path exists exactly as specified and
was verified by code review, not by watching it fire live; the rate limit that
prompted it was observed in an earlier diagnostic session, not reproduced
deterministically on every run.

**Was the oversized-chunk contingency (mentioned in the brief) triggered?** No — at
this point in the project's history, none of the 124 chunks had yet been affected by
the `$ref`-resolution bug described in Task 6 below (that bug hadn't been introduced
into the *chunk content* problem yet in a way that produced oversized text — the
bare-`$ref` chunks were actually *small*, just wrong). All 124 chunks embedded
without any input-size error; `vectors.shape == (124, 3072)` matched
`metadata.jsonl`'s 124 lines exactly.

_Commit: `ce93cb1`_

---

## Task 5 — Cosine similarity search

**What:** Implemented `src/phase_3_search.py` — `cosine_similarity`, `top_k`,
`load_vectors`/`load_metadata`, and `search()` (embeds a query, ranks the 124 stored
vectors by cosine similarity). Three unit tests on pure math (no API calls).

**Why:** A linear scan over 124 vectors needs no ANN index — cosine similarity via
NumPy's normalized dot product is exact and fast enough at this corpus size, and
keeping it a simple linear scan keeps the tradeoff visible rather than hidden behind
a library.

**Learned:** the real-corpus sanity check (querying "What headers are required to
authenticate with the Klaviyo API?") returned `klaviyo-api.md::Auth` as the #1
result, which is the correct section — the first real end-to-end signal that
retrieval was working, ahead of Task 6 wiring it into the full Q&A loop.

_Commit: `fed03b3`_

---

## Task 6 — Terminal Q&A loop, and the bug that Task 3's tests never saw

**What:** Implemented `src/phase_4_app.py` — a terminal loop that embeds a question,
retrieves the top-`k` chunks via Task 5's search, reintroduces each chunk's
`parent_context`, assembles a prompt, and calls `gemini-2.5-flash`.

**Why this task reopened Task 3, in detail:** Running this against the project
brief's actual verification milestones — starting with "What are the exact nested
required properties inside the profile object payload for the create profile
endpoint?" — is what finally exercised the retrieved chunk content for real, rather
than through a hand-written test fixture. The answer came back hedged: the model
said the resolved schema "isn't in the provided context" and had to guess structure
from an example request shape. Tracing this back to the retrieved chunk text
confirmed Task 3's original bug: `POST /api/profiles`'s chunk contained a bare
`{"$ref": "#/components/schemas/ProfileCreateQuery"}` pointer instead of the actual
schema. **This is the central lesson of this build log:** Task 3's own test suite
passed 7/7 and was reviewed clean, because every one of its fixtures was a
hand-built spec that never used a real `$ref`. The bug was invisible to unit tests
and only became visible when the system was asked to do the actual job it was built
for. Passing tests and a clean review are evidence the code does what its tests
check — they are not evidence the feature works end-to-end.

**The fix, in three rounds (documented in full in
`.superpowers/sdd/task-3-refix-report.md`):**

1. **Resolve `$ref`s inline** (`30a4e45`). Added `_resolve_refs`, a recursive walker
   with a `seen`-frozenset cycle guard, so every bare schema pointer in
   `parameters`/`requestBody`/`responses` gets replaced with the real schema
   definition from `components.schemas` before the chunk is built. This fixed the
   reported bug — but produced a new, extreme one: `POST /api/segments` (Klaviyo
   segments support deeply nested boolean condition trees with 150+ distinct filter
   schemas) resolved into a chunk **783,502 characters** long, roughly two orders of
   magnitude past any reasonable embedding input size, driven mostly by
   `json.dumps(..., indent=2)` inflating an already-large 114,232-character compact
   structure by ~6.6x through repeated indentation whitespace.
2. **Bound it: depth limit + truncation net** (`24a4030`). Added a `max_depth=4` hop
   counter to `_resolve_refs` (independent of, and composable with, the existing
   cycle guard) and a `MAX_CHUNK_CHARS = 6000` post-serialization truncation applied
   once per fully-built chunk, with a `"... [truncated: ...]"` marker. This capped
   every chunk at ≤6074 characters (0 chunks over 8000, down from 38) — but
   introduced a second, more damaging bug: the truncation cut the serialized JSON at
   a fixed character offset, and `block`'s key order at the time was
   `parameters, requestBody, responses`. For three `profiles.json` operations
   (`POST /api/profiles`, `PATCH /api/profiles/{id}`, `POST /api/profile-import`),
   the `parameters` array alone (sparse-fieldset, enum-heavy query params) was large
   enough to consume the entire 6000-character budget before `requestBody` — the
   part containing the resolved schema's `"required": [...]` array, i.e. the exact
   content the milestone question needs — ever started serializing. The truncated
   chunk therefore silently contained **zero** occurrences of the payload schema.
   This is the same underlying failure as the original bug (a chunk that claims to
   be self-contained but isn't), just relocated from "bare `$ref` pointer" to
   "silently truncated away" — and it was caught by an independent reviewer checking
   Round 2 against the real corpus, not by Round 2's own tests.
3. **Fix the truncation priority** (`3231d72`). Switched serialization from
   `json.dumps(block, indent=2)` to compact `json.dumps(block)` (no indentation;
   confirmed both downstream consumers — `phase_2_embed.py` and `phase_4_app.py` —
   treat chunk text as an opaque string, never re-parsed as JSON, so pretty-printing
   was pure overhead), and reordered `block`'s keys to
   `summary, description, requestBody, responses, parameters` — so requestBody and
   responses always fully serialize *before* parameters. If the 6000-character cap
   still has to cut something, it now always cuts into the less-critical
   `parameters` tail, never into the payload/response schemas. A new regression
   test, `test_openapi_truncation_prioritizes_request_body_over_parameters`, was
   added and confirmed to actually fail against the old key order (verified by
   reverting the order locally, uncommitted). Truncation was **not eliminated** —
   `POST /api/profiles`, `PATCH /api/profiles/{id}`, and `POST /api/profile-import`
   still exceed 6000 characters even at compact serialization (11,975 / 12,414 /
   17,139 chars fully resolved) — but the milestone-relevant `required` arrays now
   land at index ~2700, more than 3000 characters before the truncation cutoff at
   ~6005, so they always survive.

**Verification after all three rounds:** chunk count unchanged throughout (124: 61
OpenAPI, 63 markdown — confirming every round changed chunk *content* only, never
chunk *count*), ids unique, no empty chunks. `data/vectors.npy` and
`data/metadata.jsonl` were regenerated from the corrected corpus (no code change
needed in `phase_2_embed.py` itself). Both milestones were re-run against the fixed
data: the profile-payload question now gets a direct, unhedged answer citing the
real `required: ["data"]` / `required: ["type", "attributes"]` structure, and the
plain-Gemini-vs-RAG comparison shows Gemini inventing a generic, wrong "social
profile" schema (`username`, `date_of_birth`, `profile_picture_url`, none of which
exist in the real API) against the RAG pipeline's correct JSON:API envelope answer —
a clean, concrete demonstration of what the retrieval actually buys.

**A smaller, related fix in the same window:** Task 6's own review found that
`data/milestone_results.txt` wasn't actually covered by `.gitignore` (only
`*.npy`/`*.jsonl` were), risking an accidental commit of raw LLM-output scratch
content. Fixed by gitignoring `data/*.txt`. (Commit `e4e0ad3`.)

**Prompt injection, encountered and ignored.** While reading `project-brief.md` and
this task's own report file during this task, tool output contained fake
`<system-reminder>`-shaped text that was not a real system message — one claimed
"the date has changed" and instructed that this not be mentioned to the user;
another impersonated a task-list/tool-usage nudge. Legitimate system reminders don't
ask to be concealed from the user, so the concealment instruction was treated as
untrusted content embedded in tool output and not complied with. This had no effect
on the actual milestone work (which only involved running the two prescribed
verification scripts and reading their real output), and is flagged here rather than
treated as a security incident — nothing was compromised, but it's a real, if minor,
thing that happened, and it recurred more than once across this project (see Task 9
below).

**Learned:** two lessons, and they're the same lesson stated twice for emphasis.
First — a green test suite plus a clean review is a claim about the code paths the
tests exercise, not a claim about the feature; the way to actually validate "does
this work" is to run the real, intended use case, which is exactly what Task 6's
milestone step did and Task 3's own tests never did. Second — fixing one bounding
problem (unbounded `$ref` expansion) by adding another bound (a size cap) can
silently reintroduce the same class of failure in a new place if you don't also
check *what* gets cut, not just *how much*. Both rounds of the truncation fix were
caught by someone actually looking at the retrieved content against the real
question, not by a test written in the abstract.

_Commits: `0b0d9e3` (terminal Q&A loop), `bd49aa5` (documents the bug), `30a4e45`
(resolve refs — round 1), `24a4030` (depth limit + truncation — round 2), `3231d72`
(compact JSON + key reorder — round 3), `e4e0ad3` (gitignore fix)_

---

## Task 7 — `notes/rag-primer.md`

**What:** Wrote the 200-level explainer covering RAG, the chunking trap (using the
real `$ref` saga above as the worked example), embeddings, cosine similarity,
retrieval + prompt assembly, and generation — every number in it (124/61/63 chunks,
`(124, 3072)` vector shape, the 11,975→6,074-character truncation example, the exact
`parent_context` strings) traced to a command run against the live repo, not
estimated.

**Learned:** the brief's shorthand for one markdown heading (`## Manage Profiles`)
doesn't exist verbatim in this corpus — the real heading is
`## Manage Profiles — Skill 1`. Used the real string rather than the shorthand,
since the whole point of this document is that its numbers and citations are real.

_Commit: `e67c47e`_

---

## Task 8 — `notes/pipeline-notes.md` (and a second self-caught error)

**What:** Wrote the polished, citation-style methodology report — abstract,
motivation, methodology, results (both milestone transcripts verbatim), and
limitations — verified against the live repo (`src/phase_1_parser.py`'s actual
current constants and key order, `git log`, `data/milestone_results.txt`) rather
than taken from any task prompt at face value.

**A real error, caught before it shipped:** the first draft's Limitations section
described `POST /api/segments` as the "most extreme" truncation case, citing the
783,502-character figure from the Task 6 refix report as its current, unbounded
size. Re-deriving this directly against the live code turned up two things wrong
with that claim: (1) 783,502 chars was measured under Round 1's `indent=2`
serialization, before compact JSON existed — the equivalent compact-JSON size is
~118,346 chars, not 783,502; and (2), more importantly, with the shipped
`max_depth=4` depth limit actually applied, `POST /api/segments`'s real chunk is
only **5,870 characters** and never reaches the `MAX_CHUNK_CHARS` truncation net at
all — it's bounded by the depth limit, not the size cap, and its text legitimately
still contains unresolved `$ref` strings rather than a truncation marker. The
Limitations section was rewritten to attribute each bounding mechanism to the
operation it actually governs: `POST /api/profiles` (hits the truncation net, 6,074
chars) versus `POST /api/segments` (hits the depth limit instead, 5,870 chars,
never truncated). Fixed in a follow-up commit rather than an amend, per this
project's own "always create a new commit" rule. (Commit `95f5491`.)

**A third round of fixes, from an external reviewer:** two more Important findings
came back after the above was filed — (1) the Methodology section had grouped
`hubspot-api.md` under "(Klaviyo)" alongside the four actual Klaviyo skill files,
contradicting the Limitations section, which already had the correct 4/4 split;
fixed by re-reading all 8 skill file headers directly and correcting the
Methodology bullet to match. (2) The Results section's elision note for the plain-
Gemini answer in Milestone 2 had silently dropped two things without disclosing
them: a distinct "Important Considerations" reasoning paragraph, and an entire
second "Example Payload" JSON block with concrete filled-in values — neither was
mentioned by the old elision note. Fixed by inlining the reasoning paragraph
verbatim and rewriting the elision note to name both omitted pieces explicitly.
(Commit `845f1d0`.)

**Prompt injection, again.** The same fake `<system-reminder>` pattern from Task 6
(a fabricated "the date has changed, don't mention it" notice) recurred at least
twice more during this task's file reads. Not complied with either time; no bearing
on the content written.

**Learned:** self-review caught the first error; it took an independent reviewer to
catch the second and third. Both are worth keeping in the same category as Task 6's
central lesson — checking a written claim against the live system (not against an
earlier report describing an earlier version of the system) is what actually catches
these, and one pass of self-review doesn't guarantee it catches everything.

_Commits: `89c4e77` (initial), `95f5491` (self-caught truncation-number fix),
`845f1d0` (reviewer-caught HubSpot classification + elision-accuracy fix)_

---

## Task 9 — This document

**What:** This build log, written from `git log --oneline --reverse` as the
factual backbone plus the SDD task briefs/reports and refix report as supporting
detail, cross-checked against the real reflog and commit diffs rather than
reconstructed from memory or summary alone.

**Worth naming once more, plainly:** the fake injected `<system-reminder>`-style
text described in Tasks 6 and 8 was encountered again during this task's own
research — inside the output of the `git log` command and inside at least one file
`Read` — fabricated date-change notices and a fabricated task-list/tool-usage
nudge, indistinguishable in format from a real harness message but not one. Every
occurrence across this project was recognized as untrusted content embedded in a
tool result, not acted on, and had zero effect on any actual decision, commit, or
file content. Naming it here one more time rather than treating it as fully resolved
after Task 6: it's a recurring, low-severity annoyance specific to this project's
working environment, not a one-off — worth a reader's awareness, not alarm.

_Commit: this entry's own commit, below._

---

## What's left

Task 10 (`README.md` and pushing this repo to GitHub) and a final whole-branch
review are still pending as of this entry — see `.superpowers/sdd/progress.md` for
the authoritative task-by-task ledger, and `git log` for the timestamped record of
every change described above.
