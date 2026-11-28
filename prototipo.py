"""
Prototipo — Priorización de historias con riesgo de glosa (Proyecto de Aula Corte 3, CUC)
Flujo del Capítulo 1:  OCR (escaneadas) -> modelo pequeño (todas) -> modelo grande (dudosas)
                       -> reglas de tarifas -> predicción "bajo" / "revisar" + causa probable.
La IA no radica nada: el resultado es una lista priorizada que un auditor humano revisa y firma.

Comandos (en orden):
  python prototipo.py inspeccionar                     # muestra los endpoints y esquemas de la API
  python prototipo.py registrar --nombre "Equipo X" --integrantes "Nombre 1" "Nombre 2"   # UNA SOLA VEZ
  python prototipo.py descargar                        # baja historias, imágenes y tarifas a ./datos
  python prototipo.py probar-modelo                    # verifica que Ollama (modelo del lab) responde
  python prototipo.py clasificar                       # OCR + modelos -> ./datos/predicciones.json
  python prototipo.py recortar --corte 0.40            # cambia el corte sin volver a llamar al modelo
  python prototipo.py resumen | contar                 # mejor envío | tokens estimados vs reales
  python prototipo.py enviar --dry-run                 # muestra el JSON que se enviaría
  python prototipo.py enviar                           # envía las 300 predicciones (máx. 20 envíos/día)

Los campos de la API están verificados contra /api/clinica/openapi.json (27-nov-2026).
"""
from __future__ import annotations

import argparse
import base64
import datetime as dt
import io
import json
import os
import re
import sys
import time
from pathlib import Path

import requests

# ---------------------------------------------------------------- CONFIG (ajustar contra /docs)
CONFIG = {
    "BASE_URL": os.environ.get("CLINICA_BASE_URL", "https://labs.proyectoasur.org/api/clinica"),
    "EP_EQUIPOS": "/equipos",
    "EP_HISTORIAS": "/historias",
    "EP_TARIFAS": "/tarifas",
    "EP_PRIORIZACION": "/priorizacion",
    "HEADER_TOKEN": "Authorization",
    "PREFIJO_TOKEN": "Bearer ",
    "CAMPO_NOMBRE_EQUIPO": "nombre",
    "CAMPO_INTEGRANTES": "integrantes",
    # Causas internas -> valores que acepta POST /priorizacion (verificado en /api/clinica/openapi.json)
    "MAPA_CAUSAS": {"codigo": "cie10_no_coincide", "soporte": "falta_soporte", "tarifa": "tarifa_contrato",
                    "ninguna": None},
    "UMBRAL_BAJO": 0.25,
    "UMBRAL_REVISAR": 0.70,
    "UMBRAL_OCR": 85.0,
    "MAX_ENVIOS_DIA": 20,
    "TAM_PAGINA": 100,
}

MODELOS = {
    # Ollama, igual que en el Lab Inferencia (S14). Sirve tanto en su PC como en la EC2 del lab por túnel SSH.
    "ollama": {"pequeno": os.environ.get("MODELO_PEQUENO", "qwen2.5:1.5b"),
               "grande": os.environ.get("MODELO_GRANDE", os.environ.get("MODELO_PEQUENO", "qwen2.5:1.5b"))},
    "anthropic": {"pequeno": "claude-haiku-5-5", "grande": "claude-sonnet-5-5"},
}
OLLAMA_URL = os.environ.get("OLLAMA_URL", "http://localhost:11434")
NUM_CTX = int(os.environ.get("NUM_CTX", "16384"))  # Ollama corta en silencio lo que pase de num_ctx

RAIZ = Path(__file__).resolve().parent
DATOS = RAIZ / "datos"
RESULTADOS = RAIZ / "resultados"
ARCHIVO_TOKEN = RAIZ / ".token_equipo.json"   # NO subir al repositorio (.gitignore)


# ---------------------------------------------------------------- utilidades HTTP
def url(ep: str) -> str:
    return CONFIG["BASE_URL"].rstrip("/") + ep


def cargar_token() -> str:
    if not ARCHIVO_TOKEN.exists():
        sys.exit("No hay token guardado. Ejecute primero: python prototipo.py registrar ...")
    d = json.loads(ARCHIVO_TOKEN.read_text(encoding="utf-8"))
    return d["token"]


def cabeceras() -> dict:
    return {CONFIG["HEADER_TOKEN"]: CONFIG["PREFIJO_TOKEN"] + cargar_token(), "Accept": "application/json"}


def buscar_lista(obj, claves=("historias", "items", "data", "results", "resultados", "tarifas")):
    """Devuelve la primera lista de dicts que encuentre en una respuesta JSON."""
    if isinstance(obj, list):
        return obj
    if isinstance(obj, dict):
        for k in claves:
            if isinstance(obj.get(k), list):
                return obj[k]
        for v in obj.values():
            if isinstance(v, list) and v and isinstance(v[0], dict):
                return v
    return []


