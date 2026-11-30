import sys,json,time,re,random,base64,io
sys.argv=[sys.argv[0],"nada",*sys.argv[1:]]
src=open(sys.argv[3],encoding="utf-8").read().split('if sys.argv[1] == "captura"')[0]
exec(src)
from PIL import Image
truth=json.loads((D/"verdad.json").read_text(encoding="utf-8")); cases=[]
for w in truth:
    random.seed(7); c=[x for x in w["c"] if not re.search(r"minimizar|maximizar|cerrar|restaurar",x["n"],re.I)]; cases+=[(w,x) for x in random.sample(c,min(14,len(c)))]
def img(w,scale):
    im=Image.open(D/f"{w['t']}.png"); k=max(1,scale/im.size[0]) if scale else 1
    if k>1: im=im.resize((int(im.size[0]*k),int(im.size[1]*k)),Image.LANCZOS)
    b=io.BytesIO(); im.save(b,"PNG"); return base64.b64encode(b.getvalue()).decode()
print("casos",len(cases))
for m in sys.argv[4:]:
    for mode in ("vista","vista ampliada","lista"):
        ok=0; T=[]; bad=[]
        for w,c in cases:
            t=time.time()
            if mode=="lista":
                L="\n".join(f"{i}. {x['n']}" for i,x in enumerate(w["c"],1))
                body={"model":m,"stream":False,"keep_alive":"5m","think":False,"options":{"temperature":0,"num_ctx":8192,"num_predict":10,"num_thread":6},"messages":[{"role":"user","content":f"Botones de la ventana:\n{L}\n\nOrden: pulsa «{c['n'].lower()}». Responde SOLO el número."}]}
                r=urllib.request.Request("http://127.0.0.1:11434/api/chat",json.dumps(body).encode(),{"Content-Type":"application/json"})
                a=json.load(urllib.request.build_opener(urllib.request.ProxyHandler({})).open(r,timeout=200))["message"]["content"]; n=re.findall(r"\d+",a); hit=bool(n) and 0<int(n[0])<=len(w["c"]) and w["c"][int(n[0])-1]["n"]==c["n"]
            else:
                a=pide(m,img(w,1300 if "ampl" in mode else 0),f'Locate the UI element "{c["n"]}". Output its click point in JSON: {{"x": X, "y": Y}} with 0-1000 coordinates.')
                n=[float(v) for v in re.findall(r"-?\d+(?:\.\d+)?",a)][:2]; hit=len(n)==2 and c["x"]-3<=n[0]/1000*w["w"]<=c["x"]+c["w"]+3 and c["y"]-3<=n[1]/1000*w["h"]<=c["y"]+c["h"]+3
            T.append(time.time()-t); ok+=hit
            if not hit: bad.append((w["t"][:5],c["n"][:22],a[:26]))
        T=sorted(T[1:]); print(f"{m[-46:]:46} {mode:15} {ok}/{len(cases)} = {100*ok/len(cases):.0f}%  {T[len(T)//2]:.1f}s  {bad[:4]}",flush=True)
