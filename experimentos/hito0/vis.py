import sys
A=sys.argv; sys.argv=[A[0],"nada",A[1]]
exec(open(A[2],encoding="utf-8").read().split('if sys.argv[1] == "captura"')[0])
V={"Cero":"the 0 key on the keypad","Uno":"the 1 key","Dos":"the 2 key","Tres":"the 3 key","Cuatro":"the 4 key","Cinco":"the 5 key","Seis":"the 6 key","Siete":"the 7 key","Ocho":"the 8 key","Nueve":"the 9 key","Más":"the + key","Menos":"the − (minus) key","Es igual a":"the = key","Borrar entrada":"the CE key","Multiplicar por":"the × key","Dividir por":"the ÷ key","Abrir navegación":"the hamburger menu"}
T=json.loads((D/"verdad.json").read_text(encoding="utf-8")); w=T[0]; img=base64.b64encode((D/"Calculadora.png").read_bytes()).decode()
C=[(c,V[c["n"]]) for c in w["c"] if c["n"] in V]; print("casos",len(C))
for m in A[3:]:
    ok=0; B=[]; tt=[]
    for c,d in C:
        t=time.time(); a=pide(m,img,f'Locate {d} of the calculator. Output its click point in JSON: {{"x": X, "y": Y}} with 0-1000 coordinates.'); tt.append(time.time()-t)
        n=[float(v) for v in re.findall(r"-?\d+(?:\.\d+)?",a)][:2]; h=len(n)==2 and c["x"]<=n[0]/1000*w["w"]<=c["x"]+c["w"] and c["y"]<=n[1]/1000*w["h"]<=c["y"]+c["h"]; ok+=h
        if not h: B.append((c["n"],a[:30],round((c["x"]+c["w"]/2)/w["w"]*1000),round((c["y"]+c["h"]/2)/w["h"]*1000)))
    print(m[-44:],f"{ok}/{len(C)} {sorted(tt)[len(tt)//2]:.1f}s",B[:6],flush=True)
