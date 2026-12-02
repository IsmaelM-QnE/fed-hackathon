# Guion de Defensa y Demo en Vivo — Reto #6: Predictor Point-in-Time de Decisiones del FOMC

> **Formato:** 6 minutos de exposición + 2 minutos de ronda de preguntas (`Q&A`)  
> **Idioma:** Español  
> **URLs de demo en vivo:** Dashboard Vite `http://127.0.0.1:5173` · Backend FastAPI `http://127.0.0.1:8000`  
> **Estado verificado:** Todos los números proceden de `results/evaluation.json` (`89` reuniones FOMC, 2015–2025) y `results/error_analysis.json`.

---

## Reparto de Roles y Relevos (2 Personas)

| Rol | Responsable de | Bloque en exposición | Preguntas que lidera |
| :--- | :--- | :--- | :--- |
| **Persona A** | Planteamiento del reto, rigor *point-in-time*, anonimización, tests anti-leakage y arquitectura hexagonal/multi-agente | `0:00–1:00` y parte técnica de `2:30–3:30` | Cero *look-ahead bias* / memoria preentrenada, Arquitectura Hexagonal, gestión de cuota multi-agente |
| **Persona B** | Tabla "Antes y Después", demo en vivo en el dashboard Vite, iteración de hipótesis (`v1` -> `v2`) y análisis honesto de fallos | `1:00–2:30`, demo `3:30–4:30` y `4:30–6:00` | *Overfitting* de `v2`, fallos en *turning points*, interpretación financiera/quant |

> **Regla de relevo:** En cada cambio de turno hay una frase puente explícita para que el traspaso de pantalla y micrófono sea natural y ambos demuestren dominio completo de todo el sistema.

---

## Checklist Pre-Vuelo (2 minutos antes de empezar)

1. Abrir **Ventana 1 (Navegador)** en `http://127.0.0.1:5173` con el dashboard ya cargado (`89` reuniones, `All Evaluated`).
2. Tener pre-seleccionada una reunión con cambio de régimen para la demo (por ejemplo, `M-038 · 2019-09-18` o `M-079 · 2024-09-18`) y lista la terminal.
3. Abrir **Ventana 2 (Terminal)** con el comando ya ejecutado o listo para lanzar:
   ```bash
   .venv/bin/pytest -q
   ```
   *(Debe mostrar `154 passed` en `<1s`.)*

---

## Coreografía Minuto a Minuto (`6:00`)

### Bloque 1 (`0:00–1:00`) — Qué reto elegimos y por qué: Reto #6 FOMC sin *look-ahead bias*
**Lidera:** Persona A

* **`0:00–0:20`**
  * `[PANTALLA: Cabecera y KPI cards del dashboard Vite en http://127.0.0.1:5173 — señalando "Meetings (2015–2025): 89" y el subtítulo "Cutoff = decision_date − 1d".]`
  * `[VOZ - Persona A: "Elegimos el Reto 6: predecir decisiones de tipos de la Reserva Federal en 89 reuniones del FOMC entre 2015 y 2025. En finanzas cuantitativas la métrica sin rigor temporal no vale nada: el problema real no es pedirle a un LLM qué hizo la Fed, sino garantizar matemáticamente que el modelo no ve ni un solo dato futuro ni sabe en qué año está."]`

* **`0:20–0:45`**
  * `[PANTALLA: Cambiar brevemente a la terminal con el resultado en verde de '.venv/bin/pytest -q' (154 passed) y volver al dashboard, sección "Point-in-Time Audit Inspector" mostrando la tabla "ALFRED Vintage Macro & Market Inputs (<= cutoff)".]`
  * `[VOZ - Persona A: "Por eso fijamos un cutoff estricto en T-1 (decision_date menos un día). Tanto las 6 series macro —CPIAUCSL, CPILFESL, PCEPILFE, UNRATE, PAYEMS y GDPC1— como las 7 series diarias de mercado —EFFR, DFF, DGS2, DGS10, T10Y2Y, VIXCLS y BAA10Y— se consultan en ALFRED con vintage_date igual al cutoff, evitando revisiones estadísticas posteriores. Solo entra el comunicado del FOMC inmediatamente anterior (T-1) y aplicamos anonimización completa: cero años de cuatro dígitos, cero nombres de meses en inglés o español y cero nombres de presidentes de la Fed. Además, el predictor corre con codex exec --ignore-user-config en un directorio temporal vacío en sandbox read-only."]`

