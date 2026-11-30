import sys,time,os; sys.path.insert(0,os.getcwd())
from core import privacy; privacy.silence()
import numpy as np, itertools
from faster_whisper import WhisperModel
from core.voice.worker import Mouth
from core.voice.text import after_wake_word
from hands.apps.models import normalize
m=Mouth(); w={}
for s in ("small","base","tiny"):
    try: w[s]=WhisperModel(s,device="cpu",compute_type="int8",cpu_threads=6,download_root="data/voces/whisper")
    except Exception as e: print(s,type(e).__name__)
SI=["Diógenes, abre la calculadora.","Oye Diógenes, pon música.","Diógenes, suma cinco más cinco.","Diógenes, cierra Spotify.","Diógenes.","Eh Diógenes, sube el volumen.","Diógenes, qué hora es.","Diógenes, abre Papers Please.","Diógenes, pon el último vídeo de Ibai Llanos.","Diógenes, escribe hola en el documento."]
NO=["Dígame qué hora es.","Digamos que sí.","El otro día generé un informe.","Abre la calculadora.","Los genes de la diócesis.","Ayer vi a Diego y a Inés.","Pues no lo sé, la verdad.","Homogéneos y heterogéneos.","Dije genial, no general.","Y los presupuestos generales del estado."]
def audio(t,noise,vol,speed):
    a,r=m.synthesize(t); x=a.astype("float32")/32768; n=int(len(x)*16000/r/speed); x=np.interp(np.linspace(0,len(x)-1,n),np.arange(len(x)),x).astype("float32")*vol
    g=np.random.default_rng(3); x=np.concatenate([np.zeros(6400,"float32"),x,np.zeros(8000,"float32")]); x=x+g.normal(0,noise,len(x)).astype("float32"); return x/max(0.05,np.abs(x).max())*0.7
P="Diógenes, abre Spotify. Oye Diógenes, busca en YouTube. Diógenes, cierra Steam."
for s,model in w.items():
    for cond,(noise,vol,sp) in {"limpio":(0.001,.8,1),"ruido":(0.02,.4,1),"bajo y rápido":(0.004,.08,1.15)}.items():
        ok=fp=0; T=[]; bad=[]
        for t,y in [(t,1) for t in SI]+[(t,0) for t in NO]:
            x=audio(t,noise,vol,sp); k=time.time(); seg,_=model.transcribe(x,language="es",beam_size=1 if s!="small" else 3,vad_filter=True,condition_on_previous_text=False,initial_prompt=P); o=" ".join(q.text.strip() for q in seg); T.append(time.time()-k)
            hit=bool(after_wake_word(o)) or normalize(o) in ("diogenes",)
            if y: ok+=hit
            else: fp+=hit
            if hit!=bool(y): bad.append((t[:24],o[:34]))
        print(f"{s:6} {cond:14} llamadas oídas {ok}/{len(SI)} · falsas {fp}/{len(NO)} · mediana {sorted(T)[10]:.2f}s {bad[:4]}",flush=True)
