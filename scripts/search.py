"""Show the retrieved chunks and their scores for a question (to calibrate MIN_SCORE).

    python scripts/search.py "¿Cuánto sale el Malbec Reserva?"
    python scripts/search.py --offline "¿Se puede ir con perro?"

Ask a few questions the docs answer and a few they don't; set MIN_SCORE between the two groups.
"""
import argparse
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("question", nargs="+")
    ap.add_argument("--offline", action="store_true")
    args = ap.parse_args()
    if args.offline:
        os.environ["OFFLINE"] = "1"
        os.environ.setdefault("INDEX_DIR", str(Path("data") / "chroma-offline"))

    from app.config import get_settings
    from app.rag.retriever import Rag

    s = get_settings()
    rag = Rag(s)
    rag.ensure_index()
    q = " ".join(args.question)
    hits = rag.index.search(rag.embedder.embed([q])[0], k=s.top_k)
    print(f"MIN_SCORE={s.min_score}  ({s.embed_model})")
    for h in hits:
        mark = "✔" if h.score >= s.min_score else "✘"
        print(f"  {mark} {h.score:.3f}  {h.chunk.label}")


if __name__ == "__main__":
    main()