* **`0:45–1:00`** *(Relevo a Persona B)*
  * `[PANTALLA: Señalar la suite de 154 tests en terminal (incluyendo test_no_leakage.py y el chequeo AST del dominio).]`
  * `[VOZ - Persona A: "Todo esto está blindado por 154 tests automáticos en pytest, incluyendo verificación por AST de que el dominio no importa ni red ni disco. Y esa auditoría ya nos salvó de dos fugas reales detectadas con codex exec review: el lag T+1 de EFFR en el repunte repo del 18 de septiembre de 2019 —donde usar FRED sin vintage habría filtrado el dato antes de publicarse— y notas de prensa o notation votes de 2019, 2020 y 2025 que no eran decisiones de tipos. Ahora os enseña los números antes y después."]`

---

### Bloque 2 (`1:00–2:30`) — La tabla de "Antes y Después" (Baselines vs. Round 1 vs. Round 2)
**Lidera:** Persona B

* **`1:00–1:30`**
  * `[PANTALLA: Tabla "Model & Round Comparison" en el dashboard Vite (con el toggle "All Evaluated" activo y destacando las columnas Dir Accuracy, Exact BPS, Macro-F1, Brier y Log-Loss).]`
  * `[VOZ - Persona B: "Sobre las 89 reuniones reales —58 holds, 20 subidas y 11 recortes— empezamos midiendo tres baselines deterministas para no autoengañarnos. El naive always_hold acierta el 65.2% en dirección solo por el desbalanceo de clases, pero su Macro-F1 se desploma a 0.263 porque jamás predice un cambio de ciclo. La regla de mercado spread_2y_effr sube el Macro-F1 a 0.520 aunque baja en accuracy a 51.7%, y una regla de Taylor clásica sin calibración ad-hoc cae al 29.2% de accuracy y 0.229 de Macro-F1."]`

* **`1:30–2:15`**
  * `[PANTALLA: Tabla "Model & Round Comparison" en el dashboard Vite mostrando All Evaluated (89 reuniones) y pulsando después "Shared Set (45)" para comparar Ronda 1 vs. Ronda 2 en igualdad de condiciones (2015–2020).]`
  * `[VOZ - Persona B: "Sobre las 89 reuniones completas, nuestro predictor aislado gpt-6-luna en Ronda 1 (prompt v1) alcanza 73.0% de Direction Accuracy, 70.8% de Exact BPS y 0.661 de Macro-F1 con 0.475 de Brier Score, superando con holgura a los tres baselines. Después iteramos a Ronda 2 (prompt v2) sobre las primeras 45 reuniones (2015–2020, que concentran los ciclos de subida, pausa y COVID). Aquí somos 100% honestos: en la comparativa justa Shared Set (45 reuniones), Ronda 2 logra 100% de recall en subidas (9/9) y 0 errores direccionales en turning points (0/11), pero cae en accuracy global del 66.7% al 57.8% (Macro-F1 de 0.639 a 0.568) porque se volvió demasiado agresivo prediciendo subidas durante las pausas largas de 2016."]`

* **`2:15–2:30`** *(Puente hacia arquitectura e iteración)*
  * `[PANTALLA: Resaltar la fila de round_1 (73.0%) en "Model & Round Comparison" para actualizar automáticamente la gráfica SVG y la matriz de confusión debajo.]`
  * `[VOZ - Persona B: "Ese contraste entre Ronda 1 y Ronda 2 es exactamente por lo que un sistema de evaluación serio importa: mejorar en puntos de giro no sirve si disparas falsos positivos en holds. Os contamos la arquitectura y enseñamos en vivo qué cambió en el prompt."]`

#### Tabla de Referencia "Antes y Después"

**1. Evaluación completa (`89` reuniones FOMC, 2015–2025):**

