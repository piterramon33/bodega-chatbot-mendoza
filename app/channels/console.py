"""Console chat simulator: talk to the bot from the terminal, no channel needed."""
from __future__ import annotations

import sys

from app.bot import admin
from app.bot.engine import Engine

HELP = """Comandos del equipo: /reservas · /confirmar N · /rechazar N · /derivaciones
Para cerrar: /salir
Probá: «¿Cuánto sale el Malbec Reserva?», «quiero reservar», «quiero hablar con una persona»."""


def run(engine: Engine, user_id: str = "console-demo") -> None:
    for stream in (sys.stdout, sys.stdin):  # Windows consoles default to cp1252
        try:
            stream.reconfigure(encoding="utf-8")
        except (AttributeError, ValueError):
            pass
    print("🍷 Bodega Ejemplo Los Andes · simulador de chat\n" + HELP + "\n")
    welcome = engine.handle("console", user_id, "/start")
    print("Bot:", welcome.text, "\n")
    engine.delivered(welcome)
    while True:
        try:
            text = input("Vos: ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            break
        if text in {"/salir", "/exit", "/quit"}:
            break
        if staff := admin.handle(engine.store, text):  # here you play both the customer and the staff
            print(f"[equipo] {staff}\n")
            continue
        if text == "/derivaciones":
            for h in engine.store.handoffs():
                print(f"  #{h['id']} {h['reason']} · {h['status']} · {h['last_message']}")
            continue
        reply = engine.handle("console", user_id, text)
        tag = "  [→ derivado a una persona]" if reply.handoff else ""
        print(f"Bot: {reply.text}{tag}\n")
        engine.delivered(reply)
