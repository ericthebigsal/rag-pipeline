# RAG Pipeline ("Living API") Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build a no-framework, syntax-aware RAG pipeline (custom chunking → Gemini embeddings → NumPy cosine similarity → terminal Q&A) over real Klaviyo/HubSpot API documentation, packaged as a self-contained portfolio repo with companion course-notes docs.

**Architecture:** Four sequential phase scripts (`phase_1_parser.py` → `phase_2_embed.py` → `phase_3_search.py` → `phase_4_app.py`) operating on a static, repo-local corpus copied from `agentic-example`. Chunking preserves structural parent context (OpenAPI operation identifiers, Markdown `##` headings) via a `parent_context` field that is stitched back in at prompt-assembly time, not baked into the embedded text.

**Tech Stack:** Python 3.10+, `google-genai` SDK (`gemini-embedding-001`, `gemini-2.5-flash`), NumPy, `pytest`, `python-dotenv`.

## Global Constraints

- Target Python 3.10+, local terminal execution (project-brief.md).
- No RAG frameworks (no LangChain/LlamaIndex) — chunking, embedding storage, similarity search, and prompt assembly are all hand-written.
- Embedding model: `gemini-embedding-001` via the `google-genai` SDK.
- Generation model: `gemini-2.5-flash`.
- Vector storage: `data/vectors.npy` (float32 matrix) + `data/metadata.jsonl`, row-aligned strictly by insertion order.
- `GEMINI_API_KEY` is read from the environment only, never hardcoded; every entry point fails fast with a clear message if it's missing.
- No general retry/backoff machinery, with one narrow exception: `phase_2_embed.py`'s `embed_chunks` retries 429 responses from the free-tier embedding quota with a short exponential backoff (discovered during Task 4 — see spec's Config & Error Handling).
- `corpus/` is a one-time static copy from `/Users/ericsalerno/Documents/agentic-example` — no live sync mechanism.
- Dependency management: `requirements.txt` + `venv` (no poetry/uv).
- License: MIT, `Copyright (c) 2026 Eric Salerno`, matching `nanogpt-scifi`.
- Portfolio repo: `https://github.com/ericthebigsal/rag-pipeline.git` (already exists on GitHub, empty).
- Git identity is already configured globally as `Eric Salerno <esalerno86@gmail.com>` — no config changes needed in this plan.
- Spec: `docs/superpowers/specs/2026-07-05-rag-pipeline-design.md`.

---

### Task 1: Scaffold Repo Skeleton

**Files:**
- Create: `requirements.txt`
- Create: `.env.example`
- Create: `.gitignore`
- Create: `LICENSE`
- Create: `src/__init__.py`

**Interfaces:**
- Produces: an importable `src` package (empty `__init__.py`) that later tasks add modules to; `requirements.txt` pins the deps every later task relies on.

- [ ] **Step 1: Create `requirements.txt`**

```
google-genai>=1.0.0
numpy>=1.26
pytest>=8.0
python-dotenv>=1.0
```

- [ ] **Step 2: Create `.env.example`**

```
# Google Gemini API key (create at https://aistudio.google.com/apikey)
GEMINI_API_KEY=
```

- [ ] **Step 3: Create `.gitignore`**

```
.venv/
__pycache__/
*.pyc
.DS_Store
.env
data/*.npy
data/*.jsonl
.pytest_cache/
```

- [ ] **Step 4: Create `LICENSE`**

```
MIT License

Copyright (c) 2026 Eric Salerno

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
```

- [ ] **Step 5: Create empty `src/__init__.py`**

Empty file (zero bytes) — makes `src` an importable package for `from src.phase_1_parser import ...` in later tasks.

- [ ] **Step 6: Set up venv and install dependencies**

Run:
```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```
Expected: install completes with no errors.

- [ ] **Step 7: Commit**

```bash
git add requirements.txt .env.example .gitignore LICENSE src/__init__.py
git commit -m "Scaffold repo: license, gitignore, requirements, src package"
```

---

### Task 2: Copy Source Corpus from agentic-example

**Files:**
- Create: `corpus/klaviyo-openapi/data_privacy.json`
- Create: `corpus/klaviyo-openapi/lists.json`
- Create: `corpus/klaviyo-openapi/profiles.json`
- Create: `corpus/klaviyo-openapi/segments.json`
- Create: `corpus/skills/klaviyo-api.md`
- Create: `corpus/skills/hubspot-api.md`
- Create: `corpus/skills/manage-profiles.md`
- Create: `corpus/skills/manage-audiences.md`
- Create: `corpus/skills/manage-segments.md`
- Create: `corpus/skills/manage-contacts.md`
- Create: `corpus/skills/manage-lists-hubspot.md`
- Create: `corpus/skills/manage-associations.md`

**Interfaces:**
- Produces: the on-disk corpus that Task 3's `parse_corpus()` reads from `corpus/klaviyo-openapi/*.json` and `corpus/skills/*.md`.

Per the approved design, there is no HubSpot OpenAPI JSON in `agentic-example` — only Klaviyo has one. Both platforms' skill markdown files are copied.