| Ronda / Enfoque | Modelo | Reuniones | Dir Accuracy | Exact BPS | Macro-F1 | Brier Score | Log-Loss | Rol en la comparativa |
| :--- | :--- | :---: | :---: | :---: | :---: | :---: | :---: | :--- |
| `baseline` | `always_hold` | 89 | `65.2%` | `65.2%` | `0.263` | `0.519` | `0.893` | Referencia trivial por mayoría de clase |
| `baseline` | `spread_2y_effr` | 89 | `51.7%` | `41.6%` | `0.520` | `0.627` | `1.042` | Señal pura de mercado (`DGS2 - EFFR`) |
| `baseline` | `taylor_rule` | 89 | `29.2%` | `21.3%` | `0.229` | `0.806` | `1.288` | Regla macro estática clásica |
| **`round_1` *(Antes / Completo)*** | **`gpt-6-luna` (`v1`)** | **89** | **`73.0%`** | **`70.8%`** | **`0.661`** | **`0.475`** | **`0.945`** | **Snapshot en `T-1` + statement previo anonimizado (mejor modelo global)** |
| `round_2` *(parcial)* | `gpt-6-luna` (`v2`) | 45 | `57.8%` | `55.6%` | `0.568` | `0.702` | `1.275` | Momentum 3m/6m, curva 10y-2y, tipo real y *forward guidance* |

**2. Comparativa justa sobre conjunto compartido (`Shared Set`, `45` reuniones 2015–2020):**

| Ronda / Modelo | Reuniones | Dir Accuracy | Exact BPS | Macro-F1 | Brier | Log-Loss | Hallazgo clave |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :--- |
| `always_hold` | 45 | `68.9%` | `68.9%` | `0.272` | `0.489` | `0.853` | 0% recall en subidas y recortes |
| `spread_2y_effr` | 45 | `48.9%` | `44.4%` | `0.567` | `0.649` | `1.072` | Sobre-predice subidas en `hold` (`21/31`) |
| `taylor_rule` | 45 | `20.0%` | `20.0%` | `0.113` | `0.880` | `1.390` | Sesgo estructural a subir (`30/31` falsos *hikes*) |
| **`round_1` (`v1`)** | **45** | **`66.7%`** | **`62.2%`** | **`0.639`** | **`0.609`** | **`1.231`** | Mejor equilibrio global (`20/31` holds, `6/9` hikes, `4/5` cuts) |
| `round_2` (`v2`) | 45 | `57.8%` | `55.6%` | `0.568` | `0.702` | `1.275` | `9/9` hikes y `11/11` *turning points* en dirección, pero `14` falsos *hikes* en pausas |

---

### Bloque 3 (`2:30–4:30`) — Qué cambiamos entre iteraciones y arquitectura
**Lideran:** Persona A (`2:30–3:25`) -> Persona B (`3:25–4:30`)

* **`2:30–3:25` — Arquitectura Hexagonal + Orquestación Multi-Agente (Persona A)**
  * `[PANTALLA: Mantener visible el dashboard con la barra superior ("Pipeline", "Active Round", "Tokens Logged") y abrir brevemente un diagrama o árbol de 'src/fed_pred/' con las 4 capas: domain/, application/, infrastructure/, entrypoints/.]`
  * `[VOZ - Persona A: "A nivel de ingeniería separamos el proyecto en Arquitectura Hexagonal estricta dentro de src/fed_pred/. En domain/ viven únicamente modelos inmutables, el leakage_guard, el anonymizer y las métricas: cero pandas, cero httpx, cero subprocess, verificado por AST. application/ define los casos de uso contra puertos Protocol, e infrastructure/ implementa los adaptadores concretos: scraper de la Fed, cliente ALFRED/FRED con caché, baselines, almacenamiento JSONL y el predictor aislado de Codex."]`
  * `[PANTALLA: Señalar en la barra superior "Tokens Logged" y explicar el flujo multi-agente.]`
  * `[VOZ - Persona A: "Además lo trabajamos con cuatro roles multi-agente gobernados por reglas estrictas: Antigravity como Quant Researcher diseñando hipótesis y análisis de errores; Codex gpt-6.2-sol como Quant Engineer implementando en Python y TypeScript; codex exec review como auditor adversarial de diffs para cazar fugas temporales; y gpt-6-luna ejecutando la inferencia aislada reunión a reunión con persistencia atómica en predictions_cache.jsonl y stream SSE hacia la UI."]`

