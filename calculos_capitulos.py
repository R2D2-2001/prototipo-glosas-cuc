# Recalcula las cifras de los Capitulos 2, 3 y 5 (tokens, memoria, costo y ROI). Uso: python calculos_capitulos.py
TPW=975/448  # tokens/palabra medidos (Qwen)
TRM=3316.70
C,H=12000,3000; WC,WH=1500,15000; P=700  # prompt fijo
tc=round(WC*TPW); th=round(WH*TPW)
print("tok/palabra",round(TPW,3),"corta",tc,"hosp",th,"hosp+prompt",th+P)
# modelo pequeño todo
sm_in=C*(tc+P)+H*(th+P); sm_out=15000*40
# LLM dudosas 20% cortas, 40% hosp
dc,dh=int(C*.2),int(H*.4)
lg_in=dc*(tc+P)+dh*(th+P); lg_out=(dc+dh)*350
tot_in=sm_in+lg_in; tot_out=sm_out+lg_out
M=1e6
print(f"small in {sm_in/M:.2f}M out {sm_out/M:.2f}M | LLM in {lg_in/M:.2f}M out {lg_out/M:.2f}M | total in {tot_in/M:.2f} out {tot_out/M:.2f}")
peak=0.6/5; avg=1/30
for n,v in [("sm_in",sm_in),("lg_in",lg_in),("tot_in",tot_in),("tot_out",tot_out),("lg_out",lg_out)]:
    print(n,"pico/dia",round(v*peak/M,2),"prom/dia",round(v*avg/M,2))
print("ratio pico/prom",peak/avg)
# API
api_s=sm_in/M*0.10+sm_out/M*0.50; api_l=lg_in/M*2+lg_out/M*10
print("API small",round(api_s,2),"big",round(api_l,2),"tot",round(api_s+api_l,2),"COP",round((api_s+api_l)*TRM))
# AWS g6e
for h in (730,):
    print("g6e 24/7 USD",round(1.861*h,2),"COP",round(1.861*h*TRM))
# memoria
def kv(layers,kvh=8,hd=128,b=2): return 2*layers*kvh*hd*b
ctx=th+P+350
for name,p,l in [("32B",32.8e9,64),("8B",8.2e9,36)]:
    for bits in (16,8,4.5):
        print(name,bits,"pesos GB",round(p*bits/8/1e9,2))
    print(name,"KV bytes/token",kv(l),"KV hosp GB fp16",round(kv(l)*ctx/1e9,2),"fp8",round(kv(l,b=1)*ctx/1e9,2),"KV corta",round(kv(l)*(tc+P+350)/1e9,2))
# rendimiento prefill
for name,p,v in [("8B",8.2e9,sm_in),("32B",32.8e9,lg_in)]:
    tps=362e12*0.4/(2*p); print(name,"prefill tok/s",round(tps),"horas pico/dia",round(v*peak/tps/3600,2))
print("decode pico LLM s @300tok/s",lg_out*peak/300)
# OCR paginas
pc=round(WC/450); ph=round(WH/450)
print("pag corta",pc,"pag hosp",ph,"pag OCR/mes",2400*pc+600*ph)
# auditoria
rev=1800+600+1800+600; bajo=15000-rev; muestra=round(bajo*.05)
print("revisar",rev,"bajo",bajo,"muestra",muestra,"detalle",rev+muestra,"pico/dia",(rev+muestra)*.6/5,"cap/dia",6*120,"cap/mes",6*120*22)
# ROI
L=18000*0.04
def ahorro(rc,rs): return L*(0.45*rc*0.8+0.30*rs*0.5)
cap_usd=7442+12000; cap=cap_usd*1.19*TRM/1e6; serv=25; opex=cap/36+0.44+6.0
# energia
kwh=0.6*730; print("kwh",kwh)
print("capex COP M",round(cap,1),"opex mes M",round(opex,2),"amort",round(cap/36,2))
for n,(rc,rs) in [("base",(0.7,0.5)),("pesimista",(0.35,0.25))]:
    a=ahorro(rc,rs); inv=cap+serv+3*opex; neto=a-opex
    print(n,"ahorro M",round(a,1),"neto",round(neto,1),"inversion a mes3",round(inv,1),"meses op",round(inv/neto,2),"ROI anual %",round((12*a-12*opex-cap-serv)/(cap+serv+12*opex)*100))
print("break-even % deteccion equivalente", round(opex/L*100,2))