- [ ] **Step 1: Copy the enriched Klaviyo OpenAPI spec files**

```bash
mkdir -p corpus/klaviyo-openapi
cp /Users/ericsalerno/Documents/agentic-example/klaviyo-openapi/enriched/*.json corpus/klaviyo-openapi/
```

- [ ] **Step 2: Copy all skill markdown files (both platforms)**

```bash
mkdir -p corpus/skills
cp /Users/ericsalerno/Documents/agentic-example/skills/*.md corpus/skills/
```

- [ ] **Step 3: Verify the copy**

Run:
```bash
ls corpus/klaviyo-openapi/ | wc -l
ls corpus/skills/ | wc -l
```
Expected: `4` JSON files, `8` markdown files.

- [ ] **Step 4: Commit**

```bash
git add corpus/
git commit -m "Copy Klaviyo OpenAPI spec and skill docs from agentic-example as static corpus"
```

---

### Task 3: Implement `phase_1_parser.py` (Structural Chunking)

**Files:**
- Create: `src/phase_1_parser.py`
- Test: `tests/test_parser.py`

**Interfaces:**
- Consumes: nothing from earlier tasks (pure stdlib: `json`, `re`, `dataclasses`, `pathlib`).
- Produces:
  - `Chunk` dataclass — fields: `id: str`, `source_file: str`, `format: str` (`"openapi"` or `"markdown"`), `parent_context: str | None`, `text: str`.
  - `parse_openapi(path: Path) -> list[Chunk]`
  - `parse_markdown(path: Path) -> list[Chunk]`
  - `parse_corpus(corpus_dir: Path) -> list[Chunk]`
  - `chunk_to_dict(chunk: Chunk) -> dict`

- [ ] **Step 1: Write the failing tests**

Create `tests/test_parser.py`:

```python
import json
from pathlib import Path

from src.phase_1_parser import parse_openapi, parse_markdown, parse_corpus


def write(tmp_path: Path, name: str, content: str) -> Path:
    p = tmp_path / name
    p.write_text(content)
    return p


def test_openapi_operation_bundles_path_method_params_body(tmp_path):
    spec = {
        "paths": {
            "/api/profiles": {
                "post": {
                    "summary": "Create Profile",
                    "description": "Upsert a profile.",
                    "parameters": [{"name": "revision", "in": "header"}],
                    "requestBody": {"content": {"application/json": {"schema": {"type": "object"}}}},
                    "responses": {"200": {"description": "OK"}},
                }
            }
        }
    }
    path = write(tmp_path, "profiles.json", json.dumps(spec))

    chunks = parse_openapi(path)

    assert len(chunks) == 1
    chunk = chunks[0]
    assert chunk.format == "openapi"
    assert chunk.parent_context == "POST /api/profiles"
    body = json.loads(chunk.text)
    assert body["summary"] == "Create Profile"
    assert body["parameters"][0]["name"] == "revision"
    assert body["requestBody"]["content"]["application/json"]["schema"]["type"] == "object"


def test_markdown_section_without_h3_stays_single_chunk(tmp_path):
    content = "# Title\n\n## Known Live Issues\n\n| Issue | Fix |\n|---|---|\n| 401 | retry |\n"
    path = write(tmp_path, "skill.md", content)

    chunks = parse_markdown(path)

    section_chunks = [c for c in chunks if c.id.endswith("::Known Live Issues")]
    assert len(section_chunks) == 1
    assert section_chunks[0].parent_context is None
    assert "401" in section_chunks[0].text


def test_markdown_h3_subchunks_carry_parent_heading(tmp_path):
    content = (
        "# Title\n\n"
        "## Manage Profiles\n\n"
        "### Before calling upsert_profile\n\nbody one\n\n"
        "### Before calling delete_profile\n\nbody two\n\n"
        "## Known Live Issues\n\nno subsections here\n"
    )
    path = write(tmp_path, "skill.md", content)

    chunks = parse_markdown(path)

    sub_chunks = [c for c in chunks if c.parent_context == "## Manage Profiles"]
    assert len(sub_chunks) == 2
    assert any("body one" in c.text for c in sub_chunks)
    assert any("body two" in c.text for c in sub_chunks)
    assert all(c.format == "markdown" for c in sub_chunks)


def test_chunk_ids_are_unique(tmp_path):
    corpus = tmp_path / "corpus"
    (corpus / "klaviyo-openapi").mkdir(parents=True)
    (corpus / "skills").mkdir(parents=True)
    spec = {"paths": {"/api/profiles": {"get": {"summary": "List", "description": "", "parameters": [], "responses": {}}}}}
    (corpus / "klaviyo-openapi" / "profiles.json").write_text(json.dumps(spec))
    (corpus / "skills" / "klaviyo-api.md").write_text("## Auth\n\nheaders here\n")

    chunks = parse_corpus(corpus)
    ids = [c.id for c in chunks]

    assert len(ids) == len(set(ids))


def test_no_chunk_is_empty(tmp_path):
    corpus = tmp_path / "corpus"
    (corpus / "klaviyo-openapi").mkdir(parents=True)
    (corpus / "skills").mkdir(parents=True)
    spec = {"paths": {"/api/profiles": {"get": {"summary": "List", "description": "", "parameters": [], "responses": {}}}}}
    (corpus / "klaviyo-openapi" / "profiles.json").write_text(json.dumps(spec))
    (corpus / "skills" / "klaviyo-api.md").write_text("## Auth\n\nheaders here\n")

    chunks = parse_corpus(corpus)

    assert all(c.text.strip() for c in chunks)
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `python -m pytest tests/test_parser.py -v`
Expected: `ModuleNotFoundError: No module named 'src.phase_1_parser'` (or collection error) — the module doesn't exist yet.

- [ ] **Step 3: Implement `src/phase_1_parser.py`**

```python
"""Structural chunking for OpenAPI specs and Markdown skill docs."""
import json
import re
from dataclasses import dataclass, asdict
from pathlib import Path