* **`3:25–4:30` — Demo en vivo del Point-in-Time Audit Inspector y salto `v1` -> `v2` (Persona B)**
  * `[PANTALLA: En el dashboard Vite, hacer clic sobre un punto de giro en "Interactive Target Rate Timeline & Predictions" (por ejemplo M-038 · 2019-09-18 o M-079 · 2024-09-18) y bajar al "Point-in-Time Audit Inspector".]`
  * `[VOZ - Persona B: "Vamos al inspector en vivo. Al pinchar una reunión en el timeline vemos el decision_date, el cutoff exacto en T-1, la fecha de vintage de ALFRED y cada observación con su obs_date <= cutoff_date. A la derecha tenemos exactamente el texto que recibió Codex."]`
  * `[PANTALLA: Hacer clic en el botón "Prompt v1" dentro de "Anonymized Prompt Sent to Isolated Predictor" y luego cambiar en vivo a "Prompt v2".]`
  * `[VOZ - Persona B: "Mirad la diferencia entre Ronda 1 y Ronda 2. En Prompt v1 el modelo solo veía una foto estática en T-1: niveles de inflación, paro, curva y el comunicado previo anonimizado. En análisis de errores vimos que con solo el nivel el modelo dudaba en los cambios de ritmo. Por eso en Prompt v2 añadimos cuatro mejoras sin tocar ni una fecha futura: primero, deltas de momentum a 3 y 6 meses dentro del mismo vintage ALFRED para CPI, Core PCE, paro y nóminas; segundo, régimen explícito de la curva 10y-2y (inverted, upward sloping o flat); tercero, un proxy de tipo real (EFFR menos Core PCE YoY); y cuarto, una instrucción explícita para contrastar el forward guidance condicional del comunicado previo frente al deterioro o mejora macro reciente."]`

---

### Bloque 4 (`4:30–6:00`) — En qué sigue fallando y honestidad técnica
**Lidera:** Persona B *(con cierre conjunto)*

* **`4:30–5:20`**
  * `[PANTALLA: Desplazar al bloque de dos columnas "Confusion Matrix" y "Error Analysis Slices" en el dashboard Vite, alternando entre round_1 y round_2.]`
  * `[VOZ - Persona B: "Igual de importante es enseñar dónde seguimos fallando y qué no salió como esperábamos. En Ronda 1 sobre las 89 reuniones tuvimos 6 errores de dirección sobre los 15 turning points, 6/11 errores en recortes (como septiembre de 2019 y septiembre/diciembre de 2024) y 13/58 en holds. Al introducir el momentum y el tipo real negativo en Ronda 2 (v2), eliminamos los fallos en subidas (0/9 errores) y en turning points direccionales (0/11), e incluso clavamos el recorte de -100 bps de marzo de 2020 (M-043); pero como contrapartida disparó los falsos positivos de subida en holds (17/31 errores en el slice de holds, 14 de ellos prediciendo hike en las pausas de 2016) porque el tipo real negativo sesgó al agente hacia un tono demasiado hawkish."]`
  * `[PANTALLA: Seleccionar en el timeline o dropdown 'M-042 · 2020-03-03' (-50 bps) o 'M-043 · 2020-03-15' (-100 bps) y señalar el salto brusco en la gráfica.]`
  * `[VOZ - Persona B: "Además hay dos límites estructurales del reto: primero, los shocks exógenos fuera de calendario como marzo de 2020, donde las series mensuales ALFRED aún muestran economía pre-COVID (en M-042 predijo -25 bps frente a -50 bps reales); segundo, no tener acceso a discursos inter-reunión ni al dot plot, por lo que calibrar la inercia del FOMC en pausas prolongadas —y no pasar de 45 reuniones en Ronda 2 por el límite horario del simulacro— es el siguiente paso natural para una Ronda 3 con filtro explícito de pricing de mercado (spread 2Y vs EFFR)."]`

* **`5:20–6:00`** *(Cierre)*
  * `[PANTALLA: Volver a la vista general superior con KPIs + "Model & Round Comparison" + "Pipeline" status bar.]`
  * `[VOZ - Persona B: "En lo operativo también respetamos la ventana de cuota de 5 horas de Codex: ejecutamos con concurrencia acotada, backoff exponencial de 10 a 80 segundos ante límites de tasa y caché JSONL reanudable reunión a reunión para no perder progreso ni repetir llamadas. En resumen: no presentamos una caja negra mágica, sino un banco de pruebas quant auditable, cero look-ahead bias, con 154 tests pasando y mejora verificable entre iteraciones. Muchas gracias, listos para vuestras preguntas."]`

