# Project Brief: "Living API" RAG From Scratch

**Target Environment:** Local terminal development with Python 3.10+ and Gemini API.

---

## 1. Project Overview & Target Domain

This project builds a **syntax-aware Retrieval-Augmented Generation (RAG) system from scratch** without using high-level frameworks like LangChain or LlamaIndex.

The problem domain is **Automated API Documentation Retrieval**. It targets structured Markdown and OpenAPI JSON/YAML specifications for Martech and Data tools (e.g., Klaviyo, HubSpot). The goal is to provide an LLM or an engineering agent with precise context about endpoints, JSON schema payloads, and authentication mechanics without breaking structural dependencies during text chunking.

---

## 2. Core Architecture (The "No-Framework" Stack)

To deeply understand RAG, you will implement the core components yourself using standard Python libraries, NumPy, and direct Google GenAI SDK calls:

* **Ingestion Pipe:** Custom Python parser to handle structural markdown/JSON boundaries.


* **Vector Compute:** `google-genai` SDK for generating dense embeddings via `text-embedding-004`.
* **Vector Store:** Local, lightweight vector storage using a flat **NumPy matrix (`.npy`)** for vector indexing and a **JSON line file (`.jsonl`)** for tracking associated metadata.
* **Retrieval Engine:** Custom **Cosine Similarity** math written using NumPy.
* **Generation Generation:** `google-genai` SDK using `gemini-2.5-flash` or `gemini-2.5-pro` with a custom-engineered context payload window.

---

## 3. Implementation Phases

```
phase_1_parser.py  ──►  phase_2_embed.py  ──►  phase_3_search.py  ──►  phase_4_app.py
(Structural Chunking)   (Gemini API Storage)   (Cosine Similarity)    (Terminal Interface)

```

### Phase 1: Syntax-Aware Chunking (`phase_1_parser.py`)

* **The Trap:** Standard character-count splitters break JSON parameters away from their primary endpoints.


* **Your Task:** Write a custom Python parser that splits files based on Markdown headers (`##`, `###`) or parses OpenAPI JSON objects into self-contained operational blocks (e.g., holding the path, method, and request body together).


* **Output:** A list of structural string chunks ready for embedding.

### Phase 2: Generating and Storing Embeddings (`phase_2_embed.py`)

* Initialize the Google GenAI SDK.
* Iterate through your custom chunks and send them to the embedding model:
```python
# Target Model: text-embedding-004
response = client.models.embed_content(
    model="text-embedding-004",
    contents=text_chunk
)
embedding = response.embeddings[0].values

```


* Save the float arrays into a NumPy matrix binary file (`vectors.npy`).
* Save matching IDs, source file references, and raw text context to a `metadata.jsonl` file where line indices match your matrix rows perfectly.

### Phase 3: Vector Math Matcher (`phase_3_search.py`)

* Write a pure Python/NumPy function to calculate **Cosine Similarity** between an incoming query vector $A$ and your stored database matrix $B$:

$$\text{Similarity} = \frac{A \cdot B}{\|A\| \|B\|}$$


* The script should accept a string query, embed it on the fly using `text-embedding-004`, compute the similarity across the entire matrix, sort the indices descending, and return the top $K$ matching text segments from your metadata file.

### Phase 4: Context Generation Loop (`phase_4_app.py`)

* Build a simple interactive loop in your terminal.
* **Prompt Assembly:** Inject retrieved API blocks directly into a system prompt wrapper:
```text
You are an expert integration engineer assistant. Use the following verified API documentation fragments to answer the user's question accurately. 
---
VERIFIED CONTEXT:
{RETRIEVED_CHUNKS_HERE}
---
USER QUESTION: {USER_QUERY}

```


* Pass the complete payload to `gemini-2.5-flash` for an immediate, hallucination-resistant answer.



---

## 4. Local Verification & Portfolio Milestones

To prove this works in a portfolio, test it against these baseline challenges:

1. **The Context Fragmentation Test:** Ask a question like *"What are the exact nested required properties inside the profile object payload for the create profile endpoint?"*. Verify that your system retrieves the parent endpoint details alongside the payload schema instead of truncating them mid-way.


2. **The Direct Comparison:** Run a raw query directly against Gemini without RAG context, then run it *with* your RAG context. Document the specific difference in API parameter naming precision to highlight the value of your system.
