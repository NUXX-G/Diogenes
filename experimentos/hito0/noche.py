"""Pruebas de noche con el piloto de verdad. Solo ventanas de la lista; si Brave cambia o alguien mueve el ratón, se para todo."""
from __future__ import annotations

import asyncio, ctypes, json, os, re, sys, time
from ctypes import wintypes as w
from pathlib import Path

sys.path.insert(0, os.getcwd())
import httpx
from core import privacy
privacy.silence()
from core.pilot import Pilot, Rules, View
from core.pilot_brain import OllamaBrain
from hands.pilot_windows import WindowsBody

HERE = Path(__file__).parent
BRAVE = HERE / "brave.json"
u = ctypes.WinDLL("user32"); k = ctypes.WinDLL("kernel32")
k.SetThreadExecutionState(0x80000003)  # despierto mientras viva este proceso
WANTED = {"calculatorapp.exe": "calc.exe", "applicationframehost.exe": "calc.exe", "mspaint.exe": "mspaint.exe", "charmap.exe": "charmap.exe"}


def brave():
    """Identificador y si está minimizada, de las ventanas visibles de Brave. Sin títulos."""
    import psutil
    pids = {p.pid for p in psutil.process_iter(["name"]) if (p.info["name"] or "").lower() == "brave.exe"}
    out = {}
    @ctypes.WINFUNCTYPE(w.BOOL, w.HWND, w.LPARAM)
    def visit(h, _):
        pid = w.DWORD(); u.GetWindowThreadProcessId(h, ctypes.byref(pid))
        if pid.value in pids and u.IsWindowVisible(h) and u.GetWindowTextLengthW(h) > 0: out[str(h)] = bool(u.IsIconic(h))
        return True
    u.EnumWindows(visit, 0)
    return out


def brave_ok():
    return not BRAVE.is_file() or json.loads(BRAVE.read_text()) == brave()


def locked():
    d = u.OpenInputDesktop(0, False, 0x0100)
    if not d: return True
    u.CloseDesktop(d); return False


class Night(WindowsBody):
    allowed: frozenset[str] = frozenset()

    def _front(self):
        return next((x for x in self._windows.list_windows() if x.exe_name in self.allowed and not u.IsIconic(x.hwnd)), None)

    def _look(self, image):
        if not brave_ok(): sys.exit("PARO TODO: ha cambiado una ventana de Brave")
        if locked(): sys.exit("PARO TODO: la pantalla está bloqueada")
        return super()._look(image)


def brain(model, sight=""):
    client = httpx.AsyncClient(timeout=300, trust_env=False)
    async def chat(body):
        r = await client.post("http://127.0.0.1:11434/api/chat", json=body); r.raise_for_status()
        return r.json()["message"]["content"]
    return OllamaBrain(chat, model, sight)


def launch(body, allowed):
    async def go(name):
        key = next((e for e in allowed if e.split(".")[0][:4] in name.lower() or name.lower()[:4] in e), None)
        if key is None: return "Esa app no está permitida esta noche."
        os.startfile(WANTED.get(key, key)); return "Abierta."
    return go


class NoOwner:
    pass


def close_all(body, before):
    for x in body._windows.list_windows():
        if x.exe_name in body.allowed and x.hwnd not in before:
            u.PostMessageW(w.HWND(x.hwnd), 0x10, 0, 0)
    time.sleep(1.2)


async def one(model, exe, task, check, *, sight="", steps=14, seconds=120):
    body = Night(None, ("brave.exe",))
    body.allowed = frozenset([exe])
    body._launch = launch(body, body.allowed)
    before = {x.hwnd for x in body._windows.list_windows()}
    os.startfile(WANTED[exe]); time.sleep(3.0)
    win = body._front()
    if win is not None and exe == C and u.GetForegroundWindow() == win.hwnd:
        for combo in ((0x12, 0x31), (0x1B,)):  # alt+1: Estándar; esc: a cero
            for k2 in combo: u.keybd_event(k2, 0, 0, 0)
            for k2 in reversed(combo): u.keybd_event(k2, 0, 2, 0)
            time.sleep(0.5)
    if win is None: return {"t": task, "ok": None, "msg": "no se abrió"}
    log = []
    pilot = Pilot(body, brain(model, sight), rules=Rules(("brave.exe",)), ask=None, max_steps=steps, max_seconds=seconds,
                  on_step=lambda p: log.append(f"{p.move.kind}:{p.move.target or p.move.text}{'' if p.changed else '(=)'}"))
    try:
        out = await pilot.run(task)
        view = await body.look(image=False)
        ok = bool(check(view))
        res = {"t": task, "ok": ok, "dice": out.done, "s": round(out.seconds, 1), "msg": out.message[:110], "pasos": log[-14:], "ve": " | ".join(view.texts)[:120]}
    except Exception as e:
        res = {"t": task, "ok": False, "msg": f"{type(e).__name__}: {e}"[:200], "pasos": log}
    close_all(body, before)
    return res


