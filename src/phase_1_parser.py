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


def _resolve_refs(obj, schemas: dict, seen: frozenset = frozenset()):
    """Recursively inline $ref pointers against components/schemas."""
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