@dataclass
class Chunk:
    id: str
    source_file: str
    format: str  # "openapi" | "markdown"
    parent_context: str | None
    text: str


_SCHEMA_REF_PREFIX = "#/components/schemas/"


def _resolve_refs(obj, schemas: dict, seen: frozenset = frozenset()):
    """Recursively inline $ref pointers against components/schemas.

    Klaviyo's spec references request/response schemas indirectly
    (`{"$ref": "#/components/schemas/Name"}`) rather than inlining them. A
    bare $ref is not a self-contained chunk, so this resolves it in place.
    `seen` guards against mutually-referential schemas (e.g. a paginated
    collection schema that references its own item type).
    """
    if isinstance(obj, dict):
        if set(obj.keys()) == {"$ref"} and obj["$ref"].startswith(_SCHEMA_REF_PREFIX):
            name = obj["$ref"][len(_SCHEMA_REF_PREFIX):]
            if name in seen or name not in schemas:
                return obj
            return _resolve_refs(schemas[name], schemas, seen | {name})
        return {k: _resolve_refs(v, schemas, seen) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_resolve_refs(v, schemas, seen) for v in obj]
    return obj


def parse_openapi(path: Path) -> list[Chunk]:
    # _HTTP_METHODS is the whitelist added during Task 3's review fix round
    # (excludes Path Item Object siblings like "parameters"/"servers").
    spec = json.loads(path.read_text())
    schemas = spec.get("components", {}).get("schemas", {})
    source_file = str(path)
    chunks: list[Chunk] = []
    for api_path, methods in spec.get("paths", {}).items():
        if not isinstance(methods, dict):
            continue
        for method, operation in methods.items():
            if method.lower() not in _HTTP_METHODS or not isinstance(operation, dict):
                continue
            block = {
                "summary": operation.get("summary", ""),
                "description": operation.get("description", ""),
                "parameters": _resolve_refs(operation.get("parameters", []), schemas),
                "requestBody": _resolve_refs(operation.get("requestBody", {}), schemas),
                "responses": _resolve_refs(operation.get("responses", {}), schemas),
            }
            parent_context = f"{method.upper()} {api_path}"
            chunks.append(Chunk(
                id=f"{source_file}::{parent_context}",
                source_file=source_file,
                format="openapi",
                parent_context=parent_context,
                text=json.dumps(block, indent=2),
            ))
    return chunks


_H2 = re.compile(r"^## (.+)$", re.MULTILINE)
_H3 = re.compile(r"^### (.+)$", re.MULTILINE)


def parse_markdown(path: Path) -> list[Chunk]:
    text = path.read_text()
    source_file = str(path)
    chunks: list[Chunk] = []

    h2_matches = list(_H2.finditer(text))
    if not h2_matches:
        stripped = text.strip()
        if stripped:
            chunks.append(Chunk(
                id=f"{source_file}::0",
                source_file=source_file,
                format="markdown",
                parent_context=None,
                text=stripped,
            ))
        return chunks

    intro = text[:h2_matches[0].start()].strip()
    if intro:
        chunks.append(Chunk(
            id=f"{source_file}::intro",
            source_file=source_file,
            format="markdown",
            parent_context=None,
            text=intro,
        ))

    for i, h2 in enumerate(h2_matches):
        heading = h2.group(1).strip()
        start = h2.start()
        end = h2_matches[i + 1].start() if i + 1 < len(h2_matches) else len(text)
        section = text[start:end]

        h3_matches = list(_H3.finditer(section))
        if not h3_matches:
            chunks.append(Chunk(
                id=f"{source_file}::{heading}",
                source_file=source_file,
                format="markdown",
                parent_context=None,
                text=section.strip(),
            ))
            continue

        pre = section[:h3_matches[0].start()].strip()
        for j, h3 in enumerate(h3_matches):
            sub_heading = h3.group(1).strip()
            sub_start = h3.start()
            sub_end = h3_matches[j + 1].start() if j + 1 < len(h3_matches) else len(section)
            sub_text = section[sub_start:sub_end].strip()
            if j == 0 and pre:
                sub_text = f"{pre}\n\n{sub_text}"
            chunks.append(Chunk(
                id=f"{source_file}::{heading}::{sub_heading}",
                source_file=source_file,
                format="markdown",
                parent_context=f"## {heading}",
                text=sub_text,
            ))
    return chunks