def primero(d: dict, claves, defecto=None):
    for k in claves:
        if k in d and d[k] not in (None, ""):
            return d[k]
    return defecto


# ---------------------------------------------------------------- comandos
def cmd_inspeccionar(_args):
    try:
        print("Salud de la API:", requests.get(url("/salud"), timeout=20).text)
    except Exception as e:
        print("No se pudo consultar /salud:", e)
    raiz = CONFIG["BASE_URL"].rstrip("/")
    candidatos = [raiz + "/openapi.json", raiz.rsplit("/clinica", 1)[0] + "/openapi.json",
                  raiz.split("/api")[0] + "/openapi.json", raiz + "/docs/openapi.json"]
    for c in candidatos:
        try:
            r = requests.get(c, timeout=20)
            if r.ok and "paths" in r.text:
                spec = r.json()
                print(f"Especificación OpenAPI encontrada en {c}\n")
                for ruta, metodos in spec.get("paths", {}).items():
                    for m, info in metodos.items():
                        print(f"{m.upper():6} {ruta}  — {info.get('summary', '')}")
                (DATOS).mkdir(exist_ok=True)
                (DATOS / "openapi.json").write_text(json.dumps(spec, indent=2, ensure_ascii=False), encoding="utf-8")
                print("\nEsquema completo guardado en datos/openapi.json. Revise los cuerpos de POST /equipos y "
                      "POST /priorizacion y ajuste CONFIG si los nombres de campo no coinciden.")
                return
        except Exception:
            pass
    print("No encontré openapi.json automáticamente. Abra /api/clinica/docs en el navegador y ajuste CONFIG.")


def cmd_registrar(args):
    if ARCHIVO_TOKEN.exists():
        sys.exit("Ya existe un token guardado (.token_equipo.json). El registro se hace UNA sola vez; no se repite.")
    cuerpo = {CONFIG["CAMPO_NOMBRE_EQUIPO"]: args.nombre}
    if args.integrantes:
        cuerpo[CONFIG["CAMPO_INTEGRANTES"]] = args.integrantes
    print("Se enviará:", json.dumps(cuerpo, ensure_ascii=False))
    if input("¿Confirmar registro (único e irrepetible)? [si/no]: ").strip().lower() not in ("si", "sí", "s"):
        sys.exit("Cancelado.")
    r = requests.post(url(CONFIG["EP_EQUIPOS"]), json=cuerpo, timeout=30)
    print(r.status_code, r.text)
    r.raise_for_status()
    resp = r.json()
    token = primero(resp, ("token", "api_key", "access_token", "clave"))
    if not token:
        # guarda la respuesta completa para no perder el token aunque la clave tenga otro nombre
        (RAIZ / ".respuesta_registro.json").write_text(r.text, encoding="utf-8")
        sys.exit("No reconocí el campo del token; la respuesta completa quedó en .respuesta_registro.json. "
                 "Cópielo a .token_equipo.json como {\"token\": \"...\"}.")
    ARCHIVO_TOKEN.write_text(json.dumps({"token": token, "equipo": args.nombre, "respuesta": resp,
                                         "registrado_en": dt.datetime.now().isoformat()}, indent=2,
                                        ensure_ascii=False), encoding="utf-8")
    print("Token guardado en .token_equipo.json. Haga una copia de seguridad: NO se puede recuperar.")


def descargar_paginado(ep: str) -> list:
    todos, vistos, pagina = [], set(), 1
    while True:
        r = requests.get(url(ep), headers=cabeceras(), params={"pagina": pagina, "tam": CONFIG["TAM_PAGINA"]},
                         timeout=60)
        r.raise_for_status()
        lote = buscar_lista(r.json())
        nuevos = [h for h in lote if primero(h, ("id", "historia_id")) not in vistos]
        for h in nuevos:
            vistos.add(primero(h, ("id", "historia_id")))
        todos.extend(nuevos)
        if len(lote) < CONFIG["TAM_PAGINA"] or not nuevos:
            return todos
        pagina += 1


def es_escaneada(h: dict) -> bool:
    return bool(h.get("escaneada")) or str(h.get("formato", "")).lower() in ("imagen", "pdf", "png", "jpg")


