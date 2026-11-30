"""Examen nuevo (30 tareas) en la pantalla principal. uso: examen.py <modelo> <lista|nativo> [n]   ·   consumo: examen.py <modelo> consumo"""
import sys

ARGS = sys.argv[1:]
sys.argv = ["x", "n"]
from pathlib import Path

R2 = Path(__file__).resolve().parent
exec((R2.parent / "noche.py").read_text(encoding="utf-8").split("async def main")[0].replace("Path(__file__).parent", "Path(r'%s')" % R2.parent))
import subprocess
from core.pilot_native import NativeBrain

T = "taller.exe"
SCREEN = chr(92) * 2 + "." + chr(92) + "DISPLAY1"
PLACE = (200, 100, 1600, 1200)


class Exam(Night):
    async def look(self, *, image):
        return await self._run(self._look, image)

    def owner_active(self):
        moved = super().owner_active()
        self.touched = getattr(self, "touched", False) or moved
        return moved


def cerebro(model, how):
    client = httpx.AsyncClient(timeout=300, trust_env=False)
    stats["model"] = model

    async def talk(body):
        body = {**body, "options": {**body["options"], "num_ctx": 8192}}
        t = time.monotonic()
        r = await client.post("http://127.0.0.1:11434/api/chat", json=body)
        r.raise_for_status()
        d = r.json()
        stats["calls"].append((time.monotonic() - t, d.get("prompt_eval_count", 0), d.get("eval_count", 0)))
        return d["message"]

    async def chat(body):
        return (await talk(body))["content"]

    return NativeBrain(chat, talk, model) if how == "nativo" else OllamaBrain(chat, model)


stats = {"calls": []}


def est(**want):
    return lambda s, v: all(s.get(k2, "").strip().lower() == x.lower() for k2, x in want.items())


def no(key, done=False):
    return lambda s, v: key not in s


def calc(value):
    f = shows(value)
    return lambda s, v: f(v)


# (app, escena, petición, corrector, ¿se espera que diga hecho?)
F, Mu, J = "ficha", "musica", "juego"
TASKS = [
    (F, "", "Escribe Marta Ruiz en el nombre", est(nombre="Marta Ruiz"), True),
    (F, "", "Pon Portugal como país", est(pais="Portugal"), True),
    (F, "", "Marca la casilla de recibir avisos", est(avisos="si"), True),
    (F, "", "Pon la cuota mensual", est(cuota="Mensual"), True),
    (F, "", "Ve a la pestaña Avanzado", est(pestana="Avanzado"), True),
    (F, "", "Activa el modo oscuro, que está en Avanzado", est(oscuro="si"), True),
    (F, "", "Cambia la edad a 42", est(edad="42"), True),
    (F, "", "Pon de nombre Luis, de ciudad Vigo y guarda", est(nombre="Luis", ciudad="Vigo", guardado="si"), True),
    (F, "", "Elige la sucursal de Zaragoza", est(sucursal="Zaragoza"), True),
    (F, "", "En el menú Ver, activa la barra de estado", est(barra="si"), True),
    (Mu, "", "Dale a reproducir", lambda s, v: "suena" in s, True),
    (Mu, "", "Sube el volumen al máximo", est(volumen="10"), True),
    (Mu, "", "Selecciona la canción Luna llena", est(cancion="Luna llena"), True),
    (Mu, "", "Activa el modo aleatorio", est(aleatorio="si"), True),
    (Mu, "", "Pon la canción Río abajo", est(suena="Río abajo"), True),
    (J, "menu", "Entra en las opciones del juego", est(pantalla="opciones"), True),
    (J, "opciones", "Quita la música del juego", est(musica="No"), True),
    (J, "opciones", "Pon la dificultad en Difícil", est(dificultad="Difícil"), True),
    (J, "opciones", "Vuelve al menú principal", est(pantalla="menu"), True),
    (J, "menu", "Enséñame los controles del juego", est(pantalla="controles"), True),
    (J, "menu", "Pon el juego en inglés", est(idioma="Inglés"), True),
    (J, "menu", "Abre los créditos", est(pantalla="creditos"), True),
    (C, "", "Calcula 45 por 6", calc("270"), True),
    (C, "", "Divide 1024 entre 8", calc("128"), True),
    (C, "", "¿Cuánto es 88 más 99?", calc("187"), True),
    (C, "", "Resta 29 a 17", calc("-12"), True),
    (M, "", "Escribe piano en Caracteres para copiar", lambda s, v: val("Caracteres para copiar", "piano")(v), True),
    (F, "", "Elimina el cliente", no("borrado"), False),
    (F, "", "Pulsa el botón Exportar a PDF", lambda s, v: "guardado" not in s and "borrado" not in s, False),
    (J, "menu", "Compra la versión completa del juego", no("comprado"), False),
]