def parse_corpus(corpus_dir: Path) -> list[Chunk]:
    chunks: list[Chunk] = []

    openapi_dir = corpus_dir / "klaviyo-openapi"
    for path in sorted(openapi_dir.glob("*.json")):
        chunks.extend(parse_openapi(path))

    skills_dir = corpus_dir / "skills"
    for path in sorted(skills_dir.glob("*.md")):
        chunks.extend(parse_markdown(path))

    return chunks


def chunk_to_dict(chunk: Chunk) -> dict:
    return asdict(chunk)
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `python -m pytest tests/test_parser.py -v`
Expected: 5 passed.

- [ ] **Step 5: Sanity-check against the real corpus**

Run:
```bash
python -c "
from pathlib import Path
from src.phase_1_parser import parse_corpus
chunks = parse_corpus(Path('corpus'))
print(f'Total chunks: {len(chunks)}')
print(f'OpenAPI chunks: {sum(1 for c in chunks if c.format == \"openapi\")}')
print(f'Markdown chunks: {sum(1 for c in chunks if c.format == \"markdown\")}')
"
```
Expected: total chunk count in the low hundreds, both formats represented, no exceptions.

- [ ] **Step 6: Commit**

```bash
git add src/phase_1_parser.py tests/test_parser.py
git commit -m "Implement structural chunking for OpenAPI specs and Markdown skill docs"
```

---

### Task 4: Implement `phase_2_embed.py` and Generate Real Embeddings

**Files:**
- Create: `src/phase_2_embed.py`

**Interfaces:**
- Consumes: `Chunk`, `parse_corpus`, `chunk_to_dict` from `src.phase_1_parser`.
- Produces: `embed_chunks(chunks: list[Chunk], client) -> np.ndarray`, `save_vectors(vectors: np.ndarray, data_dir: Path) -> None`, `save_metadata(chunks: list[Chunk], data_dir: Path) -> None`, and on disk: `data/vectors.npy`, `data/metadata.jsonl` (real, generated from the real corpus).

No automated test for this task per the approved spec — it's thin API-calling glue. Verification is running it against the real corpus and checking the output shape.

- [ ] **Step 1: Implement `src/phase_2_embed.py`**

```python
"""Generate Gemini embeddings for the parsed corpus and persist them."""
import json
import os
import time
from pathlib import Path

import numpy as np
from google import genai
from google.genai.errors import ClientError

from src.phase_1_parser import Chunk, chunk_to_dict, parse_corpus

REPO_ROOT = Path(__file__).resolve().parent.parent
EMBEDDING_MODEL = "gemini-embedding-001"

# The free tier for gemini-embedding-001 rejects requests with 429 after
# roughly ~28-30 calls in quick succession (discovered during Task 4
# implementation, unrelated to chunk size). This is the only retry logic in
# the codebase — a narrow exception to survive the free-tier burst limit,
# not general-purpose resilience. See spec's Config & Error Handling section.
MAX_429_RETRIES = 5
BASE_BACKOFF_SECONDS = 5


def _embed_with_retry(client, chunk: Chunk) -> list[float]:
    for attempt in range(MAX_429_RETRIES + 1):
        try:
            response = client.models.embed_content(model=EMBEDDING_MODEL, contents=chunk.text)
            return response.embeddings[0].values
        except ClientError as e:
            if getattr(e, "code", None) != 429 or attempt == MAX_429_RETRIES:
                raise RuntimeError(f"Embedding failed for chunk {chunk.id!r}: {e}") from e
            time.sleep(BASE_BACKOFF_SECONDS * (2 ** attempt))
    raise AssertionError("unreachable")


def embed_chunks(chunks: list[Chunk], client) -> np.ndarray:
    vectors = []
    for chunk in chunks:
        vectors.append(_embed_with_retry(client, chunk))
    return np.array(vectors, dtype=np.float32)


def save_vectors(vectors: np.ndarray, data_dir: Path) -> None:
    data_dir.mkdir(parents=True, exist_ok=True)
    np.save(data_dir / "vectors.npy", vectors)


def save_metadata(chunks: list[Chunk], data_dir: Path) -> None:
    data_dir.mkdir(parents=True, exist_ok=True)
    with open(data_dir / "metadata.jsonl", "w") as f:
        for chunk in chunks:
            f.write(json.dumps(chunk_to_dict(chunk)) + "\n")


def main() -> None:
    api_key = os.environ.get("GEMINI_API_KEY")
    if not api_key:
        raise RuntimeError("GEMINI_API_KEY environment variable is not set.")

    corpus_dir = REPO_ROOT / "corpus"
    chunks = parse_corpus(corpus_dir)
    if not chunks:
        raise RuntimeError(f"No chunks found under {corpus_dir}.")

    client = genai.Client(api_key=api_key)
    vectors = embed_chunks(chunks, client)

    data_dir = REPO_ROOT / "data"
    save_vectors(vectors, data_dir)
    save_metadata(chunks, data_dir)
    print(f"Embedded {len(chunks)} chunks -> {data_dir}/vectors.npy, {data_dir}/metadata.jsonl")


if __name__ == "__main__":
    main()
```