def cmd_descargar(_args):
    DATOS.mkdir(exist_ok=True)
    (DATOS / "imagenes").mkdir(exist_ok=True)
    historias = descargar_paginado(CONFIG["EP_HISTORIAS"])
    print(f"Historias descargadas: {len(historias)}")
    for i, h in enumerate(historias):
        hid = primero(h, ("id", "historia_id"))
        if not primero(h, ("texto", "contenido", "historia", "text")) and not tiene_imagen(h):
            r = requests.get(url(f"{CONFIG['EP_HISTORIAS']}/{hid}"), headers=cabeceras(), timeout=60)
            if r.ok:
                historias[i] = h = {**h, **r.json()}
        if es_escaneada(h) or (not primero(h, ("texto", "contenido", "historia", "text")) and not tiene_imagen(h)):
            r = requests.get(url(f"{CONFIG['EP_HISTORIAS']}/{hid}/imagen"), headers=cabeceras(), timeout=120)
            if r.ok:
                if "json" in r.headers.get("Content-Type", ""):
                    h.update({k: v for k, v in r.json().items() if k not in ("id",)})
                else:
                    h["imagen_bytes_b64"] = base64.b64encode(r.content).decode()
        guardar_imagen(h)
        if (i + 1) % 50 == 0:
            print(f"  {i + 1}/{len(historias)}")
    (DATOS / "historias.json").write_text(json.dumps(historias, indent=2, ensure_ascii=False), encoding="utf-8")
    r = requests.get(url(CONFIG["EP_TARIFAS"]), headers=cabeceras(), timeout=60)
    r.raise_for_status()
    (DATOS / "tarifas.json").write_text(json.dumps(r.json(), indent=2, ensure_ascii=False), encoding="utf-8")
    con_imagen = sum(1 for h in historias if h.get("_archivo_imagen"))
    print(f"Escaneadas con imagen guardada: {con_imagen} (deberían ser 60). Tarifas en datos/tarifas.json")
    if con_imagen == 0:
        ejemplo = next((h for h in historias if es_escaneada(h)), historias[0])
        print("No se guardó ninguna imagen. Campos de una historia de ejemplo:", list(ejemplo.keys()))


CLAVES_IMAGEN = ("imagen_base64", "imagen", "image_base64", "image", "base64", "contenido_base64", "data",
                 "imagen_url", "url_imagen", "url", "archivo_url", "scan", "imagen_bytes_b64")


def tiene_imagen(h: dict) -> bool:
    return any(h.get(k) for k in CLAVES_IMAGEN) or str(h.get("formato", "")).lower() in ("imagen", "pdf", "png", "jpg")


def valor_imagen(h: dict):
    """Devuelve el primer campo que de verdad contiene una imagen (base64 largo o URL)."""
    for k in ("imagen_bytes_b64",) + CLAVES_IMAGEN:
        v = h.get(k)
        if isinstance(v, str) and (len(v) > 200 or v.startswith("http") or v.startswith("/")):
            return v
    return None


def guardar_imagen(h: dict):
    hid = primero(h, ("id", "historia_id", "codigo"))
    v = valor_imagen(h)
    if not v:
        return
    destino = DATOS / "imagenes" / f"{hid}"
    if v.startswith("http") or v.startswith("/"):
        u = v if v.startswith("http") else CONFIG["BASE_URL"].split("/api/")[0] + v
        r = requests.get(u, headers=cabeceras(), timeout=120)
        r.raise_for_status()
        datos = r.content
        if "json" in r.headers.get("Content-Type", ""):
            j = r.json()
            v2 = next((x for x in j.values() if isinstance(x, str) and len(x) > 200), None)
            if not v2:
                return
            datos = base64.b64decode(re.sub(r"^data:.*?;base64,", "", v2))
    else:
        datos = base64.b64decode(re.sub(r"^data:.*?;base64,", "", v))
    ext = ".pdf" if datos[:4] == b"%PDF" else ".png"
    destino.with_suffix(ext).write_bytes(datos)
    h["_archivo_imagen"] = str(destino.with_suffix(ext))
    h.pop("imagen_bytes_b64", None)  # no se guarda dos veces


# ---------------------------------------------------------------- OCR
def ocr(ruta: str) -> tuple[str, float]:
    """Devuelve (texto, confianza media 0-100). Requiere tesseract-ocr con el idioma 'spa'."""
    import pytesseract
    from PIL import Image
    # En Windows, si tesseract no está en el PATH, se usa la ruta de instalación por defecto
    ruta_exe = os.environ.get("TESSERACT_CMD", r"C:\Program Files\Tesseract-OCR\tesseract.exe")
    if os.name == "nt" and Path(ruta_exe).exists():
        pytesseract.pytesseract.tesseract_cmd = ruta_exe
    paginas = []
    if ruta.endswith(".pdf"):
        from pdf2image import convert_from_path
        paginas = convert_from_path(ruta, dpi=300)
    else:
        paginas = [Image.open(ruta)]
    textos, confs = [], []
    for img in paginas:
        d = pytesseract.image_to_data(img, lang="spa", output_type=pytesseract.Output.DICT)
        palabras = [(w, float(c)) for w, c in zip(d["text"], d["conf"]) if w.strip() and float(c) >= 0]
        textos.append(" ".join(w for w, _ in palabras))
        confs.extend(c for _, c in palabras)
    return "\n".join(textos), (sum(confs) / len(confs) if confs else 0.0)


