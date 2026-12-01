"""Re-index /docs (run it after editing the documents).

    python scripts/ingest.py [--offline]
"""
import argparse
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--offline", action="store_true")
    if ap.parse_args().offline:
        os.environ["OFFLINE"] = "1"
        os.environ.setdefault("INDEX_DIR", str(Path("data") / "chroma-offline"))

    from app.config import get_settings
    from app.rag.retriever import Rag

    s = get_settings()
    n = Rag(s).ingest()
    print(f"{n} chunks from {s.docs_dir} indexed with {s.embed_model} into {s.index_dir}")


if __name__ == "__main__":
    main()