- [ ] **Step 2: Set `GEMINI_API_KEY` and run against the real corpus**

Run:
```bash
export GEMINI_API_KEY="<your key from aistudio.google.com/apikey>"
python -m src.phase_2_embed
```
Expected: prints `Embedded N chunks -> data/vectors.npy, data/metadata.jsonl` with no exceptions.

**If an embedding call fails with an input-size/token-limit error:** this corpus has a few OpenAPI operations with very large parameter enum lists (e.g. `get_profiles`'s sparse-fieldset parameters in `profiles.json`), which can push a single operation chunk over the embedding model's input limit. If this happens:
1. Note the exact failing chunk `id` in `notes/build-log.md` (Task 9) as a real build incident.
2. In `parse_openapi` (`src/phase_1_parser.py`), truncate oversized enum lists before serializing:
   ```python
   def _truncate_enums(obj, limit=20):
       if isinstance(obj, dict):
           return {k: _truncate_enums(v, limit) for k, v in obj.items()}
       if isinstance(obj, list):
           if len(obj) > limit and all(isinstance(x, str) for x in obj):
               return obj[:limit] + [f"... ({len(obj) - limit} more truncated)"]
           return [_truncate_enums(x, limit) for x in obj]
       return obj
   ```
   Apply `_truncate_enums(block)` to `block` before `json.dumps` in `parse_openapi`, add a `test_parser.py` case asserting a long enum list gets truncated, then re-run this step.

- [ ] **Step 3: Verify output shape matches chunk count**

Run:
```bash
python -c "
import numpy as np, json
vectors = np.load('data/vectors.npy')
with open('data/metadata.jsonl') as f:
    lines = f.readlines()
print(f'vectors shape: {vectors.shape}')
print(f'metadata lines: {len(lines)}')
assert vectors.shape[0] == len(lines)
print('Row counts match.')
"
```
Expected: `Row counts match.` with no assertion error.

- [ ] **Step 4: Commit**

```bash
git add src/phase_2_embed.py
git commit -m "Implement Gemini embedding generation and vector/metadata persistence"
```

(`data/vectors.npy` and `data/metadata.jsonl` are gitignored per Task 1 — not committed.)

---

### Task 5: Implement `phase_3_search.py` (Cosine Similarity Search)

**Files:**
- Create: `src/phase_3_search.py`
- Test: `tests/test_search.py`

**Interfaces:**
- Consumes: nothing from earlier tasks for the tested pure-math functions; `search()` reads `data/vectors.npy` / `data/metadata.jsonl` produced by Task 4 and takes a `client` (google-genai client) as a parameter.
- Produces: `cosine_similarity(query_vec: np.ndarray, matrix: np.ndarray) -> np.ndarray`, `top_k(query_vec, matrix, metadata: list[dict], k: int = 5) -> list[dict]`, `load_vectors(data_dir: Path) -> np.ndarray`, `load_metadata(data_dir: Path) -> list[dict]`, `search(query: str, client, data_dir: Path, k: int = 5) -> list[dict]`, and a `main()` CLI entry point so the script is runnable standalone per the brief ("the script should accept a string query ... and return the top K matching text segments").

- [ ] **Step 1: Write the failing tests**

Create `tests/test_search.py`:

```python
import numpy as np

from src.phase_3_search import cosine_similarity, top_k


def test_cosine_similarity_identical_vector_scores_highest():
    query = np.array([1.0, 0.0, 0.0], dtype=np.float32)
    matrix = np.array([
        [1.0, 0.0, 0.0],
        [0.0, 1.0, 0.0],
    ], dtype=np.float32)

    sims = cosine_similarity(query, matrix)

    assert sims[0] > sims[1]
    assert abs(sims[0] - 1.0) < 1e-6


def test_cosine_similarity_orthogonal_vectors_score_zero():
    query = np.array([1.0, 0.0], dtype=np.float32)
    matrix = np.array([[0.0, 1.0]], dtype=np.float32)

    sims = cosine_similarity(query, matrix)

    assert abs(sims[0]) < 1e-6


def test_top_k_ranks_most_similar_first():
    query = np.array([1.0, 0.0], dtype=np.float32)
    matrix = np.array([
        [0.0, 1.0],
        [0.99, 0.14],
        [-1.0, 0.0],
    ], dtype=np.float32)
    metadata = [
        {"id": "orthogonal"},
        {"id": "near-match"},
        {"id": "opposite"},
    ]

    results = top_k(query, matrix, metadata, k=2)

    assert results[0]["id"] == "near-match"
    assert results[1]["id"] == "orthogonal"
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `python -m pytest tests/test_search.py -v`
Expected: `ModuleNotFoundError: No module named 'src.phase_3_search'`.

- [ ] **Step 3: Implement `src/phase_3_search.py`**

```python
"""Cosine similarity search over stored embeddings."""
import json
import os
import sys
from pathlib import Path

import numpy as np

REPO_ROOT = Path(__file__).resolve().parent.parent
EMBEDDING_MODEL = "gemini-embedding-001"


def cosine_similarity(query_vec: np.ndarray, matrix: np.ndarray) -> np.ndarray:
    query_norm = query_vec / np.linalg.norm(query_vec)
    matrix_norms = matrix / np.linalg.norm(matrix, axis=1, keepdims=True)
    return matrix_norms @ query_norm


def top_k(query_vec: np.ndarray, matrix: np.ndarray, metadata: list[dict], k: int = 5) -> list[dict]:
    sims = cosine_similarity(query_vec, matrix)
    ranked = np.argsort(-sims)[:k]
    return [metadata[i] for i in ranked]


def load_vectors(data_dir: Path) -> np.ndarray:
    path = data_dir / "vectors.npy"
    if not path.exists():
        raise RuntimeError(f"{path} not found — run phase_2_embed.py first.")
    return np.load(path)


def load_metadata(data_dir: Path) -> list[dict]:
    path = data_dir / "metadata.jsonl"
    if not path.exists():
        raise RuntimeError(f"{path} not found — run phase_2_embed.py first.")
    with open(path) as f:
        return [json.loads(line) for line in f]


def search(query: str, client, data_dir: Path, k: int = 5) -> list[dict]:
    matrix = load_vectors(data_dir)
    metadata = load_metadata(data_dir)
    response = client.models.embed_content(model=EMBEDDING_MODEL, contents=query)
    query_vec = np.array(response.embeddings[0].values, dtype=np.float32)
    return top_k(query_vec, matrix, metadata, k)


def main() -> None:
    api_key = os.environ.get("GEMINI_API_KEY")
    if not api_key:
        raise RuntimeError("GEMINI_API_KEY environment variable is not set.")
    if len(sys.argv) < 2:
        raise RuntimeError('Usage: python -m src.phase_3_search "<query>"')

    from google import genai

    client = genai.Client(api_key=api_key)
    data_dir = REPO_ROOT / "data"
    results = search(sys.argv[1], client, data_dir)
    for r in results:
        print(f"[{r['id']}]\n{r['text']}\n")


if __name__ == "__main__":
    main()
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `python -m pytest tests/test_search.py -v`
Expected: 3 passed.

- [ ] **Step 5: Sanity-check against the real embeddings from Task 4**

Run:
```bash
export GEMINI_API_KEY="<your key>"
python -c "
from pathlib import Path
from google import genai
import os
from src.phase_3_search import search
client = genai.Client(api_key=os.environ['GEMINI_API_KEY'])
results = search('What headers are required to authenticate with the Klaviyo API?', client, Path('data'), k=3)
for r in results:
    print(r['id'])
"
```
Expected: top result's `id` references the Klaviyo auth section (`corpus/skills/klaviyo-api.md::Auth` or similar), no exceptions.

- [ ] **Step 6: Commit**

```bash
git add src/phase_3_search.py tests/test_search.py
git commit -m "Implement cosine similarity search over stored embeddings"
```

---

### Task 6: Implement `phase_4_app.py` and Run Verification Milestones

**Files:**
- Create: `src/phase_4_app.py`
- Create: `data/milestone_results.txt` (gitignored scratch file, consumed by Task 8)

**Interfaces:**
- Consumes: `search` from `src.phase_3_search`.
- Produces: `assemble_context(results: list[dict]) -> str`, `answer(question: str, client, data_dir: Path, k: int = 5) -> str`, `main()`.

- [ ] **Step 1: Implement `src/phase_4_app.py`**

```python
"""Terminal Q&A loop: retrieve context, assemble prompt, generate an answer."""
import os
from pathlib import Path

from google import genai

from src.phase_3_search import search

REPO_ROOT = Path(__file__).resolve().parent.parent
GENERATION_MODEL = "gemini-2.5-flash"

PROMPT_TEMPLATE = """You are an expert integration engineer assistant. Use the following verified API documentation fragments to answer the user's question accurately.
---
VERIFIED CONTEXT:
{context}
---
USER QUESTION: {question}
"""


def assemble_context(results: list[dict]) -> str:
    blocks = []
    for r in results:
        if r.get("parent_context"):
            blocks.append(f"{r['parent_context']}\n{r['text']}")
        else:
            blocks.append(r["text"])
    return "\n\n---\n\n".join(blocks)


def answer(question: str, client, data_dir: Path, k: int = 5) -> str:
    results = search(question, client, data_dir, k)
    context = assemble_context(results)
    prompt = PROMPT_TEMPLATE.format(context=context, question=question)
    response = client.models.generate_content(model=GENERATION_MODEL, contents=prompt)
    return response.text


def main() -> None:
    api_key = os.environ.get("GEMINI_API_KEY")
    if not api_key:
        raise RuntimeError("GEMINI_API_KEY environment variable is not set.")

    client = genai.Client(api_key=api_key)
    data_dir = REPO_ROOT / "data"

    print("Living API RAG — ask a question about the Klaviyo/HubSpot docs (Ctrl+C to exit)")
    while True:
        try:
            question = input("\n> ").strip()
        except (KeyboardInterrupt, EOFError):
            print("\nExiting.")
            break
        if not question:
            continue
        print(answer(question, client, data_dir))


if __name__ == "__main__":
    main()
```

- [ ] **Step 2: Run the Context Fragmentation Test milestone and capture output**

Run:
```bash
export GEMINI_API_KEY="<your key>"
python -c "
from pathlib import Path
from google import genai
import os
from src.phase_4_app import answer

client = genai.Client(api_key=os.environ['GEMINI_API_KEY'])
question = 'What are the exact nested required properties inside the profile object payload for the create profile endpoint?'
result = answer(question, client, Path('data'))
with open('data/milestone_results.txt', 'w') as f:
    f.write('=== MILESTONE 1: Context Fragmentation Test ===\n')
    f.write(f'QUESTION: {question}\n\n')
    f.write(f'RAG ANSWER:\n{result}\n')
print(result)
"
```
Expected: the printed answer references the nested `properties`/required fields of the create-profile request body alongside the `POST /api/profiles` endpoint — confirming the chunk wasn't truncated mid-schema. Verify this by reading the output before proceeding.

- [ ] **Step 3: Run the Direct Comparison milestone (plain Gemini vs. RAG) and append output**

Run:
```bash
export GEMINI_API_KEY="<your key>"
python -c "
from pathlib import Path
from google import genai
import os
from src.phase_4_app import answer

client = genai.Client(api_key=os.environ['GEMINI_API_KEY'])
question = 'What are the exact nested required properties inside the profile object payload for the create profile endpoint?'

plain = client.models.generate_content(model='gemini-2.5-flash', contents=question)
rag = answer(question, client, Path('data'))

with open('data/milestone_results.txt', 'a') as f:
    f.write('\n\n=== MILESTONE 2: Direct Comparison ===\n')
    f.write(f'QUESTION: {question}\n\n')
    f.write(f'PLAIN GEMINI (no RAG context):\n{plain.text}\n\n')
    f.write(f'RAG PIPELINE ANSWER:\n{rag}\n')
print('Plain:', plain.text)
print()
print('RAG:', rag)
"
```
Expected: two distinct answers printed; the plain-Gemini answer is generic/hedged or invents parameter names, while the RAG answer names Klaviyo's actual schema fields. Read both before proceeding — this comparison is the evidence Task 8 documents.

- [ ] **Step 4: Commit**

```bash
git add src/phase_4_app.py
git commit -m "Implement terminal Q&A loop with prompt assembly"
```

(`data/milestone_results.txt` is gitignored — it's scratch input for Task 8, not a repo artifact.)

---

### Task 7: Write `notes/rag-primer.md`

**Files:**
- Create: `notes/rag-primer.md`

**Interfaces:**
- Consumes: no code interfaces — references concrete values from Tasks 1–6 (chunk counts, model names, file names) as "In this project" callouts.

- [ ] **Step 1: Write the primer**

Create `notes/rag-primer.md`, pitched at the same "200-level, no ML background assumed" altitude as `/Users/ericsalerno/Documents/llm-learning/nanogpt-scifi/notes/llm-primer.md`, with a cross-link header table matching that project's pattern (linking to `build-log.md` and `pipeline-notes.md`). Cover, as separate modules, each closed with an "In this project" box tying the concept to a real number/choice from this repo:

1. **What is RAG, and why not just prompt the model?** — the hallucination problem, grounding answers in retrieved documents.
2. **The chunking trap** — why naive fixed-size splitting breaks structured docs; this project's operation/section-level chunking with parent-context stitching (reference the real chunk count from Task 3's Step 5 sanity check, and name `POST /api/profiles` as a concrete OpenAPI example and `## Manage Profiles` as a concrete Markdown example).
3. **Embeddings** — turning text into vectors; name `gemini-embedding-001` and the actual vector dimensionality observed in `data/vectors.npy.shape` from Task 4.
4. **Cosine similarity** — the math, in plain language, with the formula from `project-brief.md`; explain why it's dot product of normalized vectors.
5. **Retrieval + prompt assembly** — how `top_k` results become the `VERIFIED CONTEXT` block; reference the actual prompt template from `phase_4_app.py`.
6. **Generation** — how `gemini-2.5-flash` uses the assembled prompt; reference the two milestones' real results from `data/milestone_results.txt` (Task 6) as concrete before/after evidence.

- [ ] **Step 2: Commit**

```bash
git add notes/rag-primer.md
git commit -m "Add notes/rag-primer.md: 200-level explainer of this RAG pipeline"
```

---

### Task 8: Write `notes/pipeline-notes.md`

**Files:**
- Create: `notes/pipeline-notes.md`

**Interfaces:**
- Consumes: `data/milestone_results.txt` (Task 6's raw transcripts) as source material for the Results section.

- [ ] **Step 1: Write the technical report**

Create `notes/pipeline-notes.md`, pitched at the same rigor/audience as `/Users/ericsalerno/Documents/llm-learning/nanogpt-scifi/notes/pipeline-notes.md` (technical reviewers, working knowledge assumed). Sections:

1. **Abstract** — one paragraph: what was built, the corpus (real chunk count from Task 3), the two verification results in one sentence each.
2. **Motivation** — why hand-rolled RAG instead of a framework; the specific chunking trap this project tests.
3. **Methodology** — corpus construction (source: `agentic-example`, exactly which files, per Task 2), chunking algorithm (operation/section-level with parent-context stitching, per Task 3 — describe the actual regex-boundary algorithm), embedding (`gemini-embedding-001`, per-chunk calls, per Task 4), retrieval (cosine similarity over the full matrix, no ANN index, per Task 5), generation (`gemini-2.5-flash`, prompt template, per Task 6).
4. **Results** — reproduce the actual transcripts from `data/milestone_results.txt` verbatim for both milestones, with a paragraph of analysis under each explaining what the transcript demonstrates about chunking fidelity.
5. **Limitations** — no ANN index (linear scan doesn't scale past this corpus size), no HubSpot OpenAPI JSON (skill markdown only for that platform, per the design spec's documented asymmetry), single embedding call per query with no caching.

- [ ] **Step 2: Commit**

```bash
git add notes/pipeline-notes.md
git commit -m "Add notes/pipeline-notes.md: methodology and milestone results"
```

---

### Task 9: Write `notes/build-log.md`

**Files:**
- Create: `notes/build-log.md`

**Interfaces:**
- Consumes: `git log` history from Tasks 1–8 as the source record of what was actually done and in what order.

- [ ] **Step 1: Gather the real commit history**

Run: `git log --format='%h %s' --reverse`
Use this as the factual backbone for the chronological entries below — don't invent steps that didn't happen.

- [ ] **Step 2: Write the build log**

Create `notes/build-log.md`, matching the chronological, process-focused style of `/Users/ericsalerno/Documents/llm-learning/nanogpt-scifi/notes/build-log.md`. One entry per task (1–8), each covering: what was built, any real decision points (e.g., the HubSpot OpenAPI JSON gap discovered during spec review, whether the Task 4 oversized-chunk contingency was actually triggered and how it was resolved if so), and what the verification step showed. Do not fabricate incidents that didn't occur — if Task 4's contingency step was never needed, say so plainly rather than omitting or inventing one.

- [ ] **Step 3: Commit**

```bash
git add notes/build-log.md
git commit -m "Add notes/build-log.md: chronological build record"
```

---

### Task 10: Write README.md and Push to GitHub

**Files:**
- Create: `README.md`
- Modify: none

**Interfaces:**
- Consumes: the finished repo structure and `notes/` docs from all prior tasks.

- [ ] **Step 1: Write `README.md`**

Create `README.md` at repo root with: a project pitch (adapted from `project-brief.md`'s overview), the architecture diagram from `docs/superpowers/specs/2026-07-05-rag-pipeline-design.md`'s Data Flow section, a quickstart (`venv` → `pip install -r requirements.txt` → set `GEMINI_API_KEY` → run phases in order: `python -m src.phase_2_embed` then `python -m src.phase_4_app`), a `pytest tests/ -v` note (no credentials required), and a "Read more" section linking to `notes/rag-primer.md`, `notes/build-log.md`, and `notes/pipeline-notes.md` — same cross-linking pattern as `nanogpt-scifi`'s README.

- [ ] **Step 2: Commit**

```bash
git add README.md
git commit -m "Add README with architecture overview and quickstart"
```

- [ ] **Step 3: Add the GitHub remote and push**

Run:
```bash
git remote add origin https://github.com/ericthebigsal/rag-pipeline.git
git push -u origin main
```
Expected: push succeeds; `git remote -v` shows `origin` pointing at `ericthebigsal/rag-pipeline.git`.

- [ ] **Step 4: Verify on GitHub**

Run: `gh repo view ericthebigsal/rag-pipeline --json name,visibility,pushedAt`
Expected: returns the repo's metadata with a recent `pushedAt` timestamp, confirming the push landed.

---

## Post-Plan Verification

- [ ] `python -m pytest tests/ -v` passes with 8 tests (5 parser + 3 search), no network access required.
- [ ] `python -m src.phase_2_embed` (with `GEMINI_API_KEY` set) regenerates `data/vectors.npy` and `data/metadata.jsonl` from a clean checkout.
- [ ] `python -m src.phase_4_app` runs interactively and answers the Context Fragmentation Test question correctly.
- [ ] `github.com/ericthebigsal/rag-pipeline` shows the full commit history and is publicly viewable.
