import asyncio,sys,time,os
sys.argv=["x","nada"]
src=open("experimentos/hito0/noche.py",encoding="utf-8").read().replace("asyncio.run(main())","").replace("Path(__file__).parent","Path('experimentos/hito0')")
exec(src)
async def go():
    b=Night(None,("brave.exe",)); b.allowed=frozenset(["calculatorapp.exe"])
    before={x.hwnd for x in b._windows.list_windows()}
    t=time.time(); os.startfile("calc.exe"); time.sleep(3); print("exes",sorted({x.exe_name for x in b._windows.list_windows()}),flush=True); print("front",b._front() and b._front().exe_name,flush=True)
    t=time.time(); v=await asyncio.wait_for(b.look(image=False),60); print("mirar %.2f"%(time.time()-t),len(v.controls),v.texts[:4],flush=True)
    t=time.time(); vi=await asyncio.wait_for(b.look(image=True),60); print("con imagen %.2f"%(time.time()-t),len(vi.image or b""),flush=True)
    for m in ("hf.co/Qwen/Qwen3-VL-4B-Instruct-GGUF:Q4_K_M","hf.co/mradermacher/GUI-Owl-1.5-8B-Instruct-GGUF:Q4_K_S"):
        br=brain(m); t=time.time()
        try: print(m[-30:],"paso",await asyncio.wait_for(br.next("Suma 5 más 5 en la calculadora",v,[],""),100),"%.1f"%(time.time()-t),flush=True)
        except Exception as e: print(m[-30:],type(e).__name__,str(e)[:150],"%.1f"%(time.time()-t),flush=True)
        t=time.time()
        try: print("  otra",(await asyncio.wait_for(br.next("Suma 5 más 5 en la calculadora",v,[],""),100)).target,"%.1f"%(time.time()-t),flush=True)
        except Exception as e: print("  ",type(e).__name__,"%.1f"%(time.time()-t),flush=True)
    close_all(b,before)
asyncio.run(go())
