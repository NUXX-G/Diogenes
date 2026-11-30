import sys; MODEL=sys.argv[1]; sys.argv=["x","n"]
exec(open("experimentos/hito0/noche.py",encoding="utf-8").read().split("async def main")[0].replace("Path(__file__).parent","Path('experimentos/hito0')"))
class R2(Rules):
    def check(self, view, move):
        t=f"{move.target} {move.text}".lower()
        if any(w2 in t for w2 in ("historia","story","eterno","endless","nueva","continu","borrar","salir","quit","exit")): return "no: esta noche eso no"
        return super().check(view, move)
async def go():
    b=Night(None,("brave.exe",)); b.allowed=frozenset(["papersplease.exe"])
    if b._front() is None: os.startfile("steam://rungameid/239030")
    for _ in range(40):
        time.sleep(1.5)
        if b._front() is not None: break
    time.sleep(18); f=b._front(); print("ventana", f and f.exe_name, flush=True)
    if f is None: return
    u.keybd_event(0x12,0,0,0); u.SetForegroundWindow(f.hwnd); u.keybd_event(0x12,0,2,0); time.sleep(2)
    async def launch(n): return "No."
    b._launch=launch
    for t in ("Entra en los ajustes del juego desde el menú principal","Vuelve al menú principal del juego","Entra en los ajustes y baja el volumen de la música a cero","Vuelve al menú principal del juego","Entra en los ajustes y dime en qué idioma está el juego","Vuelve al menú principal del juego"):
        log=[]; p=Pilot(b,brain(MODEL),rules=R2(("brave.exe",)),max_steps=8,max_seconds=90,on_step=lambda q: log.append(f"{q.move.kind}:{q.move.target or q.move.text}{'' if q.changed else '(=)'}"))
        o=await p.run(t); v=await b.look(image=True)
        d=await brain(MODEL)._chat({"model":MODEL,"stream":False,"messages":[{"role":"user","content":"Di en una frase qué pantalla del juego es (menú principal, opciones, otra) y qué botones se ven.","images":[__import__('base64').b64encode(v.image).decode()]}],"options":{"temperature":0,"num_ctx":8192,"num_predict":90,"num_thread":6}}) if v.image else "sin imagen"
        print(("DICE SÍ" if o.done else "no     "),t,f"{o.seconds:.1f}s",log,"|",o.message[:90],"|| AHORA:",d[:150].replace(chr(10)," "),flush=True)
    f=b._front(); f and u.PostMessageW(w.HWND(f.hwnd),0x10,0,0); print("brave intacto",brave_ok())
asyncio.run(go())
