"""Prototipo del hito 0: mirar → decidir → actuar → comprobar, en una sola ventana. Se para si alguien mueve el ratón."""
import base64, ctypes, io, json, os, re, sys, time, urllib.request
from ctypes import wintypes as w

ctypes.windll.shcore.SetProcessDpiAwareness(2)
import mss
import uiautomation as uia
from PIL import Image, ImageChops

u = ctypes.windll.user32
OP = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def chat(model, text, image=None, n=200, ctx=8192):
    msg = {"role": "user", "content": text}
    if image is not None:
        if image.size[0] > 1280: image = image.resize((1280, int(1280 * image.size[1] / image.size[0])), Image.LANCZOS)
        b = io.BytesIO(); image.save(b, "PNG"); msg["images"] = [base64.b64encode(b.getvalue()).decode()]
    body = {"model": model, "stream": False, "keep_alive": "10m", "think": False, "messages": [msg], "options": {"temperature": 0, "num_ctx": ctx, "num_predict": n, "num_thread": 6}}
    r = urllib.request.Request("http://127.0.0.1:11434/api/chat", json.dumps(body).encode(), {"Content-Type": "application/json"})
    t = time.time(); d = json.load(OP.open(r, timeout=240)); return d["message"]["content"], time.time() - t


last = None
def pos():
    p = w.POINT(); u.GetCursorPos(ctypes.byref(p)); return p.x, p.y
def guard():
    if last and max(abs(pos()[0] - last[0]), abs(pos()[1] - last[1])) > 25: sys.exit("PARO: alguien ha movido el ratón")
def click(x, y):
    global last
    guard(); u.SetCursorPos(int(x), int(y)); last = pos(); time.sleep(0.08)
    u.mouse_event(2, 0, 0, 0, 0); time.sleep(0.07); u.mouse_event(4, 0, 0, 0, 0)


def rect(h):
    r = w.RECT(); u.GetWindowRect(h, ctypes.byref(r)); return r.left, r.top, r.right - r.left, r.bottom - r.top
def shot(h):
    if u.GetForegroundWindow() != h: front(h)
    if u.GetForegroundWindow() != h: sys.exit("PARO: la ventana no está delante")
    x, y, a, b = rect(h)
    with mss.MSS() as m: s = m.grab({"left": x, "top": y, "width": a, "height": b})
    return Image.frombytes("RGB", s.size, s.rgb), (x, y, a, b)
def front(h):
    u.keybd_event(0x12, 0, 0, 0); u.SetForegroundWindow(h); u.keybd_event(0x12, 0, 2, 0); time.sleep(0.6)
def changed(a, b):
    if a.size != b.size: return 1.0
    d = ImageChops.difference(a.convert("L").resize((200, 200)), b.convert("L").resize((200, 200))); return sum(1 for p in d.getdata() if p > 25) / 40000
def wins(): return {x.NativeWindowHandle: x for x in uia.GetRootControl().GetChildren() if x.Name}
def opens(cmd, want, wait=40):
    before = set(wins()); os.startfile(cmd); end = time.time() + wait
    while time.time() < end:
        time.sleep(1)
        for h, x in wins().items():
            if h not in before and re.search(want, x.Name, re.I): time.sleep(2.5); return h, x
    sys.exit(f"no aparece {want}")


def estable(h, wait=60):
    prev, _ = shot(h); same = 0; end = time.time() + wait
    while time.time() < end:
        time.sleep(1.5); im, r = shot(h)
        same = same + 1 if changed(prev, im) < 0.02 else 0
        prev = im
        if same >= 3 and sum(1 for p in im.convert("L").resize((100, 100)).getdata() if p > 60) > 150: break
    return im, r


def controls(x):
    L = []
    for c, _ in uia.WalkControl(x, maxDepth=14):
        if c.ControlTypeName in ("ButtonControl", "MenuItemControl", "ListItemControl", "TabItemControl", "EditControl") and c.Name and not c.IsOffscreen:
            L.append(c)
    return L[:80]


