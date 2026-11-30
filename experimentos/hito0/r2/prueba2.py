src=open("experimentos/hito0/r2/examen.py",encoding="utf-8").read().replace("asyncio.run(run())","").replace("Path(__file__).resolve().parent","Path('experimentos/hito0/r2').resolve()")
import sys; sys.argv=["x","a","b"]
exec(src)
b=Exam(None,("brave.exe",),screen=SCREEN); before={x.hwnd for x in b._windows.list_windows()}
os.startfile("calc.exe"); time.sleep(3)
for x in b._windows.list_windows():
    if x.hwnd not in before: 
        print(x.exe_name,b._rect(x.hwnd),b._mine(x.hwnd)); _,_,ww,hh=b._rect(x.hwnd)
        print(u.SetWindowPos(w.HWND(x.hwnd),None,200,100,ww,hh,4)); time.sleep(1); print(b._rect(x.hwnd),b._mine(x.hwnd)); u.PostMessageW(w.HWND(x.hwnd),0x10,0,0)
