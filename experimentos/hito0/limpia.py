import sys; sys.argv=["x","n"]
exec(open("experimentos/hito0/noche.py",encoding="utf-8").read().split("async def main")[0].replace("Path(__file__).parent","Path('experimentos/hito0')"))
import uiautomation as uia
b=Night(None,("brave.exe",)); b.allowed=frozenset([C]); before={x.hwnd for x in b._windows.list_windows()}
os.startfile("calc.exe"); time.sleep(3); f=b._front()
if f and u.GetForegroundWindow()==f.hwnd:
    for combo in ((0x12,0x31),(0x1B,)):
        for k2 in combo: u.keybd_event(k2,0,0,0)
        for k2 in reversed(combo): u.keybd_event(k2,0,2,0)
        time.sleep(.6)
v=b._look(False); print("calculadora en Estándar:", not any(c.name.lower()=="pi" for c in v.controls)); close_all(b,before)
print("brave intacto:",brave_ok()); print("ventanas de prueba abiertas:",[x.exe_name for x in b._windows.list_windows() if x.exe_name in (C,"mspaint.exe","charmap.exe","papersplease.exe")])