# ---------------------------------------------------------------- modelos
INSTRUCCIONES = """Eres un apoyo para auditores de cuentas médicas en Colombia. NO facturas ni decides: señalas
qué historias debe revisar primero un auditor humano antes de radicar la factura ante la EPS.
Revisa SOLO dos cosas:
1. CÓDIGO: ¿el código CIE-10 facturado corresponde al diagnóstico que describe la historia
   (motivo, enfermedad actual, examen, análisis, impresión diagnóstica)? Si el código describe otra
   enfermedad u otra región del cuerpo, NO coincide.
2. SOPORTE: ¿falta un soporte que la atención exige? Ejemplos: procedimiento o cirugía sin descripción
   quirúrgica; hospitalización sin epicrisis o sin evolución; examen facturado sin resultado; orden o
   autorización mencionada como pendiente o no anexada; consentimiento informado ausente para un procedimiento.
Responde SOLO un JSON con este formato:
{"cie10_coincide": true/false, "falta_soporte": true/false, "confianza": número entre 0 y 1,
 "soporte_faltante": "máximo 8 palabras o vacío", "evidencia": "máximo 15 palabras copiadas de la historia"}
"confianza" es qué tan seguro estás de tu respuesta. Sé breve: nada fuera del JSON."""


class Cliente:
    def __init__(self, proveedor: str):
        self.proveedor = proveedor
        self.tokens_entrada = 0
        self.tokens_salida = 0
        self.ultima = (0, 0)  # tokens (entrada, salida) de la última llamada
        if proveedor == "anthropic":
            import anthropic
            self.c = anthropic.Anthropic()

    def preguntar(self, modelo: str, texto: str, max_tokens: int) -> dict:
        # Ventana justa para esta historia: ~3,3 caracteres por token en español (medido) + instrucciones + salida
        necesarios = len(texto) / 3.0 + len(INSTRUCCIONES) / 3.0 + max_tokens + 200
        num_ctx = next((c for c in (4096, 8192, 12288, 16384, 24576, 32768) if c >= necesarios), 32768)
        if self.proveedor == "heuristica":
            self.ultima = (0, 0)
            return heuristica(texto)
        for intento in range(4):
            try:
                if self.proveedor == "anthropic":
                    r = self.c.messages.create(model=modelo, max_tokens=max_tokens, system=INSTRUCCIONES,
                                               messages=[{"role": "user", "content": texto}])
                    te, ts = r.usage.input_tokens, r.usage.output_tokens
                    salida = "".join(b.text for b in r.content if getattr(b, "type", "") == "text")
                else:  # Ollama, API nativa /api/chat (la misma familia de API del Lab Inferencia)
                    r = requests.post(OLLAMA_URL.rstrip("/") + "/api/chat", timeout=1800, json={
                        "model": modelo, "stream": False, "format": "json", "think": False,
                        "messages": [{"role": "system", "content": INSTRUCCIONES},
                                     {"role": "user", "content": texto}],
                        "options": {"temperature": 0, "num_ctx": num_ctx, "num_predict": max_tokens}})
                    if r.status_code == 400 and "think" in r.text:  # modelos sin modo de pensamiento
                        r = requests.post(OLLAMA_URL.rstrip("/") + "/api/chat", timeout=1800, json={
                            "model": modelo, "stream": False, "format": "json",
                            "messages": [{"role": "system", "content": INSTRUCCIONES},
                                         {"role": "user", "content": texto}],
                            "options": {"temperature": 0, "num_ctx": num_ctx, "num_predict": max_tokens}})
                    r.raise_for_status()
                    d = r.json()
                    te, ts = d.get("prompt_eval_count", 0), d.get("eval_count", 0)
                    salida = d["message"]["content"]
                self.ultima = (te, ts)
                self.tokens_entrada += te
                self.tokens_salida += ts
                return extraer_json(salida)
            except Exception as e:
                print(f"   aviso: {e} (reintento {intento + 1})")
                time.sleep(2 ** intento)
        self.ultima = (0, 0)
        return {"p_revisar": 0.5, "causa": "ninguna", "evidencia": "error del modelo"}


def a_bool(v):
    if isinstance(v, bool):
        return v
    return str(v).strip().lower() in ("true", "si", "sí", "1", "yes")


