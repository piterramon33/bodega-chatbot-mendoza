"""Build assets/demo.gif, the animated conversation shown in the README.

    python scripts/make_demo_gif.py --record   # talk to the real bot (needs .env keys), save the transcript
    python scripts/make_demo_gif.py            # draw the GIF from the saved transcript (no keys needed)

Recording uses a throwaway database and index, and a fixed "today", so the booking dates in the demo stay valid.
Drawing needs Pillow (in requirements-dev.txt) and the Segoe UI fonts on Windows, or DejaVu Sans elsewhere.
"""
from __future__ import annotations

import argparse
import json
import sys
import tempfile
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

TRANSCRIPT = ROOT / "assets" / "demo_conversation.json"
GIF = ROOT / "assets" / "demo.gif"
DEMO_TODAY = date(2026, 12, 1)

SCRIPT = [
    "hola",
    "¿Cuánto sale el Malbec Reserva 2021?",
    "¿Tienen Syrah?",
    "Quiero reservar una visita",
    "Ana Gómez",
    "la clásica",
    "el 18/12",
    "somos 2",
    "2615551234",
    "sí",
]


# --- recording -----------------------------------------------------------
def record() -> None:
    from app.config import get_settings
    from app.services import build_engine

    # On Windows Chroma keeps its files open until exit, so the temp folder may not be removable yet.
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        # Own database and index: the demo never touches data/ (and is not blocked if it is locked).
        settings = get_settings().with_(db_path=Path(tmp) / "demo.db", index_dir=Path(tmp) / "chroma")
        engine = build_engine(settings, notifier=lambda text: None)
        engine.today = lambda: DEMO_TODAY
        turns = []
        for text in SCRIPT:
            reply = engine.handle("telegram", "demo-user", text)
            print(f"> {text}\n{reply.text}\n")
            turns.append({"user": text, "bot": reply.text, "intent": reply.intent})
    TRANSCRIPT.parent.mkdir(exist_ok=True)
    TRANSCRIPT.write_text(json.dumps(turns, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
    print(f"saved {TRANSCRIPT.relative_to(ROOT)}")


# --- drawing -------------------------------------------------------------
W, H = 440, 780
HEADER, FOOTER = 66, 56
PAD, GAP, BUBBLE_PAD = 14, 10, 11
MAX_BUBBLE = int(W * 0.78)

BG = (244, 239, 233)
WINE = (109, 26, 54)
USER_BG = (234, 214, 222)
BOT_BG = (255, 255, 255)
TEXT = (34, 30, 32)
MUTED = (120, 110, 115)
WHITE = (255, 255, 255)


def _font(names: list[str], size: int):
    from PIL import ImageFont

    for name in names:
        for folder in (Path("C:/Windows/Fonts"), Path("/usr/share/fonts/truetype/dejavu")):
            if (folder / name).exists():
                return ImageFont.truetype(str(folder / name), size)
    return ImageFont.load_default(size)


class Fonts:
    def __init__(self):
        self.body = _font(["segoeui.ttf", "DejaVuSans.ttf"], 16)
        self.small = _font(["segoeui.ttf", "DejaVuSans.ttf"], 13)
        self.title = _font(["segoeuib.ttf", "DejaVuSans-Bold.ttf"], 17)
        self.emoji = _font(["seguiemj.ttf", "DejaVuSans.ttf"], 15)


def _is_emoji(ch: str) -> bool:
    cp = ord(ch)
    return cp >= 0x1F000 or 0x2600 <= cp <= 0x27BF


def _runs(text: str):
    """Split a line into (is_emoji, chunk) runs; variation selectors are dropped."""
    out: list[tuple[bool, str]] = []
    for ch in text.replace("\ufe0f", ""):
        e = _is_emoji(ch)
        if out and out[-1][0] == e:
            out[-1] = (e, out[-1][1] + ch)
        else:
            out.append((e, ch))
    return out


def _width(text: str, font, fonts: Fonts) -> float:
    return sum((fonts.emoji if e else font).getlength(chunk) for e, chunk in _runs(text))


def _draw_line(draw, x: float, y: float, text: str, font, fill, fonts: Fonts) -> None:
    for e, chunk in _runs(text):
        if e:
            draw.text((x, y + 5), chunk, font=fonts.emoji, embedded_color=True)
            x += fonts.emoji.getlength(chunk)
        else:
            draw.text((x, y), chunk, font=font, fill=fill)
            x += font.getlength(chunk)


def _wrap(text: str, font, width: int, fonts: Fonts) -> list[str]:
    lines: list[str] = []
    for para in text.split("\n"):
        if not para.strip():
            lines.append("")
            continue
        cur = ""
        for word in para.split(" "):
            trial = f"{cur} {word}".strip()
            if _width(trial, font, fonts) <= width or not cur:
                cur = trial
            else:
                lines.append(cur)
                cur = word
        lines.append(cur)
    while lines and not lines[-1]:
        lines.pop()
    return lines


class Bubble:
    def __init__(self, text: str, mine: bool, fonts: Fonts, typing: bool = False):
        self.mine = mine
        inner = MAX_BUBBLE - 2 * BUBBLE_PAD
        self.lines: list[tuple[str, object, tuple]] = []
        for para in text.split("\n"):
            source = para.startswith("📄")  # the "📄 Fuente: …" line is smaller and grey
            font = fonts.small if source else fonts.body
            for line in _wrap(para, font, inner, fonts) or [""]:
                self.lines.append((line, font, MUTED if source or typing else TEXT))
        self.line_h = 22
        self.w = int(max((_width(t, f, fonts) for t, f, _ in self.lines), default=0)) + 2 * BUBBLE_PAD
        self.h = len(self.lines) * self.line_h + 2 * BUBBLE_PAD - 4

    def draw(self, draw, y: int, fonts: Fonts) -> None:
        x = W - PAD - self.w if self.mine else PAD
        draw.rounded_rectangle((x, y, x + self.w, y + self.h), radius=14,
                               fill=USER_BG if self.mine else BOT_BG)
        ty = y + BUBBLE_PAD - 3
        for text, font, fill in self.lines:
            _draw_line(draw, x + BUBBLE_PAD, ty, text, font, fill, fonts)
            ty += self.line_h


def _frame(bubbles: list[Bubble], fonts: Fonts):
    from PIL import Image, ImageDraw

    img = Image.new("RGB", (W, H), BG)
    d = ImageDraw.Draw(img)
    # Messages, bottom-aligned like a chat: older ones scroll off the top.
    total = sum(b.h + GAP for b in bubbles)
    y = min(HEADER + PAD, H - FOOTER - PAD - total)
    for b in bubbles:
        if y + b.h > HEADER:
            b.draw(d, y, fonts)
        y += b.h + GAP
    # Header and input bar are drawn last so they cover scrolled-off bubbles.
    d.rectangle((0, 0, W, HEADER), fill=WINE)
    d.ellipse((PAD, 13, PAD + 40, 53), fill=(150, 60, 90))
    d.text((PAD + 20, 33), "🍷", font=fonts.emoji, embedded_color=True, anchor="mm")
    d.text((PAD + 52, 14), "Bodega Ejemplo Los Andes", font=fonts.title, fill=WHITE)
    d.text((PAD + 52, 38), "asistente virtual · demo con datos ficticios", font=fonts.small, fill=(235, 210, 220))
    d.rectangle((0, H - FOOTER, W, H), fill=(250, 248, 246))
    d.rounded_rectangle((PAD, H - FOOTER + 10, W - PAD, H - 10), radius=18, fill=WHITE, outline=(225, 218, 214))
    d.text((PAD + 16, H - FOOTER / 2), "Escribí un mensaje…", font=fonts.body, fill=MUTED, anchor="lm")
    return img


def render() -> None:
    turns = json.loads(TRANSCRIPT.read_text(encoding="utf-8"))
    fonts = Fonts()
    frames, durations = [], []
    shown: list[Bubble] = []

    def add(bubbles, ms):
        frames.append(_frame(bubbles, fonts))
        durations.append(ms)

    add(shown, 900)
    for turn in turns:
        shown.append(Bubble(turn["user"], True, fonts))
        add(shown, 1100)
        add(shown + [Bubble("escribiendo…", False, fonts, typing=True)], 700)
        shown.append(Bubble(turn["bot"], False, fonts))
        add(shown, min(1600 + 28 * len(turn["bot"]), 5000))
    durations[-1] = 4500

    GIF.parent.mkdir(exist_ok=True)
    pal = [f.quantize(colors=128, method=2) for f in frames]  # 2 = fast octree
    pal[0].save(GIF, save_all=True, append_images=pal[1:], duration=durations, loop=0, optimize=True)
    print(f"saved {GIF.relative_to(ROOT)}: {len(frames)} frames, {GIF.stat().st_size // 1024} KB")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--record", action="store_true", help="talk to the real bot and save the transcript first")
    args = parser.parse_args()
    if args.record:
        record()
    render()
