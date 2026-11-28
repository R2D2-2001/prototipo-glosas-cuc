"""Mide tokens por palabra con el tokenizador de Qwen (Qwen2.5/Qwen3 usan el mismo vocabulario BPE de 151.643 tokens).
Uso:  python medir_tokens.py hc_es.txt hc_en.txt
El tokenizador viene dentro del paquete `dashscope` (archivo qwen.tiktoken), así que no necesita Internet."""
import sys
from dashscope import get_tokenizer

tok = get_tokenizer("qwen-turbo")
archivos = sys.argv[1:] or ["hc_es.txt", "hc_en.txt"]
res = {}
for f in archivos:
    s = open(f, encoding="utf-8").read()
    palabras = len(s.split())
    tokens = len(tok.encode(s))
    res[f] = (palabras, tokens)
    print(f"{f}: palabras={palabras}  tokens={tokens}  tokens/palabra={tokens/palabras:.3f}")
if len(res) == 2:
    (a, b) = list(res.values())
    print(f"Impuesto del primero frente al segundo (mismo texto): {a[1]/b[1]:.2f} veces")
