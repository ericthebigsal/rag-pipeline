"""Terminal Q&A loop: retrieve context, assemble prompt, generate an answer."""
import os
from pathlib import Path

from dotenv import load_dotenv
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
    load_dotenv()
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
