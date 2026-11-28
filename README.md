# Guía paso a paso — Proyecto de Aula Corte 3 (Windows + Ollama, modelo del lab)

**Lo que vamos a hacer:**
- correr el prototipo en **Windows**;
- clasificar con el **modelo de los labs del curso** (S14–S16);
- **registrar el equipo** en la API (todavía no está registrado);
- llevar todo **hasta la entrega** del PDF en Teams.

**Plazo:** sábado 28 de noviembre de 2026, 23:59. Máximo 20 envíos por día: hoy y mañana dan hasta 40.

**Plan de tiempo**
- **Viernes en la noche:** pasos 1 a 8 (instalación, registro, primera clasificación y primeros envíos).
- **Sábado en la mañana:** pasos 9 a 11 (mejorar el F1 y sacar evidencias).
- **Sábado en la tarde:** pasos 12 a 16 (completar el documento y entregar).

Todos los comandos son para **PowerShell**. Para abrirla: clic derecho en la carpeta del proyecto → *Abrir en Terminal*.

---

## Paso 1 · Instalar Python (10 min)

1. Descargue Python 3.12 desde python.org → *Downloads* → *Windows*.
2. En la primera pantalla del instalador marque **"Add python.exe to PATH"** y luego *Install Now*.
3. Cierre y vuelva a abrir PowerShell. Verifique con:
   ```powershell
   python --version
   ```
   Debe responder `Python 3.12.x`.

## Paso 2 · Instalar Tesseract con español (10 min)

1. Busque "UB Mannheim tesseract" y descargue el instalador de 64 bits (`tesseract-ocr-w64-setup-5.x.x.exe`).
2. En la pantalla *Choose Components* abra **Additional language data (download)** y marque **Spanish**.
3. Deje la ruta por defecto: `C:\Program Files\Tesseract-OCR`. El prototipo la encuentra solo, aunque no esté en el PATH.
4. Verifique:
   ```powershell
   & "C:\Program Files\Tesseract-OCR\tesseract.exe" --list-langs
   ```
   Debe aparecer `spa`.

## Paso 3 · Preparar el proyecto (5 min)

1. Descomprima `prototipo_glosas.zip`, por ejemplo en `C:\proyecto\prototipo`.
2. Abra PowerShell en esa carpeta e instale las dependencias:
   ```powershell
   pip install -r requirements.txt
   ```
3. Mida el tokenizador (evidencia del Capítulo 2.1):
   ```powershell
   python medir_tokens.py hc_es.txt hc_en.txt
   ```
   Debe dar 2,176 tokens/palabra en español y 1,715 en inglés. **Tome captura** de la ventana con la fecha y la hora del computador visibles.

## Paso 4 · Montar el modelo del lab con Ollama (20 min)

"El modelo de los labs" es el del **Lab Inferencia (S14)**: Ollama con `qwen2.5:1.5b`. En el lab corría en una EC2 t3.medium sin GPU, que lee unos 37 tokens/s. La muestra de 300 historias son unos 1,65 millones de tokens, así que **en la EC2 tardaría más de 12 horas**. Por eso lo recomendado es correr Ollama **en su propio PC**: es el mismo modelo y la misma API, pero mucho más rápido si el PC tiene tarjeta NVIDIA.

1. Revise si tiene GPU NVIDIA: `nvidia-smi` (si muestra una tabla con la tarjeta y su memoria, sí la tiene).
2. Instale Ollama: `winget install Ollama.Ollama` (o descárguelo de ollama.com). Cierre y abra PowerShell.
3. Descargue el modelo del lab: `ollama pull qwen2.5:1.5b`
4. Opcional, si la GPU tiene 8 GB o más: `ollama pull qwen2.5:7b` y úselo como modelo grande:
   ```powershell
   $env:MODELO_PEQUENO = "qwen2.5:1.5b"
   $env:MODELO_GRANDE = "qwen2.5:7b"
   ```
5. Pruebe: `python prototipo.py probar-modelo`. Debe listar los modelos y dar dos respuestas con su tiempo y sus tokens.

**Alternativa: usar la EC2 del lab.** Si prefieren correrlo en AWS Academy (más fiel al lab, pero mucho más lento), creen la instancia como en el lab, instalen Ollama allí y abran un túnel desde su PC; así el prototipo la ve como si fuera local:
```powershell
ssh -i $HOME\Downloads\labsuser.pem -N -L 11434:localhost:11434 ubuntu@IP_PUBLICA
```
Dejen esa ventana abierta y trabajen en otra.

## Paso 5 · API de la clínica

Los campos ya están verificados contra la especificación de la API (`/api/clinica/openapi.json`, 27-nov-2026): el registro usa `nombre` e `integrantes`, y la priorización recibe una lista de exactamente 300 objetos con `id`, `riesgo` (`bajo`/`revisar`), `causa` (`cie10_no_coincide`, `falta_soporte`, `tarifa_contrato`), `confianza`, `modelo` y los tokens por historia. Corran `python prototipo.py inspeccionar` solo para confirmar que la API responde.