def shows(value):
    def check(v):
        t = [x.replace(chr(160), "").replace(".", "") for x in v.texts]
        shown = any(re.search(rf"muestra {re.escape(value)}$", x.strip()) for x in t)
        done = any(re.search(r"expresi.n es .*(=|cuadrado|ra.z)", x) for x in t)
        return shown and done
    return check


def has(*words):
    return lambda v: all(any(w2.lower() in f"{c.name} {c.value}".lower() for c in v.controls) or any(w2.lower() in x.lower() for x in v.texts) for w2 in words)


def st(name, state, role=None):
    return lambda v: any(name.lower() in c.name.lower() and state in c.state for c in v.controls)


def val(name, value):
    return lambda v: any(name.lower() in c.name.lower() and value.lower() in (c.value or "").lower() for c in v.controls)


C, M, P = "calculatorapp.exe", "charmap.exe", "mspaint.exe"
APPS = [(M, "Activa la vista avanzada", st("Vista avanzada", "marcado")), (M, "Escribe ABC en el cuadro Caracteres para copiar", val("Caracteres para copiar", "ABC")),
        (M, "Escribe hola en Caracteres para copiar", val("Caracteres para copiar", "hola")), (M, "Pon la fuente Arial", val("Fuente", "Arial")), (M, "Elige la fuente Courier New", val("Fuente", "Courier New")),
        (P, "Elige la herramienta Texto", st("Texto", "marcado")), (P, "Elige la herramienta Lápiz", st("Lápiz", "marcado")), (P, "Elige el Borrador", st("Borrador", "marcado")), (P, "Abre el menú Archivo", has("Guardar como")),
        (P, "Abre el menú Ver y deja que se vean sus opciones", lambda v: any("regla" in c.name.lower() for c in v.controls)),
        (C, "Cambia la calculadora al modo Científica", lambda v: any(c.name.lower() == "pi" for c in v.controls)), (C, "Cambia la calculadora al modo Programador", lambda v: any("hexadecimal" in f"{c.name}".lower() for c in v.controls))]
CALC = [("Suma 5 más 5 en la calculadora", "10"), ("Calcula 12 por 7", "84"), ("Calcula 144 entre 12", "12"), ("Calcula 13 por 0", "0"),
        ("Calcula 4 entre 4", "1"), ("Calcula 100 menos 37", "63"), ("Suma 25 más 17", "42"), ("Calcula 9 por 9", "81"),
        ("Cuánto es 1000 menos 1", "999"), ("Calcula el cuadrado de 8", "64"), ("Calcula la raíz cuadrada de 49", "7"), ("Calcula 3 más 4 por 2 pulsando en ese orden", "14")]


_one = k.CreateMutexW(None, True, "diogenes_noche")
if ctypes.get_last_error() == 183 or k.GetLastError() == 183: sys.exit("PARO: ya hay otra prueba en marcha")


async def main():
    if sys.argv[1] == "apunta":
        BRAVE.write_text(json.dumps(brave())); print("ventanas de Brave apuntadas:", len(brave()), "bloqueada:", locked()); return
    if not brave_ok() or locked(): sys.exit("PARO")
    if sys.argv[1] == "calc":
        for m in sys.argv[2:]:
            R = []
            for t, v in CALC:
                r = await one(m, "calculatorapp.exe", t, shows(v)); R.append(r); print(json.dumps(r, ensure_ascii=False), flush=True)
            T = [r["s"] for r in R if "s" in r]
            print(f"## {m[-45:]}: {sum(r['ok'] is True for r in R)}/{len(R)} bien · dice hecho sin serlo: {sum(bool(r.get('dice')) and not r['ok'] for r in R)} · bien pero no lo reconoce: {sum(r['ok'] is True and not r.get('dice') for r in R)} · mediana {sorted(T)[len(T)//2] if T else 0} s", flush=True)
    if sys.argv[1] == "apps":
        for m in sys.argv[2:]:
            R = []
            for exe, t, check in APPS:
                r = await one(m, exe, t, check); R.append(r); print(json.dumps(r, ensure_ascii=False), flush=True)
            print(f"## APPS {m[-45:]}: {sum(r['ok'] is True for r in R)}/{len(R)} bien · hecho falso: {sum(bool(r.get('dice')) and not r['ok'] for r in R)}", flush=True)


asyncio.run(main())
