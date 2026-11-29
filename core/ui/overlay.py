"""El personaje: una tinaja con ojos en una esquina, siempre encima, que enseña qué está pasando.

Proceso aparte con tkinter (sin dependencias). Lee estados JSON por la entrada y escribe por la salida lo que el usuario
teclea o contesta. Dibujo propio; no copia a ningún otro personaje.
"""

from __future__ import annotations

import json
import queue
import secrets
import sys
import threading
import time
from typing import Any

KEY = "#010203"  # color que Windows hace transparente
CLAY, DARK, RIM = "#b9673c", "#7c3f22", "#d98a5a"
COLORS = {
    "reposo": "#d9d2c5", "escuchando": "#5fb3ff", "pensando": "#f2c14e", "accion": "#f2c14e", "confirmar": "#ff8c42",
    "error": "#e5484d", "hecho": "#5fd08a", "parado": "#e5484d",
}  # fmt: skip
SHOW_SECONDS = {"hecho": 6, "error": 8, "parado": 3}
WIDTH, HEIGHT = 340, 250


def send(**event: Any) -> None:
    sys.stdout.write(json.dumps(event) + "\n")
    sys.stdout.flush()


class Overlay:
    def __init__(self) -> None:
        import tkinter as tk

        self.root = tk.Tk()
        self.root.title("Diogenes")
        self.root.overrideredirect(True)
        self.root.attributes("-topmost", True)
        if sys.platform == "win32":
            self.root.attributes("-transparentcolor", KEY)
        x = self.root.winfo_screenwidth() - WIDTH - 12
        y = self.root.winfo_screenheight() - HEIGHT - 56
        self.root.geometry(f"{WIDTH}x{HEIGHT}+{x}+{y}")
        self.canvas = tk.Canvas(self.root, width=WIDTH, height=HEIGHT, bg=KEY, highlightthickness=0)
        self.canvas.pack()
        self.entry = tk.Entry(
            self.root, font=("Segoe UI", 11), relief="flat", bg="#26211d", fg="#f5efe6", insertbackground="#f5efe6"
        )
        self.entry.bind("<Return>", self._typed)
        self.entry.bind("<Escape>", lambda _e: self._hide_entry())
        self.canvas.bind("<Button-1>", self._click)
        self.canvas.bind("<B1-Motion>", self._drag)
        self.canvas.bind("<Button-3>", lambda _e: send(ev="escucha"))
        self.state, self.text, self.since = "reposo", "", time.monotonic()
        self.blink = 0.0
        self.grab = (0, 0)
        self.inbox: queue.Queue[dict[str, Any] | None] = queue.Queue()
        threading.Thread(target=self._read, daemon=True).start()
        self._tick()

    def _read(self) -> None:
        for line in sys.stdin:
            try:
                self.inbox.put(json.loads(line))
            except ValueError:
                continue
        self.inbox.put(None)  # core se ha ido

    def _tick(self) -> None:
        while not self.inbox.empty():
            message = self.inbox.get_nowait()
            if message is None:
                self.root.destroy()
                return
            if message.get("cmd") == "mostrar":
                self._show_entry()
            elif message.get("cmd") == "estado":
                self.state = str(message.get("estado", "reposo"))
                self.text = str(message.get("texto", ""))[:220]
                self.since = time.monotonic()
        if time.monotonic() - self.since > SHOW_SECONDS.get(self.state, 1e9):
            self.state, self.text = "reposo", ""
        self._draw()
        self.root.after(80, self._tick)

    def _draw(self) -> None:
        c, now = self.canvas, time.monotonic()
        c.delete("all")
        cx, cy = WIDTH - 62, HEIGHT - 78
        bob = 2 if self.state in ("pensando", "accion") and int(now * 4) % 2 else 0
        cy -= 6 if self.state == "hecho" and now - self.since < 0.6 and int(now * 8) % 2 else bob
        c.create_oval(cx - 40, HEIGHT - 16, cx + 40, HEIGHT - 6, fill="#1c1815", outline="")
        c.create_oval(cx - 46, cy - 48, cx + 46, cy + 62, fill=CLAY, outline=DARK, width=3)
        c.create_arc(cx - 46, cy - 10, cx + 46, cy + 62, start=200, extent=140, style="arc", outline=DARK, width=2)
        c.create_oval(cx - 34, cy - 56, cx + 34, cy - 30, fill=RIM, outline=DARK, width=3)
        c.create_oval(cx - 27, cy - 51, cx + 27, cy - 35, fill="#1c1815", outline="")
        if now > self.blink + 0.15 and secrets.randbelow(50) == 0:
            self.blink = now
        closed = now - self.blink < 0.15
        look = {"escuchando": -3, "confirmar": -4, "pensando": int(now * 2) % 3 * 3 - 3}.get(self.state, 0)
        for ex in (cx - 17, cx + 17):
            if closed:
                c.create_line(ex - 9, cy, ex + 9, cy, fill=DARK, width=3)
            else:
                c.create_oval(ex - 11, cy - 12, ex + 11, cy + 10, fill="#f5efe6", outline=DARK, width=2)
                c.create_oval(ex - 5 + look, cy - 6, ex + 5 + look, cy + 4, fill=COLORS.get(self.state, "#333"))
                c.create_oval(ex - 2 + look, cy - 3, ex + 2 + look, cy + 1, fill="#1c1815")
        mouth = {"hecho": (200, 140), "error": (20, 140), "parado": (20, 140)}.get(self.state, (230, 80))
        c.create_arc(cx - 14, cy + 12, cx + 14, cy + 32, start=mouth[0], extent=mouth[1], style="arc", width=3)
        self._bubble(now)

    def _bubble(self, now: float) -> None:
        text = self.text
        if self.state in ("pensando", "accion"):
            text = f"{text}\n{now - self.since:.0f} s"
        elif self.state == "escuchando":
            text = text or "Te escucho."
        if not text:
            return
        c = self.canvas
        label = c.create_text(
            18, HEIGHT - 150, text=text, anchor="sw", width=WIDTH - 60, font=("Segoe UI", 10), fill="#f5efe6"
        )
        x0, y0, x1, y1 = c.bbox(label)
        extra = 30 if self.state == "confirmar" else 0
        if extra:
            c.move(label, 0, -extra)
            y0 -= extra
        box = c.create_rectangle(
            x0 - 10, y0 - 8, x1 + 10, y1 + 8, fill="#26211d", outline=COLORS.get(self.state, "#555"), width=2
        )
        c.tag_lower(box, label)
        if extra:
            for tag, caption, color, x in (("si", "Sí", "#2f7d4f", x0), ("no", "No", "#8f2f33", x0 + 80)):
                c.create_rectangle(x, y1 - 24, x + 70, y1 + 2, fill=color, outline="", tags=tag)
                c.create_text(x + 35, y1 - 11, text=caption, fill="white", tags=tag, font=("Segoe UI", 10, "bold"))

    def _click(self, event: Any) -> None:
        self.grab = (event.x, event.y)
        tags = {
            t
            for item in self.canvas.find_overlapping(event.x, event.y, event.x, event.y)
            for t in self.canvas.gettags(item)
        }
        if self.state == "confirmar" and tags & {"si", "no"}:
            # una pregunta recién salida no se contesta con un clic que ya iba de camino
            if time.monotonic() - self.since > 0.6:
                send(ev="respuesta", si="si" in tags)
                self.state, self.text = "reposo", ""
        elif event.y > HEIGHT - 140 and event.x > WIDTH - 120:
            self._show_entry()

    def _drag(self, event: Any) -> None:
        x = self.root.winfo_x() + event.x - self.grab[0]
        y = self.root.winfo_y() + event.y - self.grab[1]
        self.root.geometry(f"+{x}+{y}")

    def _show_entry(self) -> None:
        self.entry.place(x=8, y=HEIGHT - 44, width=WIDTH - 130, height=30)
        self.root.focus_force()
        self.entry.focus_set()

    def _hide_entry(self) -> None:
        self.entry.delete(0, "end")
        self.entry.place_forget()

    def _typed(self, _event: Any) -> None:
        text = self.entry.get().strip()
        self._hide_entry()
        if text:
            send(ev="texto", texto=text)


def main() -> int:
    Overlay().root.mainloop()
    return 0


if __name__ == "__main__":
    sys.exit(main())