def app(models):
    for m in models:
        for task, expect in (("suma 5 más 5", "10"), ("calcula 12 por 7", "84"), ("calcula 144 entre 12", "12")):
            h, x = opens("calc.exe", "Calculadora"); C = controls(x); L = "\n".join(f"{i}. {c.Name}" for i, c in enumerate(C, 1)); t = time.time()
            names = [c.Name for c in C if not re.search(r"minimizar|maximizar|cerrar|restaurar", c.Name, re.I)]
            ej = json.dumps(["Tres", "Menos", "Uno", "Cero", "Es igual a"], ensure_ascii=False)
            a, _ = chat(m, "Manejas un ordenador. En la ventana Calculadora hay estos botones: " + ", ".join(names) + f". Tarea: {task}. Responde SOLO con un JSON: la lista de NOMBRES de botones que hay que pulsar, en orden, cifra a cifra y acabando en Es igual a. Ejemplo para 3 menos 10: {ej}", n=120)
            f = re.search(r"\[.*?\]", a, re.S); ids = []
            for n in json.loads(f[0]) if f else []:
                k = next((i for i, c in enumerate(C, 1) if c.Name.lower() == str(n).lower()), 0); ids.append(k)
            for i in ids:
                if i: C[i - 1].GetInvokePattern().Invoke(); time.sleep(0.08)
            time.sleep(0.4)
            shown = next((c.Name for c, _ in uia.WalkControl(x, maxDepth=14) if c.AutomationId == "CalculatorResults"), "?")
            ok = re.sub(r"\D", "", shown) == expect
            print(f"  {m[-40:]:40} {task:22} {'BIEN' if ok else 'MAL'}  {shown!r}  {time.time()-t:.1f}s  {[C[i-1].Name for i in ids if 0<i<=len(C)]}", flush=True)
            x.GetWindowPattern().Close(); time.sleep(1)


def juego(models):
    ya = [(k, v) for k, v in wins().items() if re.search("papers", v.Name, re.I) and v.ClassName.startswith("Unity")]
    h, x = ya[0] if ya else opens("steam://rungameid/239030", "papers", 70)
    front(h); time.sleep(3)
    im, r = estable(h); print("ventana", x.Name, im.size, "controles accesibles:", len(controls(x)))
    for m in models:
        d, t = chat(m, "Describe en una frase qué pantalla de qué juego es y enumera los botones o textos que se pueden pulsar.", im, 160); print(f"  {m[-40:]} VE ({t:.1f}s): {d[:420]}", flush=True)
        a, t = chat(m, 'Locate the button that opens the game settings/options in this game menu. Output its click point in JSON: {"x": X, "y": Y} with 0-1000 coordinates.', im, 60)
        n = [float(v) for v in re.findall(r"-?\d+(?:\.\d+)?", a)][:2]; print(f"  SEÑALA ajustes: {a[:60]!r} ({t:.1f}s)", flush=True)
        if len(n) == 2:
            click(r[0] + n[0] / 1000 * r[2], r[1] + n[1] / 1000 * r[3]); time.sleep(2.5)
            im2, _ = shot(h); c = changed(im, im2); d, _ = chat(m, "¿Qué pantalla de juego es esta? ¿Es la de ajustes u opciones? Contesta en una frase.", im2, 80)
            print(f"  DESPUÉS: cambia {c:.0%} · {d[:220]}", flush=True)
            u.keybd_event(0x1B, 0, 0, 0); u.keybd_event(0x1B, 0, 2, 0); time.sleep(2); im, r = shot(h)
    im.resize((640, int(640 * im.size[1] / im.size[0]))).save(sys.argv[2] + "/juego.png")
    u.PostMessageW(h, 0x10, 0, 0)


{"app": app, "juego": juego}[sys.argv[1]](sys.argv[3:])