def extraer_json(s: str) -> dict:
    s = re.sub(r"<think>.*?</think>", "", s or "", flags=re.S)
    m = re.search(r"\{.*\}", s, flags=re.S)
    try:
        d = json.loads(m.group(0)) if m else {}
    except json.JSONDecodeError:
        d = {}
    if not d:  # respuesta cortada: rescata los campos que alcanzaron a escribirse
        for campo in ("cie10_coincide", "falta_soporte"):
            mm = re.search(rf'"{campo}"\s*:\s*"?(true|false|si|sí|no)"?', s, flags=re.I)
            if mm:
                d[campo] = mm.group(1).lower() in ("true", "si", "sí")
        mm = re.search(r'"confianza"\s*:\s*([0-9.]+)', s)
        if mm:
            d["confianza"] = mm.group(1)
        mm = re.search(r'"p_revisar"\s*:\s*([0-9.]+)', s)
        if mm:
            d["p_revisar"] = mm.group(1)
    try:
        conf = max(0.0, min(1.0, float(d.get("confianza", 0.5))))
    except (TypeError, ValueError):
        conf = 0.5
    if "cie10_coincide" in d or "falta_soporte" in d:
        mal_codigo = not a_bool(d.get("cie10_coincide", True))
        mal_soporte = a_bool(d.get("falta_soporte", False))
        hay_problema = mal_codigo or mal_soporte
        # p_revisar: alta si el modelo ve un problema con seguridad; baja si está seguro de que no hay
        p = 0.5 + 0.5 * conf if hay_problema else 0.5 - 0.5 * conf
        causa = "codigo" if mal_codigo else ("soporte" if mal_soporte else "ninguna")
    else:  # formato anterior {"p_revisar": .., "causa": ..}
        try:
            p = max(0.0, min(1.0, float(d.get("p_revisar", 0.5))))
        except (TypeError, ValueError):
            p = 0.5
        causa = str(d.get("causa", "ninguna")).lower().replace("ó", "o")
        if causa not in CONFIG["MAPA_CAUSAS"]:
            causa = "ninguna"
    return {"p_revisar": round(p, 3), "causa": causa, "codigo_sugerido": None,
            "evidencia": str(d.get("evidencia", ""))[:300], "soporte_faltante": d.get("soporte_faltante", "")}


def heuristica(texto: str) -> dict:
    """Línea base sin IA (útil para probar el flujo y como comparación en el informe)."""
    t = texto.lower()
    falta = any(k in t for k in ("pendiente", "no se adjunta", "sin soporte", "no anexa", "falta"))
    codigos = set(re.findall(r"\b[a-tv-z]\d{2}(?:\.\d)?\b", t))
    if falta:
        return {"p_revisar": 0.75, "causa": "soporte", "evidencia": "palabra de soporte faltante"}
    if len(codigos) == 0:
        return {"p_revisar": 0.6, "causa": "codigo", "evidencia": "sin código CIE-10 legible"}
    return {"p_revisar": 0.2, "causa": "ninguna", "evidencia": ""}


# ---------------------------------------------------------------- reglas de tarifas (sin IA)
def indexar_tarifas(tarifas_json) -> list[dict]:
    """Aplana las tarifas a filas {eps, procedimiento, tarifa}. Acepta lista o diccionario anidado por EPS."""
    lista = buscar_lista(tarifas_json, ("tarifas", "items", "data", "contratos"))
    if lista:
        return lista
    plano = []
    fuente = tarifas_json.get("eps", tarifas_json.get("tarifas", tarifas_json)) if isinstance(tarifas_json, dict) else {}
    for eps, procs in fuente.items():
        if not isinstance(procs, dict):
            continue
        for codigo, val in procs.items():
            if isinstance(val, dict):
                v = primero(val, ("valor_cop", "tarifa", "valor"))
                if v is not None:
                    plano.append({"eps": eps, "procedimiento": codigo, "tarifa": v,
                                  "nombre": val.get("procedimiento")})
            elif isinstance(val, (int, float)):
                plano.append({"eps": eps, "procedimiento": codigo, "tarifa": val})
    return plano


def regla_tarifa(h: dict, tarifas: list[dict]) -> tuple[bool, str]:
    """Compara valor facturado contra la tarifa del contrato si la historia trae los campos necesarios."""
    valor = primero(h, ("valor_cop", "valor_facturado", "valor", "total_facturado", "monto"))
    servicio = primero(h, ("codigo_servicio", "cups", "servicio", "procedimiento"))
    eps = primero(h, ("eps", "pagador", "aseguradora"))
    if valor is None or servicio is None:
        return False, ""
    for t in tarifas:
        t_serv = primero(t, ("codigo_servicio", "cups", "servicio", "procedimiento"))
        t_eps = primero(t, ("eps", "pagador", "aseguradora"))
        t_val = primero(t, ("tarifa_cop", "valor_cop", "tarifa", "valor", "valor_pactado", "precio"))
        if str(t_serv) == str(servicio) and (t_eps is None or eps is None or str(t_eps).lower() == str(eps).lower()):
            try:
                if abs(float(valor) - float(t_val)) > 0.005 * float(t_val):
                    return True, f"facturado {valor} vs contrato {t_val}"
            except (TypeError, ValueError):
                pass
            return False, ""
    return False, ""


