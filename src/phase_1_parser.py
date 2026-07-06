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


_HTTP_METHODS = {"get", "put", "post", "delete", "options", "head", "patch", "trace"}

_SCHEMA_REF_PREFIX = "#/components/schemas/"

# Last-resort cap on serialized chunk size (chars). Schemas that are shallow
# but very wide (e.g. a oneOf enumeration of many substantial variants) can
# blow past the depth limit's protection; this bounds the final text length.
MAX_CHUNK_CHARS = 6000

# Max number of $ref hops to follow in a single resolution path. This is
# distinct from `seen`, which prevents revisiting the same schema name
# (cycle guard); `max_depth` bounds how many hops deep we'll go even through
# an acyclic but very long chain of unrelated schemas. A depth of 4 is
# enough to reach the 2-3 levels of nesting that matter for real endpoint
# schemas (Query -> ResourceObject -> Attributes) while stopping runaway
# expansion through wide/deep unrelated schema graphs.
_DEFAULT_MAX_DEPTH = 4


def _resolve_refs(obj, schemas: dict, seen: frozenset = frozenset(), depth: int = 0, max_depth: int = _DEFAULT_MAX_DEPTH):
    """Recursively inline $ref pointers against components/schemas.

    `seen` guards against cycles (revisiting the same schema name in the
    current path). `depth` counts how many $ref hops have been followed in
    the current path and is independent of `seen`; once `depth` reaches
    `max_depth`, further $refs are left unresolved as the original
    `{"$ref": "..."}` dict rather than expanded.
    """
    if isinstance(obj, dict):
        if set(obj.keys()) == {"$ref"} and obj["$ref"].startswith(_SCHEMA_REF_PREFIX):
            name = obj["$ref"][len(_SCHEMA_REF_PREFIX):]
            if name in seen or name not in schemas or depth >= max_depth:
                return obj
            return _resolve_refs(schemas[name], schemas, seen | {name}, depth + 1, max_depth)
        return {k: _resolve_refs(v, schemas, seen, depth, max_depth) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_resolve_refs(v, schemas, seen, depth, max_depth) for v in obj]
    return obj


def parse_openapi(path: Path) -> list[Chunk]:
    spec = json.loads(path.read_text())
    source_file = str(path)
    schemas = spec.get("components", {}).get("schemas", {})
    chunks: list[Chunk] = []
    for api_path, methods in spec.get("paths", {}).items():
        if not isinstance(methods, dict):
            continue
        for method, operation in methods.items():
            if method.lower() not in _HTTP_METHODS:
                continue
            if not isinstance(operation, dict):
                continue
            block = {
                "summary": operation.get("summary", ""),
                "description": operation.get("description", ""),
                "requestBody": _resolve_refs(operation.get("requestBody", {}), schemas),
                "responses": _resolve_refs(operation.get("responses", {}), schemas),
                "parameters": _resolve_refs(operation.get("parameters", []), schemas),
            }
            parent_context = f"{method.upper()} {api_path}"
            # Compact (non-pretty-printed) JSON: this text is only ever consumed
            # as embedding input / prompt-assembly context, never displayed or
            # re-parsed for human readability, and indent=2 inflates size ~6.6x
            # for deeply-nested resolved schemas with no benefit. Keys above are
            # ordered so requestBody/responses (the payload/response schemas)
            # serialize before parameters, so if MAX_CHUNK_CHARS truncation still
            # has to kick in for some operation, it drops the less-critical
            # parameter details rather than the request/response body content.
            text = json.dumps(block)
            if len(text) > MAX_CHUNK_CHARS:
                original_len = len(text)
                text = (
                    f"{text[:MAX_CHUNK_CHARS]}\n"
                    f"... [truncated: schema too large to fully inline, {original_len} total characters]"
                )
            chunks.append(Chunk(
                id=f"{source_file}::{parent_context}",
                source_file=source_file,
                format="openapi",
                parent_context=parent_context,
                text=text,
            ))
    return chunks


_H2 = re.compile(r"^## (.+)$", re.MULTILINE)
_H3 = re.compile(r"^### (.+)$", re.MULTILINE)


def parse_markdown(path: Path) -> list[Chunk]:
    text = path.read_text()
    source_file = str(path)
    chunks: list[Chunk] = []
    seen_ids: set[str] = set()

    def make_unique_id(candidate: str) -> str:
        if candidate not in seen_ids:
            seen_ids.add(candidate)
            return candidate
        n = 2
        while f"{candidate}::{n}" in seen_ids:
            n += 1
        unique = f"{candidate}::{n}"
        seen_ids.add(unique)
        return unique

    h2_matches = list(_H2.finditer(text))
    if not h2_matches:
        stripped = text.strip()
        if stripped:
            chunks.append(Chunk(
                id=make_unique_id(f"{source_file}::0"),
                source_file=source_file,
                format="markdown",
                parent_context=None,
                text=stripped,
            ))
        return chunks

    intro = text[:h2_matches[0].start()].strip()
    if intro:
        chunks.append(Chunk(
            id=make_unique_id(f"{source_file}::intro"),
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
                id=make_unique_id(f"{source_file}::{heading}"),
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
                id=make_unique_id(f"{source_file}::{heading}::{sub_heading}"),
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