## Paso 6 · Registrar el equipo — UNA sola vez (5 min)

1. Acuerden el nombre del equipo entre los dos. **Solo una persona registra.**
2. Corra:
   ```powershell
   python prototipo.py registrar --nombre "NOMBRE DEL EQUIPO" --integrantes "Andrés Mendoza Villarreal" "NOMBRE INTEGRANTE 2"
   ```
3. Escriba `si` para confirmar.
4. Inmediatamente **copie `.token_equipo.json`** a un lugar seguro (por ejemplo, envíeselo a su compañero por un chat privado). El token no se puede recuperar, y crear otro equipo anula el criterio 5.
5. Si el registro responde error, **no lo repita a ciegas**: lea el mensaje, corrija CONFIG y solo entonces vuelva a intentar.

## Paso 7 · Descargar historias y tarifas (5 min)

```powershell
python prototipo.py descargar
python prototipo.py contar
```
- `descargar` debe decir **300 historias** y **60 escaneadas**. Si dice 0 escaneadas, abra `datos\historias.json`, busque cómo se llama el campo de la imagen y agréguelo a `CLAVES_IMAGEN` en `prototipo.py`.
- Si las escaneadas llegan como PDF, instale *poppler for Windows* y agregue su carpeta `bin` al PATH.
- `contar` muestra cuántas son cortas y cuántas hospitalizaciones. Anótelo para el Capítulo 6.3.

## Paso 8 · Clasificar y hacer el primer envío (30–90 min, según la velocidad del lab)