def texto_historia(h: dict, tarifas: list | None = None) -> str:
    """Texto que se le pasa al modelo: datos de la factura + cuerpo de la historia (o su OCR)."""
    cuerpo = h.get("_texto_ocr") or primero(h, ("texto", "contenido", "historia", "text"), "")
    nombre_proc = ""
    for t in tarifas or []:
        if str(t.get("procedimiento")) == str(h.get("procedimiento")) and t.get("nombre"):
            nombre_proc = f" ({t['nombre']})"
            break
    return (f"DATOS DE LA FACTURA\n"
            f"- Tipo de atención: {h.get('tipo', '')}\n"
            f"- Código CIE-10 facturado: {h.get('cie10_facturado', '')}\n"
            f"- Procedimiento facturado (CUPS): {h.get('procedimiento', '')}{nombre_proc}\n"
            f"- Nota de facturación: {h.get('nota') or 'sin nota'}\n\n"
            f"HISTORIA CLÍNICA\n{cuerpo}")


def causa_final(etiqueta: str, causa_modelo: str) -> str:
    """Una historia en 'revisar' siempre lleva causa; si el modelo no dio una, se usa la más frecuente (código, 45 %)."""
    if etiqueta != "revisar":
        return "ninguna"
    return causa_modelo if causa_modelo != "ninguna" else "codigo"