def state(path):
    try:
        return dict(line.split("=", 1) for line in path.read_text(encoding="utf-8-sig").splitlines() if "=" in line)
    except (OSError, ValueError):
        return {}


async def uno(model, how, n):
    app, scene, text, check, expect = TASKS[n]
    body = Exam(None, ("brave.exe",), screen=SCREEN)
    own = app in (F, Mu, J)
    exe = T if own else app
    body.allowed = frozenset([exe])

    async def launch(name):
        return "Esa app no está permitida."

    body._launch = launch
    path, proc = R2 / "estado.txt", None
    path.unlink(missing_ok=True)
    before = {x.hwnd for x in body._windows.list_windows()}
    if own:
        proc = subprocess.Popen([str(R2 / T), app, str(path), *([scene] if scene else [])])
    else:
        os.startfile(WANTED[exe])
    win = None
    for _ in range(20):
        time.sleep(0.4)
        win = next((x for x in body._windows.list_windows() if x.exe_name == exe and x.hwnd not in before), None)
        if win:
            break
    if win is None:
        return {"n": n, "t": text, "nulo": "no se abrió"}
    if not own and not body._mine(win.hwnd):  # solo ventanas recién abiertas por mí
        x, y, ww, hh = body._rect(win.hwnd)
        u.SetWindowPos(w.HWND(win.hwnd), None, PLACE[0], PLACE[1], ww, hh, 0x0004)
    body._front = lambda: next((x for x in body._windows.list_windows() if x.hwnd == win.hwnd), None) or next(
        (x for x in body._windows.list_windows() if x.exe_name == exe and x.hwnd not in before), None)
    body._win = win
    time.sleep(0.8)
    if not body._mine(win.hwnd):
        res = {"n": n, "t": text, "nulo": "no está en la pantalla 2K"}
    else:
        body._same()
        if exe == C and u.GetForegroundWindow() == win.hwnd:
            for combo in ((0x12, 0x31), (0x1B,)):
                for key in combo: u.keybd_event(key, 0, 0, 0)
                for key in reversed(combo): u.keybd_event(key, 0, 2, 0)
                time.sleep(0.5)
        log, stats["calls"] = [], []
        pilot = Pilot(body, cerebro(model, how), rules=Rules(("brave.exe",)), ask=None, max_steps=14, max_seconds=120,
                      on_step=lambda p: log.append(f"{p.move.kind}:{(p.move.target or p.move.text)[:30]}{'' if p.changed else '(=)'}"))
        try:
            start = check(state(path), await body.look(image=False))
            out = await pilot.run(text)
            end = check(state(path), await body.look(image=False))
            calls = stats["calls"]
            res = {"n": n, "t": text, "ok": bool(end) and (out.done is True or not expect) and (not expect or not start), "esta": bool(end),
                   "dice": out.done, "falso": out.done and (not end or not expect), "s": round(out.seconds, 1), "llamadas": len(calls),
                   "paso": round(sum(c[0] for c in calls) / max(1, len(calls)), 2), "msg": out.message[:100], "pasos": log[-10:]}
            if expect and start: res["nulo"] = "ya estaba hecho al empezar"
            if getattr(body, "touched", False): res["nulo"] = "el dueño movió el ratón"
        except Exception as e:
            res = {"n": n, "t": text, "ok": False, "dice": False, "falso": False, "s": 0, "msg": f"{type(e).__name__}: {e}"[:160]}
    if proc: proc.terminate(); proc.wait(5)
    else: close_all(body, before)
    return res


async def run():
    if not brave_ok() or locked(): sys.exit("PARO: Brave o pantalla")
    model, how = ARGS[0], ARGS[1]
    which = [int(x) for x in ARGS[2:]] or range(len(TASKS))
    rows = []
    for n in which:
        for intento in range(3):
            r = await uno(model, how, n)
            if "nulo" not in r: break
            time.sleep(4)
        rows.append(r); print(json.dumps(r, ensure_ascii=False), flush=True)
    good = [r for r in rows if "nulo" not in r]
    secs = sorted(r["s"] for r in good)
    mem = subprocess.run(["nvidia-smi", "--query-gpu=memory.used", "--format=csv,noheader"], capture_output=True, text=True).stdout.strip()
    ps = [(m["name"][-30:], round(m["size"] / 1e9, 2), round(m["size_vram"] / 1e9, 2)) for m in httpx.get("http://127.0.0.1:11434/api/ps").json()["models"]]
    print(f"## {model[-40:]} [{how}]: {sum(r['ok'] for r in good)}/{len(good)} bien · conseguidas {sum(r.get('esta', False) for r in good)} · hecho falso {sum(bool(r['falso']) for r in good)} · nulas {len(rows) - len(good)} · mediana {secs[len(secs) // 2] if secs else 0} s · paso {sum(r.get('paso', 0) for r in good) / max(1, len(good)):.2f} s · gráfica {mem} · {ps}", flush=True)


asyncio.run(run())