```powershell
python prototipo.py clasificar
python prototipo.py enviar --dry-run
python prototipo.py enviar
```
1. `clasificar` imprime una línea por historia y al final el reparto (ocr, bajo, dudosa, revisar, tarifa) y los **tokens reales**. Deje la ventana abierta mientras termina.
2. `enviar --dry-run` muestra el JSON sin enviarlo. Compárelo con el ejemplo de `/docs`.
3. `enviar` hace el envío real e imprime precisión, recall, F1 y el código de verificación. La respuesta se guarda sola en la carpeta `resultados\`.

## Paso 9 · Subir el F1 (sábado en la mañana; meta ≥ 0,70)

Puede volver a enviar **sin volver a llamar al modelo**: el comando `recortar` cambia solo el corte de decisión sobre los puntajes ya calculados.
```powershell
python prototipo.py recortar --corte 0.40
python prototipo.py enviar
```
Cambie `0.40` por el valor que quiera probar. Las historias marcadas por tarifas siempre quedan en «revisar».

**Cómo leer el resultado**
- **Recall bajo** (se escapan glosas) → baje el corte: 0,40 → 0,35 → 0,30.
- **Precisión baja** (marca de más) → suba el corte: 0,55 → 0,60.
- **Muy pocas historias en «revisar»** (menos de 20 % de las 300) → el modelo es muy optimista. Pruebe cortes bajos.
- **Si ningún corte pasa de 0,55:** mejore las `INSTRUCCIONES` de `prototipo.py` con lo que vea en las historias (qué soportes se exigen, cómo aparece el código facturado) y vuelva a clasificar.

Lleve una **bitácora** (en el Bloc de notas sirve) con: hora, corte o cambio, precisión, recall, F1. Al final:
```powershell
python prototipo.py resumen
```
Lista todos los envíos, el mejor primero. No pase de 20 envíos en el día; el script se detiene solo al llegar a 20.

## Paso 10 · Evidencias del mejor envío (15 min)

1. Con `resumen` identifique el mejor envío y abra su archivo en `resultados\`.
2. Copie **exactamente** estos datos:
   - código de verificación
   - `envio_id`
   - `recibido_en`
   - precisión, recall y F1
3. **Captura:** abra ese archivo JSON (o la salida de la terminal de ese envío) y tome la captura con Win + Shift + S.
4. Corra `python prototipo.py contar` con las predicciones de ese envío para tener tokens **estimados contra reales** (Capítulo 6.3).
5. Busque **dos o tres errores concretos** en `datos\predicciones.json`. Por ejemplo, historias escaneadas con `conf_ocr` bajo, o historias en «bajo» que en el texto mencionan algo «pendiente». Anote el id y por qué cree que falló.

## Paso 11 · Publicar el código (10 min)

1. Cree un repositorio en github.com (*New repository*), por ejemplo `prototipo-glosas-cuc`.
2. Suba los archivos: botón *uploading an existing file* → arrastre todo **menos** `.token_equipo.json` y `.respuesta_registro.json`.
3. Copie el enlace para el Capítulo 6.

## Paso 12 · AWS Pricing Calculator (15 min)

1. Entre a **calculator.aws** → *Create estimate*.
2. En el buscador escriba **Amazon EC2** → *Configure*.
3. Configure el servicio:
   - *Choose a Region*: **US East (N. Virginia)**
   - *Operating system*: **Linux**, *Tenancy*: **Shared Instances**
   - *Workloads*: **Constant usage**
   - *Instance type*: escriba **g6e.xlarge** y selecciónela (4 vCPU, 32 GiB, 1 × L40S)
   - *Usage*: **730** hours per month
   - *Pricing model*: **On-Demand**
   - *Amazon Elastic Block Store (EBS)*: **gp3**, **200 GB**
4. Clic en *Save and add service*.
5. Agregue un **segundo EC2** igual pero con **300** horas/mes (escenario de 10 h/día del Capítulo 4).
6. Clic en *View summary* → *Share* → *Agree and continue* → copie el enlace público.
7. **Tome captura** del resumen.
8. Si el precio por hora no es USD 1,861, cambie la cifra en el documento: Capítulo 2.5, tabla 4.1 y Fuentes.

## Paso 13 · Otras capturas de precios (10 min)

1. `platform.claude.com/docs/en/about-claude/pricing` → captura de la tabla con Haiku 5.5 y Sonnet 5.5 (se usan en la comparación del Capítulo 2.5).
2. TRM del día: captura de la página de la Superintendencia Financiera o de dolar-colombia.com.
3. Opcional: precio de la L40S (página de GPU Poet) y, si pueden, una cotización real del servidor con GPU para reemplazar el supuesto de USD 12.000.

## Paso 14 · Completar el documento (1–2 h)

Abra el documento y busque (Ctrl + F) **[COMPLETAR]**, **[INSERTAR]** y **[REVISAR]**. Lista de lo que hay que llenar:

**Portada**
- [ ] Revise que los nombres de los integrantes estén como deben salir en la nota.
- [ ] Cédulas, grupo e integrante 2.
- [ ] Nombre del equipo registrado en la API.

**Capítulo 6**
- [ ] F1 del mejor envío en el primer párrafo.
- [ ] Enlace del repositorio y nombre del equipo.
- [ ] En 6.1, puntos 4 y 5: nombre del modelo del lab usado en cada etapa.
- [ ] Tabla 6.2 completa y la captura en [INSERTAR].
- [ ] Tabla 6.3 con los números de `contar`, más un párrafo que explique la diferencia. Si el lab usa un modelo Qwen, el tokenizador es el mismo que el del Capítulo 2 y la diferencia debería ser pequeña. Si es otro modelo (Llama, Mistral…), la diferencia viene del tokenizador.
- [ ] 6.4 con sus dos o tres errores reales (id de la historia, qué pasó, por qué).

**Fuentes**
- [ ] Enlace de su estimación de AWS.

**Revisión general**
- [ ] Lea el **Capítulo 0** y reescriba con sus palabras lo que haga falta. La rúbrica exige observaciones propias, y ustedes responden por todo.
- [ ] Ajuste la **declaración de uso de IA** a lo que realmente hicieron.
- [ ] Relea la cita de la gerente y confirme que cada decisión responde a algo que ella pidió o a un dato del caso.

## Paso 15 · Exportar a PDF (10 min)

1. En el documento, menú de descarga/exportar → **PDF**.
2. Abra el PDF y revise cuatro cosas:
   - que salgan completos los dos diagramas (Capítulos 1 y 4);
   - que las tablas no queden cortadas;
   - que no quede ningún [COMPLETAR];
   - que las capturas se vean.

## Paso 16 · Entregar

1. Microsoft Teams → el equipo del curso → *Tareas* → Proyecto de Aula Corte 3.
2. Adjunte el PDF (uno por equipo) → *Entregar*.
3. Hágalo **antes de las 23:59 del sábado 28**: las entregas tardías no se califican.

---

### Si algo falla

| Síntoma | Causa probable | Qué hacer |
| --- | --- | --- |
| `python` no se reconoce | No se marcó "Add to PATH" | Reinstale Python marcando la casilla |
| `TesseractNotFoundError` | Tesseract en otra ruta | `$env:TESSERACT_CMD = "C:\ruta\tesseract.exe"` |
| `Failed loading language 'spa'` | Falta el idioma español | Reinstale Tesseract marcando Spanish |
| No se puede ejecutar scripts en PowerShell | Política de ejecución | `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned` |
| 401/403 en la API de la clínica | Cabecera del token distinta | Ajuste `HEADER_TOKEN` y `PREFIJO_TOKEN` en CONFIG |
| 422 al enviar | Nombres de campos distintos a `/docs` | Compare `enviar --dry-run` con `/docs` y ajuste CONFIG |
| Clasificar tarda horas | El modelo del lab es lento | Déjelo corriendo; no cierre PowerShell ni suspenda el PC |

Ante cualquier error, copie el mensaje completo y envíeselo a Claude.
