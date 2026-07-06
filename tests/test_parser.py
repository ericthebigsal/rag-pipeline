import json
from pathlib import Path

from src.phase_1_parser import parse_openapi, parse_markdown, parse_corpus, MAX_CHUNK_CHARS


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


def test_openapi_resolves_schema_ref_inline(tmp_path):
    spec = {
        "paths": {
            "/api/profiles": {
                "post": {
                    "summary": "Create Profile",
                    "description": "Upsert a profile.",
                    "parameters": [],
                    "requestBody": {
                        "required": True,
                        "content": {
                            "application/vnd.api+json": {
                                "schema": {"$ref": "#/components/schemas/ProfileCreateQuery"}
                            }
                        },
                    },
                    "responses": {},
                }
            }
        },
        "components": {
            "schemas": {
                "ProfileCreateQuery": {
                    "type": "object",
                    "required": ["data"],
                    "properties": {"data": {"type": "object"}},
                }
            }
        },
    }
    path = write(tmp_path, "profiles.json", json.dumps(spec))

    chunks = parse_openapi(path)

    assert len(chunks) == 1
    chunk = chunks[0]
    # The resolved schema's actual content must be inlined, not a bare $ref pointer.
    assert "$ref" not in chunk.text
    body = json.loads(chunk.text)
    resolved_schema = body["requestBody"]["content"]["application/vnd.api+json"]["schema"]
    assert resolved_schema["required"] == ["data"]
    assert resolved_schema["properties"]["data"]["type"] == "object"


def test_openapi_ref_cycle_does_not_infinite_loop(tmp_path):
    spec = {
        "paths": {
            "/api/collections": {
                "get": {
                    "summary": "List Collection",
                    "description": "",
                    "parameters": [],
                    "responses": {
                        "200": {
                            "description": "OK",
                            "content": {
                                "application/json": {
                                    "schema": {"$ref": "#/components/schemas/SchemaA"}
                                }
                            },
                        }
                    },
                }
            }
        },
        "components": {
            "schemas": {
                "SchemaA": {
                    "type": "object",
                    "properties": {"related": {"$ref": "#/components/schemas/SchemaB"}},
                },
                "SchemaB": {
                    "type": "object",
                    "properties": {"back": {"$ref": "#/components/schemas/SchemaA"}},
                },
            }
        },
    }
    path = write(tmp_path, "collections.json", json.dumps(spec))

    # Must terminate promptly rather than hang on the mutually-referential cycle.
    chunks = parse_openapi(path)

    assert len(chunks) == 1
    body = json.loads(chunks[0].text)
    schema_a = body["responses"]["200"]["content"]["application/json"]["schema"]
    assert schema_a["properties"]["related"]["type"] == "object"
    schema_b_inlined = schema_a["properties"]["related"]
    # The cyclic occurrence (A -> B -> A) must be left as an unresolved $ref marker.
    assert schema_b_inlined["properties"]["back"] == {"$ref": "#/components/schemas/SchemaA"}


def test_openapi_ref_chain_deeper_than_max_depth_leaves_bare_ref(tmp_path):
    """A long acyclic $ref chain (A -> B -> C -> D -> E) must stop resolving
    once the default max_depth (hop count) is exceeded, leaving the schema
    at the boundary as a bare unresolved $ref rather than expanding forever.
    """
    spec = {
        "paths": {
            "/api/chained": {
                "get": {
                    "summary": "Chained",
                    "description": "",
                    "parameters": [],
                    "responses": {
                        "200": {
                            "description": "OK",
                            "content": {
                                "application/json": {
                                    "schema": {"$ref": "#/components/schemas/SchemaA"}
                                }
                            },
                        }
                    },
                }
            }
        },
        "components": {
            "schemas": {
                "SchemaA": {"type": "object", "properties": {"next": {"$ref": "#/components/schemas/SchemaB"}}},
                "SchemaB": {"type": "object", "properties": {"next": {"$ref": "#/components/schemas/SchemaC"}}},
                "SchemaC": {"type": "object", "properties": {"next": {"$ref": "#/components/schemas/SchemaD"}}},
                "SchemaD": {"type": "object", "properties": {"next": {"$ref": "#/components/schemas/SchemaE"}}},
                "SchemaE": {"type": "object", "properties": {"leaf": {"type": "string"}}},
            }
        },
    }
    path = write(tmp_path, "chained.json", json.dumps(spec))

    chunks = parse_openapi(path)

    assert len(chunks) == 1
    body = json.loads(chunks[0].text)
    schema = body["responses"]["200"]["content"]["application/json"]["schema"]
    # Root ref (hop 1) resolves to SchemaA's actual content.
    assert schema["type"] == "object"
    # Walk down the resolved hops: A -> B -> C -> D each get inlined...
    node = schema
    for _ in range(3):
        node = node["properties"]["next"]
        assert node["type"] == "object"
    # ...but the hop that would resolve SchemaD -> SchemaE exceeds the
    # default max_depth, so SchemaE is left as a bare unresolved $ref.
    node = node["properties"]["next"]
    assert node == {"$ref": "#/components/schemas/SchemaE"}


