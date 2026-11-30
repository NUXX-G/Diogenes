import sys
src=open("experimentos/hito0/r2/examen.py",encoding="utf-8").read().replace("asyncio.run(run())","").replace("Path(__file__).resolve().parent","Path('experimentos/hito0/r2').resolve()")
exec(src)
for app,scene in ((F,""),(Mu,""),(J,"menu"),(J,"opciones")):
    path=R2/"estado.txt"; path.unlink(missing_ok=True)
    p=subprocess.Popen([str(R2/T),app,str(path),*([scene] if scene else [])]); time.sleep(2.5)
    b=Exam(None,("brave.exe",),screen=SCREEN); b.allowed=frozenset([T])
    async def go():
        v=await b.look(image=True); print(app,scene,v.title,len(v.controls),"img",bool(v.image),b._rect(b._win.hwnd) if b._win else None,state(path))
        for c in v.controls[:22]: print("   ",c.name,c.role,c.value,c.state,[round(x,2) for x in c.box] if c.box else None)
    asyncio.run(go()); p.terminate()
print("brave",brave_ok())