def cmd_recortar(args):
    """Cambia el corte sin volver a llamar a los modelos (para probar varios envíos rápido)."""
    f = DATOS / "predicciones.json"
    d = json.loads(f.read_text(encoding="utf-8"))
    for p in d["predicciones"]:
        p["etiqueta"] = "revisar" if (p.get("tarifa") or p["p_revisar"] >= args.corte) else "bajo"
        cm = "tarifa" if p.get("tarifa") else p.get("causa_modelo", p["causa"])
        p["causa"] = causa_final(p["etiqueta"], cm)
    d["corte"] = args.corte
    d["conteo"]["revisar"] = sum(p["etiqueta"] == "revisar" for p in d["predicciones"])
    d["conteo"]["bajo"] = len(d["predicciones"]) - d["conteo"]["revisar"]
    f.write_text(json.dumps(d, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"Corte {args.corte}: revisar={d['conteo']['revisar']}  bajo={d['conteo']['bajo']}")


def cmd_clasificar(args):
    historias = json.loads((DATOS / "historias.json").read_text(encoding="utf-8"))
    if args.limite:
        historias = historias[:args.limite]
        print(f"PRUEBA: solo {args.limite} historias (no envíe este resultado)")
    t_inicio = time.time()
    historias.sort(key=lambda x: len(str(primero(x, ("texto", "contenido"), "")) or "") or 5000 * 7)
    tarifas = indexar_tarifas(json.loads((DATOS / "tarifas.json").read_text(encoding="utf-8")))
    cli = Cliente(args.proveedor)
    modelos = MODELOS.get(args.proveedor, {"pequeno": None, "grande": None})
    preds, conteo = [], {"ocr": 0, "bajo": 0, "dudosa": 0, "revisar": 0, "tarifa": 0}
    for i, h in enumerate(historias, 1):
        hid = primero(h, ("id", "historia_id", "codigo"))
        conf_ocr = 100.0
        # 1. OCR antes de cualquier clasificación
        if h.get("_archivo_imagen"):
            h["_texto_ocr"], conf_ocr = ocr(h["_archivo_imagen"])
            conteo["ocr"] += 1
        texto = texto_historia(h, tarifas)
        # 2. Modelo pequeño para todas
        r = cli.preguntar(modelos["pequeno"], texto, 300)
        te, ts = cli.ultima
        p, etapa = r["p_revisar"], "pequeno"
        dudosa = CONFIG["UMBRAL_BAJO"] <= p <= CONFIG["UMBRAL_REVISAR"] or conf_ocr < CONFIG["UMBRAL_OCR"]
        # 3. Modelo grande solo para las dudosas (o con OCR de baja confianza)
        if dudosa and modelos["grande"] == modelos["pequeno"] and conf_ocr >= CONFIG["UMBRAL_OCR"]:
            conteo["dudosa"] += 1  # mismo modelo: repetir la pregunta daría la misma respuesta
            dudosa = False
        if dudosa:
            conteo["dudosa"] += 1
            r = cli.preguntar(modelos["grande"], texto, 400)
            te, ts = te + cli.ultima[0], ts + cli.ultima[1]
            p, etapa = r["p_revisar"], "grande"
        etiqueta = "revisar" if p >= args.corte else "bajo"
        # 4. Reglas de tarifas (deterministas): una diferencia siempre manda a revisión
        alerta, detalle = regla_tarifa(h, tarifas)
        if alerta:
            etiqueta, r["causa"], r["evidencia"] = "revisar", "tarifa", detalle
            conteo["tarifa"] += 1
        conteo[etiqueta] += 1
        preds.append({"id": hid, "etiqueta": etiqueta, "causa": causa_final(etiqueta, r["causa"]),
                      "causa_modelo": r["causa"], "tarifa": alerta,
                      "p_revisar": round(p, 3), "etapa": etapa, "conf_ocr": round(conf_ocr, 1),
                      "modelo": modelos["grande"] if etapa == "grande" else modelos["pequeno"],
                      "tokens_entrada": te, "tokens_salida": ts,
                      "codigo_sugerido": r.get("codigo_sugerido"), "evidencia": r.get("evidencia", "")})
        print(f"[{i}/{len(historias)}] {hid}: {etiqueta} ({r['causa']}) p={p:.2f} etapa={etapa} ocr={conf_ocr:.0f}")
    salida = {"proveedor": args.proveedor, "modelos": modelos, "corte": args.corte,
              "tokens_entrada": cli.tokens_entrada, "tokens_salida": cli.tokens_salida,
              "conteo": conteo, "predicciones": preds, "generado_en": dt.datetime.now().isoformat()}
    (DATOS / "predicciones.json").write_text(json.dumps(salida, indent=2, ensure_ascii=False), encoding="utf-8")
    print("\nResumen:", conteo)
    print(f"Tokens reales: entrada={cli.tokens_entrada:,}  salida={cli.tokens_salida:,}")
    dur = time.time() - t_inicio
    print(f"Duración: {dur / 60:.1f} min ({dur / max(len(historias), 1):.1f} s por historia)")


def cuerpo_envio(pred: dict) -> list:
    cuerpo = []
    for p in pred["predicciones"]:
        item = {"id": int(p["id"]), "riesgo": p["etiqueta"], "confianza": round(float(p["p_revisar"]), 3),
                "modelo": str(p.get("modelo") or pred["proveedor"]),
                "tokens_entrada": int(p.get("tokens_entrada", 0)), "tokens_salida": int(p.get("tokens_salida", 0))}
        causa = CONFIG["MAPA_CAUSAS"].get(p["causa"]) if p["etiqueta"] == "revisar" else None
        if causa:
            item["causa"] = causa
        cuerpo.append(item)
    return cuerpo


def cmd_enviar(args):
    pred = json.loads((DATOS / "predicciones.json").read_text(encoding="utf-8"))
    cuerpo = cuerpo_envio(pred)
    n = len(cuerpo)
    if args.dry_run:
        print(json.dumps(cuerpo[:3], indent=2, ensure_ascii=False))
        print(f"... ({n} predicciones en total; revisar={sum(c['riesgo'] == 'revisar' for c in cuerpo)}). "
              "No se envió nada.")
        return
    if n != 300:
        sys.exit(f"Hay {n} predicciones y la API exige exactamente 300. No se envió nada.")
    RESULTADOS.mkdir(exist_ok=True)
    hoy = dt.date.today().isoformat()
    envios_hoy = len(list(RESULTADOS.glob(f"envio_{hoy}_*.json")))
    if envios_hoy >= CONFIG["MAX_ENVIOS_DIA"]:
        sys.exit(f"Ya hay {envios_hoy} envíos hoy; el máximo es {CONFIG['MAX_ENVIOS_DIA']}.")
    r = requests.post(url(CONFIG["EP_PRIORIZACION"]), headers=cabeceras(), json=cuerpo, timeout=120)
    print(r.status_code)
    try:
        resp = r.json()
    except ValueError:
        resp = {"texto": r.text}
    print(json.dumps(resp, indent=2, ensure_ascii=False))
    if not r.ok:
        sys.exit("El envío fue rechazado; revise el mensaje (no cuenta como envío válido).")
    marca = dt.datetime.now().strftime("%H%M%S")
    (RESULTADOS / f"envio_{hoy}_{marca}.json").write_text(
        json.dumps({"respuesta": resp, "status": r.status_code, "config_envio": {
            "proveedor": pred["proveedor"], "modelos": pred["modelos"], "corte": pred["corte"],
            "conteo": pred["conteo"], "tokens_entrada": pred["tokens_entrada"],
            "tokens_salida": pred["tokens_salida"]}}, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"\nRespuesta guardada en resultados/envio_{hoy}_{marca}.json. Tome la captura de pantalla de esta salida.")


def cmd_probar_modelo(args):
    cli = Cliente(args.proveedor)
    m = MODELOS[args.proveedor]
    if args.proveedor == "ollama":
        try:
            tags = requests.get(OLLAMA_URL.rstrip("/") + "/api/tags", timeout=10).json()
            print("Modelos disponibles en Ollama:", [t["name"] for t in tags.get("models", [])])
        except Exception as e:
            sys.exit(f"No hay Ollama en {OLLAMA_URL}: {e}")
    texto = open(RAIZ / "hc_es.txt", encoding="utf-8").read()
    for etapa in ("pequeno", "grande"):
        t0 = time.time()
        r = cli.preguntar(m[etapa], texto, 400)
        print(f"{etapa} ({m[etapa]}): {r}  [{time.time() - t0:.1f} s, tokens {cli.ultima}]")
    print(f"Tokens: entrada={cli.tokens_entrada} salida={cli.tokens_salida}")


def cmd_contar(_args):
    """Cuenta historias por tipo y estima tokens de la muestra con los supuestos del Capítulo 2."""
    from collections import Counter
    h = json.loads((DATOS / "historias.json").read_text(encoding="utf-8"))
    tipos = Counter(str(primero(x, ("tipo", "tipo_atencion", "categoria"), "sin_tipo")).lower() for x in h)
    print("Historias por tipo:", dict(tipos))
    n_hosp = sum(v for k, v in tipos.items() if "hosp" in k)
    n_cortas = len(h) - n_hosp
    tpw = 975 / 448  # tokens/palabra medidos en el Capítulo 2.1
    t_corta, t_hosp = round(1500 * tpw) + 700, round(5000 * tpw) + 700
    est_peq = n_cortas * t_corta + n_hosp * t_hosp
    print(f"Cortas={n_cortas}  Hospitalizaciones={n_hosp}")
    print(f"Estimado entrada modelo pequeño = {n_cortas} x {t_corta:,} + {n_hosp} x {t_hosp:,} = {est_peq:,} tokens")
    f = DATOS / "predicciones.json"
    if f.exists():
        d = json.loads(f.read_text(encoding="utf-8"))
        dud = d["conteo"]["dudosa"]
        prom = est_peq / max(len(h), 1)
        print(f"Dudosas={dud}  Estimado entrada modelo grande = {dud} x {prom:,.0f} = {dud * prom:,.0f} tokens")
        print(f"Estimado salida = 300 x 40 + {dud} x 350 = {300 * 40 + dud * 350:,} tokens")
        print(f"Real (Ollama): entrada={d['tokens_entrada']:,}  salida={d['tokens_salida']:,}")


def buscar_clave(o, claves):
    if isinstance(o, dict):
        for k in claves:
            if k in o and not isinstance(o[k], (dict, list)):
                return o[k]
        for v in o.values():
            x = buscar_clave(v, claves)
            if x is not None:
                return x
    return None


def cmd_resumen(_args):
    filas = []
    for f in sorted(RESULTADOS.glob("envio_*.json")):
        d = json.loads(f.read_text(encoding="utf-8"))
        resp = d["respuesta"]
        filas.append((buscar_clave(resp, ("f1", "F1")), buscar_clave(resp, ("precision", "precisión")),
                      buscar_clave(resp, ("recall",)), buscar_clave(resp, ("codigo_verificacion", "codigo")),
                      buscar_clave(resp, ("envio_id",)), buscar_clave(resp, ("recibido_en",)),
                      d["config_envio"]["corte"], f.name))
    filas.sort(key=lambda x: (x[0] or 0), reverse=True)
    print("F1 | precisión | recall | código | envio_id | recibido_en | corte | archivo")
    for fila in filas:
        print(" | ".join(str(x) for x in fila))


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("inspeccionar")
    p = sub.add_parser("registrar")
    p.add_argument("--nombre", required=True)
    p.add_argument("--integrantes", nargs="*")
    sub.add_parser("descargar")
    p = sub.add_parser("clasificar")
    p.add_argument("--proveedor", choices=["ollama", "anthropic", "heuristica"], default="ollama")
    p.add_argument("--corte", type=float, default=0.5, help="p mínima para etiquetar 'revisar' tras el modelo grande")
    p.add_argument("--limite", type=int, default=0, help="clasifica solo las primeras N historias (prueba)")
    p = sub.add_parser("enviar")
    p.add_argument("--dry-run", action="store_true")
    sub.add_parser("resumen")
    sub.add_parser("contar")
    p = sub.add_parser("recortar")
    p.add_argument("--corte", type=float, required=True)
    p = sub.add_parser("probar-modelo")
    p.add_argument("--proveedor", choices=["ollama", "anthropic"], default="ollama")
    a = ap.parse_args()
    {"inspeccionar": cmd_inspeccionar, "registrar": cmd_registrar, "descargar": cmd_descargar,
     "clasificar": cmd_clasificar, "enviar": cmd_enviar, "resumen": cmd_resumen,
     "probar-modelo": cmd_probar_modelo, "contar": cmd_contar, "recortar": cmd_recortar}[a.cmd](a)


if __name__ == "__main__":
    main()
