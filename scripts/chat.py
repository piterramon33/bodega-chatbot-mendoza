"""Console chat simulator.

    python scripts/chat.py            # uses the API keys in .env
    python scripts/chat.py --offline  # no keys: hash embedder + sentence picker
"""
import argparse
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--offline", action="store_true", help="run without any API key")
    args = ap.parse_args()
    if args.offline:
        os.environ["OFFLINE"] = "1"
        os.environ.setdefault("INDEX_DIR", str(Path("data") / "chroma-offline"))

    # Chroma and the API client are heavy imports: minutes on a busy PC, with nothing on screen
    print("Cargando el bot... Si la PC está ocupada puede tardar varios minutos.", flush=True)
    start = time.time()

    from app.channels.console import run
    from app.config import get_settings
    from app.services import build_engine

    print(f"Librerías listas ({time.time() - start:.0f} s). Abriendo el índice...", flush=True)
    engine = build_engine(get_settings())
    print(f"Listo ({time.time() - start:.0f} s).\n", flush=True)
    run(engine)


if __name__ == "__main__":
    main()