def test_openapi_oversized_block_gets_truncated(tmp_path):
    """A shallow but very wide resolved schema (many substantial sibling
    properties, not a long $ref chain) must be truncated to MAX_CHUNK_CHARS
    with a clear truncation marker appended, as a last-resort size cap.
    """
    wide_properties = {
        f"field_{i}": {
            "type": "string",
            "description": "x" * 200,
        }
        for i in range(60)
    }
    spec = {
        "paths": {
            "/api/wide": {
                "post": {
                    "summary": "Wide",
                    "description": "",
                    "parameters": [],
                    "requestBody": {
                        "content": {
                            "application/json": {
                                "schema": {"$ref": "#/components/schemas/WideSchema"}
                            }
                        }
                    },
                    "responses": {},
                }
            }
        },
        "components": {
            "schemas": {
                "WideSchema": {"type": "object", "properties": wide_properties},
            }
        },
    }
    path = write(tmp_path, "wide.json", json.dumps(spec))

    chunks = parse_openapi(path)

    assert len(chunks) == 1
    text = chunks[0].text
    assert len(text) < MAX_CHUNK_CHARS + 200  # bounded (truncated text + marker), not runaway
    assert "[truncated: schema too large to fully inline" in text
    # The truncated body itself must be at most MAX_CHUNK_CHARS chars before the marker.
    marker_index = text.index("\n... [truncated:")
    assert marker_index == MAX_CHUNK_CHARS


def test_openapi_truncation_prioritizes_request_body_over_parameters(tmp_path):
    """Regression test for the bug where a large `parameters` array serialized
    before `requestBody` could consume the entire MAX_CHUNK_CHARS budget,
    silently dropping the requestBody schema (the actual payload contents)
    from the truncated chunk before it ever got serialized.

    Construct `parameters` alone large enough to blow the truncation budget,
    with a `requestBody` containing distinguishing "required" content. After
    the fix (requestBody/responses ordered before parameters, compact JSON),
    the marker content from requestBody must survive truncation.
    """
    wide_parameters = [
        {
            "name": f"fields.param_{i}",
            "in": "query",
            "description": "x" * 200,
            "schema": {"type": "string", "enum": [f"value_{j}" for j in range(20)]},
        }
        for i in range(60)
    ]
    spec = {
        "paths": {
            "/api/profiles": {
                "post": {
                    "summary": "Create Profile",
                    "description": "Upsert a profile.",
                    "parameters": wide_parameters,
                    "requestBody": {
                        "content": {
                            "application/vnd.api+json": {
                                "schema": {"$ref": "#/components/schemas/ProfileCreateQuery"}
                            }
                        }
                    },
                    "responses": {},
                }
            }
        },
        "components": {
            "schemas": {
                "ProfileCreateQuery": {
                    "type": "object",
                    "required": ["some_marker_field"],
                    "properties": {"some_marker_field": {"type": "object"}},
                }
            }
        },
    }
    path = write(tmp_path, "profiles.json", json.dumps(spec))

    chunks = parse_openapi(path)

    assert len(chunks) == 1
    text = chunks[0].text

    # Sanity check: the parameters array alone is indeed large enough to have
    # consumed the whole truncation budget if it had been serialized first.
    params_only_size = len(json.dumps(wide_parameters))
    assert params_only_size > MAX_CHUNK_CHARS

    # The truncation marker confirms this chunk did in fact get truncated.
    assert "[truncated: schema too large to fully inline" in text
    # But requestBody's distinguishing content must have survived truncation
    # because requestBody/responses are serialized before parameters.
    assert '"required": ["some_marker_field"]' in text or '"required":["some_marker_field"]' in text
    assert "some_marker_field" in text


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


def test_duplicate_headings_get_unique_ids(tmp_path):
    content = (
        "# Title\n\n"
        "## Setup\n\n"
        "### Step\n\nfirst variant\n\n"
        "### Step\n\nsecond variant\n\n"
        "## Setup\n\nduplicate top-level section\n"
    )
    path = write(tmp_path, "duplicates.md", content)

    chunks = parse_markdown(path)
    ids = [c.id for c in chunks]

    assert len(ids) == len(set(ids))
    step_chunks = [c for c in chunks if "::Setup::Step" in c.id]
    assert len(step_chunks) == 2
    assert step_chunks[0].id != step_chunks[1].id
    assert any("first variant" in c.text for c in step_chunks)
    assert any("second variant" in c.text for c in step_chunks)


def test_no_chunk_is_empty(tmp_path):
    corpus = tmp_path / "corpus"
    (corpus / "klaviyo-openapi").mkdir(parents=True)
    (corpus / "skills").mkdir(parents=True)
    spec = {"paths": {"/api/profiles": {"get": {"summary": "List", "description": "", "parameters": [], "responses": {}}}}}
    (corpus / "klaviyo-openapi" / "profiles.json").write_text(json.dumps(spec))
    (corpus / "skills" / "klaviyo-api.md").write_text("## Auth\n\nheaders here\n")

    chunks = parse_corpus(corpus)

    assert all(c.text.strip() for c in chunks)


def test_openapi_method_whitelist_excludes_non_method_keys(tmp_path):
    """Verify that non-HTTP-method keys in a path item are excluded by the whitelist."""
    spec = {
        "paths": {
            "/api/test": {
                "get": {
                    "summary": "Test Get",
                    "description": "A get operation",
                    "parameters": [],
                    "responses": {"200": {"description": "Success"}},
                },
                "servers": {  # Not an HTTP method; should be skipped
                    "url": "https://api.example.com"
                },
                "x-internal": {  # Vendor extension; should be skipped
                    "version": "1.0"
                }
            }
        }
    }
    path = write(tmp_path, "test.json", json.dumps(spec))

    chunks = parse_openapi(path)

    # Should only have 1 chunk from the GET operation
    assert len(chunks) == 1
    chunk = chunks[0]
    assert chunk.format == "openapi"
    assert chunk.parent_context == "GET /api/test"
    # Verify the excluded keys are not referenced as operations
    assert "servers" not in chunk.parent_context
    assert "x-internal" not in chunk.parent_context
