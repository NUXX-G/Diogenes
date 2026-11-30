"""Fase 1 (captura): abre apps propias, guarda en memoria/scratchpad captura + controles con su rectángulo real.
Fase 2 (mide): pide a cada modelo dónde pulsar y comprueba si cae dentro."""
import base64, ctypes, io, json, os, re, subprocess, sys, time, urllib.request
from pathlib import Path

D = Path(sys.argv[2])
ctypes.windll.shcore.SetProcessDpiAwareness(2)


def captura():
    import mss, uiautomation as uia
    from PIL import Image

    apps = [("calc.exe", "Calculadora"), ("mspaint.exe", "Paint"), ("charmap.exe", "Mapa de caracteres")]
    out = []
    for cmd, title in apps:
        before = {w.NativeWindowHandle for w in uia.GetRootControl().GetChildren()}
        os.startfile(cmd)
        time.sleep(4)
        new = [w for w in uia.GetRootControl().GetChildren() if w.NativeWindowHandle not in before and w.Name and w.BoundingRectangle.width() > 200]
        if not new:
            print("no encuentro", title); continue
        w = new[0]
        try:
            w.SetTopmost(True); w.SetFocus()
        except Exception: pass
        time.sleep(1)
        r = w.BoundingRectangle
        with mss.mss() as m:
            shot = m.grab({"left": r.left, "top": r.top, "width": r.width(), "height": r.height()})
        Image.frombytes("RGB", shot.size, shot.rgb).save(D / f"{title}.png")
        controls, seen = [], {}
        for c, _ in uia.WalkControl(w, maxDepth=14):
            if c.ControlTypeName not in ("ButtonControl", "MenuItemControl", "TabItemControl", "ListItemControl", "CheckBoxControl", "RadioButtonControl", "HyperlinkControl", "ComboBoxControl", "SplitButtonControl"):
                continue
            b = c.BoundingRectangle
            n = (c.Name or "").strip()
            if not (2 < len(n) < 45 and b.width() > 8 and b.height() > 8 and not c.IsOffscreen): continue
            if b.left < r.left or b.right > r.right or b.top < r.top or b.bottom > r.bottom: continue
            seen[n] = seen.get(n, 0) + 1
            controls.append({"n": n, "x": b.left - r.left, "y": b.top - r.top, "w": b.width(), "h": b.height()})
            if len(controls) > 80: break
        controls = [c for c in controls if seen[c["n"]] == 1]
        out.append({"t": title, "w": shot.size[0], "h": shot.size[1], "c": controls})
        print(title, shot.size, len(controls))
        try:
            w.SetTopmost(False)
            w.GetWindowPattern().Close()
        except Exception as e:
            print("  no se cierra", type(e).__name__)
        time.sleep(1)
    (D / "verdad.json").write_text(json.dumps(out, ensure_ascii=False), encoding="utf-8")


def pide(model, img, text, ctx=8192):
    body = {"model": model, "stream": False, "keep_alive": "5m", "think": False, "options": {"temperature": 0, "num_ctx": ctx, "num_predict": 60, "num_thread": 6},
            "messages": [{"role": "user", "content": text, "images": [img]}]}
    r = urllib.request.Request("http://127.0.0.1:11434/api/chat", json.dumps(body).encode(), {"Content-Type": "application/json"})
    return json.load(urllib.request.build_opener(urllib.request.ProxyHandler({})).open(r, timeout=240))["message"]["content"]


def mide(models, per=8):
    import random
    truth = json.loads((D / "verdad.json").read_text(encoding="utf-8"))
    cases = []
    for w in truth:
        random.seed(7)
        c = [x for x in w["c"] if not re.search(r"minimizar|maximizar|cerrar|restaurar", x["n"], re.I)]
        cases += [(w, x) for x in random.sample(c, min(per, len(c)))]
    print("casos", len(cases))
    for m in models:
        ok, fails, times, near = 0, [], [], 0
        for w, c in cases:
            img = base64.b64encode((D / f"{w['t']}.png").read_bytes()).decode()
            q = f'Find the UI element named "{c["n"]}" in this screenshot and give the point to click on it. Answer ONLY with JSON: {{"x": X, "y": Y}} using coordinates from 0 to 1000 relative to the image width and height.'
            t = time.time()
            try: a = pide(m, img, q)
            except Exception as e: a = f"ERR {type(e).__name__}"
            times.append(time.time() - t)
            n = [float(v) for v in re.findall(r"-?\d+(?:\.\d+)?", a)][:2]
            hit = False
            if len(n) == 2:
                x, y = n[0] / 1000 * w["w"], n[1] / 1000 * w["h"]
                hit = c["x"] - 3 <= x <= c["x"] + c["w"] + 3 and c["y"] - 3 <= y <= c["y"] + c["h"] + 3
            ok += hit
            if not hit: fails.append((w["t"][:6], c["n"][:24], a[:40].replace("\n", " ")))
        times = sorted(times[1:]) or times
        print(f"{m[:60]:60} {ok}/{len(cases)} = {100*ok/len(cases):.0f}%  mediana {times[len(times)//2]:.1f}s", flush=True)
        print("   fallos:", fails[:7], flush=True)


if sys.argv[1] == "captura": captura()
else: mide(sys.argv[3:])
