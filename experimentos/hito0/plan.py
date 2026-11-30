import asyncio,json,re,sys,time,os
sys.argv=["x","nada"]
exec(open("experimentos/hito0/noche.py",encoding="utf-8").read().replace("asyncio.run(main())","").replace("Path(__file__).parent","Path('experimentos/hito0')"))
from core.pilot import *
from core.pilot_brain import prompt,schema,RULES
NAMES="Abrir navegación;Mantener en la parte superior;Abrir el historial;Borrar toda la memoria;Agregar a la memoria;Porcentaje;Borrar entrada;Borrar;Retroceso;Recíproco;Cuadrado;Raíz cuadrada;Dividir por;Siete;Ocho;Nueve;Multiplicar por;Cuatro;Cinco;Seis;Menos;Uno;Dos;Tres;Más;Positivo o negativo;Cero;Separador decimal;Es igual a".split(";")
V=View("Calculadora","calculatorapp.exe",tuple(Control(i,n) for i,n in enumerate(NAMES,1)),("La pantalla muestra 0",),None,"x")
D=dict(zip("Cero Uno Dos Tres Cuatro Cinco Seis Siete Ocho Nueve".split(),"0123456789"))
def ev(L):
    e=""
    for n in L:
        if n in D: e+=D[n]
        elif n in("Más","Menos","Multiplicar por","Dividir por"): e+={"Más":"+","Menos":"-","Multiplicar por":"*","Dividir por":"/"}[n]
        elif n=="Cuadrado": e=f"({e})**2"
        elif n=="Raíz cuadrada": e=f"({e})**0.5"
        elif n!="Es igual a": return None
    try: return float(eval(e.lstrip("0") or "0"))
    except Exception: return None
async def main2():
    c=httpx.AsyncClient(timeout=200,trust_env=False)
    async def raw(m,sysm,user,fmt,n=400):
        b={"model":m,"stream":False,"think":False,"keep_alive":"10m","messages":[{"role":"system","content":sysm},{"role":"user","content":user}],"options":{"temperature":0,"num_ctx":8192,"num_predict":n,"num_thread":6},"format":fmt}
        return (await c.post("http://127.0.0.1:11434/api/chat",json=b)).json()["message"]["content"]
    m="hf.co/Qwen/Qwen3-VL-4B-Instruct-GGUF:Q4_K_M"
    V2=View(V.title,V.app,V.controls,("La pantalla muestra 5",),None,"5")
    print("CRUDO:",(await raw(m,RULES,prompt("Suma 5 más 5 en la calculadora",V2,[Past(Move("pulsa","Cinco"),"",True)],""),schema(V2),220))[:600])
    arr={"type":"object","properties":{"plan":{"type":"string","maxLength":160},"pasos":{"type":"array","maxItems":12,"items":{"type":"object","properties":{"paso":{"type":"string","enum":["pulsa","escribe","tecla","abre"]},"control":{"type":"string","enum":["",*NAMES]},"texto":{"type":"string","maxLength":200}},"required":["paso","control","texto"]}}},"required":["plan","pasos"]}
    names={"type":"object","properties":{"cuenta":{"type":"string","maxLength":40},"pulsar":{"type":"array","maxItems":14,"items":{"type":"string","enum":NAMES}}},"required":["cuenta","pulsar"]}
    S="Manejas un ordenador para su dueño. Con los controles que se ven, di TODOS los que hay que pulsar, en orden, para conseguir el objetivo. Un número de varias cifras se pulsa cifra a cifra (37 = Tres, Siete). En «cuenta» escribe primero la operación con símbolos."
    for m in ("hf.co/Qwen/Qwen3-VL-4B-Instruct-GGUF:Q4_K_M","qwen3:4b-instruct","hf.co/mradermacher/GUI-Owl-1.5-8B-Instruct-GGUF:Q4_K_S","qwen3:8b"):
        ok=0;bad=[];T=[]
        for t,v in CALC:
            s=time.time()
            try: a=json.loads(await raw(m,S,f"Objetivo: {t}\nControles: {', '.join(NAMES)}",names)); L=a["pulsar"]
            except Exception as e: L=[type(e).__name__]; a={}
            T.append(time.time()-s); h=ev(L); w2=float(v)
            if h==w2: ok+=1
            else: bad.append((t[:22],a.get("cuenta"),"".join(D.get(x,"·"+x[:4]) for x in L)))
        print(f"{m[-40:]:40} plan con esquema: {ok}/{len(CALC)} mediana {sorted(T)[6]:.1f}s {bad[:6]}",flush=True)
asyncio.run(main2())