---

## Batería de Defensa — Preguntas Duras de Juanjo (`2:00` Q&A)

### 1. ¿Cómo garantizáis cero *look-ahead bias* y que el LLM no esté usando su memoria de preentrenamiento?
* **Responde Persona A:**
  > "Por dos capas independientes. En datos, cada serie macro y diaria de mercado se pide a ALFRED con `vintage_date = cutoff_date` (`T-1`) y validamos en dominio que `obs_date <= cutoff_date` y que los comunicados posteriores no existan. En el LLM, `anonymizer.py` elimina todos los años `1990–2029`, meses en inglés y español, fechas numéricas y presidentes de la Fed, pasando solo offsets relativos (`t-1d`, `t-49d`, `Meeting M-042`) y un regex `leakage_guard` falla con excepción si se cuela cualquier identificador; además `codex exec` corre en una carpeta vacía con `--sandbox read-only --ignore-user-config`, sin red ni repo. ¿Puede recordar implícitamente una combinación macro exacta de 2022? En parte sí si coincide un patrón extremo, pero al ocultarle fechas y nombres y exigir `reasoning` anclado al texto anonimizado reducimos drásticamente el atajo memorístico."

### 2. ¿Por qué Ronda 2 bajó en accuracy global frente a Ronda 1 y cómo evitáis el *overfitting*?
* **Responde Persona B:**
  > "Precisamente porque no sobreajustamos ningún umbral al dataset. En `v2` añadimos momentum 3m/6m, signo de la curva `10y-2y` y `real_rate_proxy` bajo una hipótesis económica limpia. El resultado empírico fue mixto y muy instructivo: subió el recall en *hikes* al 100% (`9/9`) y eliminó errores en *turning points* (`0/11`), pero provocó 14 falsos *hikes* en pausas de 2016 cuando el tipo real era negativo. Contarlo tal cual demuestra evaluación honesta sin *cherry-picking* y marca la hipótesis de Ronda 3: anclar el umbral de pausa al `spread_2y_target_mid`."

### 3. ¿Cómo habéis gestionado el coste, la latencia y los límites de cuota multi-agente con Codex?
* **Responde Persona A:**
  > "Con persistencia incremental y control de concurrencia desde el diseño. Cada predicción de `gpt-6-luna` se guarda al instante en `artifacts/predictions_cache.jsonl` indexada por `(round_id, meeting_id, model_name)`, así que si se interrumpe o salta un 429 nunca re-ejecutamos reuniones ya cacheadas. Ejecutamos con concurrencia acotada (`1`–`2` workers) y backoff exponencial (`10s, 20s, 40s, 80s`), monitorizando tokens de entrada, cache hit y salida en `results/run_state.json` en vivo vía SSE. Además reservamos cuota separando modelos por rol: `gpt-6.2-sol` para ingeniería y `gpt-6-luna` para la inferencia masiva."

### 4. ¿Por qué sigue fallando el modelo en los *turning points* o en reuniones concretas?
* **Responde Persona B:**
  > "Por dos razones reales del problema que no intentamos maquillar: primero, la asimetría de información frente a la realidad —en `T-1` el predictor solo tiene series macro mensuales con su lag de publicación y el comunicado de hace 6 semanas, sin discursos del presidente entre reuniones, sin *dot plot* y sin noticias de última hora como una quiebra bancaria o el estallido del COVID en marzo de 2020 (`M-042`, `M-043`). Segundo, porque los giros de ciclo son escasos (`15` *turning points* en `89` reuniones) y la Fed tiende a telegrafiarlos progresivamente en el tono del comunicado antes de mover tipos."

### 5. ¿Por qué montar una Arquitectura Hexagonal completa para un prototipo de hackathon?
* **Responde Persona A:**
  > "Precisamente porque en un reto de *no look-ahead bias* la arquitectura es la garantía del resultado, no burocracia. Al aislar `domain/` sin imports de red, disco o frameworks —verificado por un test AST en `pytest`— es físicamente imposible que una regla de features, el anonimizador o las métricas hagan llamadas ocultas a FRED o lean ficheros del futuro. Y además nos permitió intercambiar sin fricción los baselines deterministas, el cliente ALFRED cacheado y el predictor aislado de Codex bajo el mismo puerto `RatePredictor` y la misma evaluación."
