# Guion de Defensa y Demo en Vivo — Central Bank Intelligence (Reto #6: Fed + BCE point-in-time)

> **Ponentes:** César e Ismael  
> **Formato:** 6 minutos de exposición + 2 minutos de preguntas (`Q&A`)  
> **Idioma:** Español  
> **URLs de demo:** Dashboard `http://127.0.0.1:5173` · API `http://127.0.0.1:8000`  
> **Origen de las cifras:** Fed en `results/evaluation.json` y `results/error_analysis.json` (`89` reuniones FOMC, 2015–2025). BCE en `results/ecb/` (`88` reuniones del Consejo de Gobierno, 2015–2025).

**Mensaje único que debe quedar:** no es otro predictor de tipos. Es una plataforma que **explica y audita** una decisión monetaria usando solo la información disponible el día anterior.

---

## Reparto de roles

| Ponente | Responsable de | Bloques | Preguntas que lidera |
| :--- | :--- | :--- | :--- |
| **César** | Planteamiento, rigor *point-in-time*, anonimización, tests anti-leakage, arquitectura hexagonal multi-banco y pipeline del BCE | `0:00–1:00`, `2:30–3:25` | 1, 3, 5 y 6 |
| **Ismael** | Demo del producto (Overview, AI analysis, Backtesting, Audit), iteración `v1` → `v2` y análisis honesto de fallos | `1:00–2:30`, `3:25–6:00` | 2, 4 y 7 |

> **Regla de relevo:** cada cambio de turno lleva una frase puente explícita. Los dos deben poder responder cualquier pregunta; el reparto solo indica quién empieza.

---

## Checklist previo (2 minutos antes)

1. Arrancar los dos procesos:
   ```bash
   .venv/bin/uvicorn fed_pred.entrypoints.api:app --host 127.0.0.1 --port 8000
   cd frontend && npm run dev
   ```
2. **Ventana 1 (navegador):** `http://127.0.0.1:5173` en la sección **Overview**, con las dos tarjetas (Federal Reserve y European Central Bank) cargadas.
3. **Ventana 2 (terminal):** tener ya ejecutado `.venv/bin/pytest -q`. Debe mostrar `167 passed`.
4. Dejar preparadas dos pestañas del navegador: `#/audit/fed/M-038` (recorte del 18-09-2019) y `#/backtesting/fed`.

---

## Mapa de la interfaz (para no perderse en la demo)

| Sección | Pregunta que responde | Qué enseñar |
| :--- | :--- | :--- |
| **Overview** | ¿Qué esperaba el modelo y qué pasó? | Tarjeta por banco: tipo vigente, última reunión evaluada, llamada con distribución cut / hold / hike y si acertó |
| **Macro dashboard** | ¿Qué está moviendo los tipos? | Indicadores por bloques (inflación, empleo, crecimiento, condiciones financieras, política), siempre con el valor publicado a fecha de corte |
| **AI analysis** | ¿Por qué lo esperaba? | Conclusión del modelo, factores que cita literalmente, comparación entre rondas y reglas deterministas de contraste |
| **Backtesting** | ¿Es fiable? | KPIs, comparación de modelos, línea temporal de aciertos y fallos, matriz de confusión, calibración, puntos de giro |
| **Point-in-time audit** | ¿Cómo sé que no hay trampa? | Expediente por reunión: comprobaciones anti-leakage, series con su vintage, comunicado previo, prompt anonimizado, descarga JSON |

El selector **Federal Reserve / European Central Bank** de la barra superior cambia de banco en cualquier sección.

---

## Coreografía minuto a minuto (`6:00`)

### Bloque 1 (`0:00–1:00`) — Qué problema resolvemos y por qué es difícil
**Lidera:** César

* **`0:00–0:20`**
  * `[PANTALLA: Overview, con las dos tarjetas de banco y el aviso "Historical backtest, not a live forecast".]`
  * `[VOZ - César: "Elegimos el Reto 6: anticipar decisiones de tipos de un banco central. Lo hemos hecho para dos: 89 reuniones de la Reserva Federal y 88 del BCE, entre 2015 y 2025. El problema real no es preguntarle a un LLM qué hizo la Fed; es garantizar que el modelo no ve ni un dato futuro ni sabe en qué año está. Sin ese rigor, cualquier métrica es humo."]`

* **`0:20–0:45`**
  * `[PANTALLA: Terminal con 'pytest -q' en verde (167 passed). Volver al navegador en "Point-in-time audit", reunión M-038, bloque "Point-in-time checks" con todo en Pass.]`
  * `[VOZ - César: "Fijamos un corte estricto: el día anterior a la decisión. Las series macro y de mercado se piden a ALFRED en su versión publicada ese día, sin revisiones posteriores. Solo entra el comunicado de la reunión anterior, y el prompt va anonimizado: sin años, sin nombres de meses y sin nombres de presidentes. El modelo corre aislado, en un directorio vacío y en solo lectura. Estas comprobaciones que veis en verde se recalculan en vuestro navegador a partir del paquete en bruto."]`

* **`0:45–1:00`** *(Relevo a Ismael)*
  * `[PANTALLA: Terminal, señalando los 167 tests.]`
  * `[VOZ - César: "Todo está blindado por 167 tests, incluida una verificación por AST de que el dominio no toca ni red ni disco. Esa auditoría ya nos cazó dos fugas reales: el retraso de un día del tipo efectivo en el repunte repo de septiembre de 2019, y notas de prensa que no eran decisiones de tipos. Ismael os enseña el producto y los números."]`

---

### Bloque 2 (`1:00–2:30`) — El producto y los resultados
**Lidera:** Ismael

* **`1:00–1:25`**
  * `[PANTALLA: Overview, tarjeta Federal Reserve. Señalar la llamada del modelo, las barras de probabilidad por nivel de tipos y la marca "Incorrect".]`
  * `[VOZ - Ismael: "Esta es la pantalla principal. Para la última reunión del dataset, diciembre de 2025, el modelo esperaba mantener tipos con un 68% de confianza y la Fed bajó 25 puntos básicos. Lo enseñamos fallando a propósito: la tarjeta muestra siempre la distribución completa y el resultado real, acierte o no. Y es un backtest histórico, no una predicción en vivo; lo dice el aviso de arriba."]`

* **`1:25–2:15`**
  * `[PANTALLA: Backtesting (Fed). KPIs y gráfico "Model comparison". Después pulsar "Shared meetings (45)".]`
  * `[VOZ - Ismael: "¿Es fiable? Sobre 89 reuniones —58 mantenimientos, 20 subidas y 11 recortes— medimos primero tres reglas deterministas para no autoengañarnos. 'Mantener siempre' acierta el 65,2% solo por el desbalanceo, con un Macro-F1 de 0,263 porque nunca predice un giro. El diferencial del bono a 2 años se queda en el 51,7% y la regla de Taylor en el 29,2%. Nuestro predictor aislado, en la ronda 1, llega al 73,0% en dirección, 70,8% en puntos básicos exactos y 0,661 de Macro-F1. La ronda 2 solo cubre 45 reuniones, así que para compararlas en justicia pulsamos 'Shared meetings': ahí la ronda 1 hace un 66,7% y la ronda 2 baja al 57,8%."]`

* **`2:15–2:30`** *(Puente a arquitectura)*
  * `[PANTALLA: Mismo Backtesting, con el aviso "Models cover different meetings" visible al volver a "All evaluated".]`
  * `[VOZ - Ismael: "La propia interfaz avisa cuando los modelos no cubren las mismas reuniones. César os cuenta cómo está construido para que sirva igual para dos bancos centrales."]`

#### Tablas de referencia

**Fed, evaluación completa (`89` reuniones):**

| Modelo | Reuniones | Dirección | Bps exactos | Macro-F1 | Brier | Log-loss |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: |
| `always_hold` | 89 | `65.2%` | `65.2%` | `0.263` | `0.519` | `0.893` |
| `spread_2y_effr` | 89 | `51.7%` | `41.6%` | `0.520` | `0.627` | `1.042` |
| `taylor_rule` | 89 | `29.2%` | `21.3%` | `0.229` | `0.806` | `1.288` |
| **`gpt-6-luna` ronda 1 (`v1`)** | **89** | **`73.0%`** | **`70.8%`** | **`0.661`** | **`0.475`** | **`0.945`** |
| `gpt-6-luna` ronda 2 (`v2`, parcial) | 45 | `57.8%` | `55.6%` | `0.568` | `0.702` | `1.275` |

**Fed, mismas `45` reuniones (2015–2020):**

| Modelo | Dirección | Macro-F1 | Hallazgo |
| :--- | :---: | :---: | :--- |
| `always_hold` | `68.9%` | `0.272` | Nunca predice subidas ni recortes |
| `spread_2y_effr` | `48.9%` | `0.567` | Predice subida en `21` de `31` mantenimientos |
| `taylor_rule` | `20.0%` | `0.113` | Predice subida en `30` de `31` mantenimientos |
| **Ronda 1 (`v1`)** | **`66.7%`** | **`0.639`** | Mejor equilibrio: `20/31` mantenimientos, `6/9` subidas, `4/5` recortes |
| Ronda 2 (`v2`) | `57.8%` | `0.568` | `9/9` subidas y `0` fallos de dirección en `11` puntos de giro, pero `14` subidas falsas en pausas |

**BCE, solo reglas deterministas (`88` reuniones: 67 mantenimientos, 11 recortes, 10 subidas):**

| Modelo | Dirección | Bps exactos | Macro-F1 | Brier |
| :--- | :---: | :---: | :---: | :---: |
| `always_hold` | `76.1%` | `76.1%` | `0.288` | `0.431` |
| `spread_3m_dfr` | `78.4%` | `76.1%` | `0.405` | `0.511` |
| `taylor_rule` (solo inflación) | `26.1%` | `19.3%` | `0.292` | `0.836` |

---

### Bloque 3 (`2:30–4:30`) — Cómo está construido y qué cambió entre iteraciones
**Lideran:** César (`2:30–3:25`) → Ismael (`3:25–4:30`)

* **`2:30–3:00` — Arquitectura hexagonal multi-banco (César)**
  * `[PANTALLA: Árbol de 'src/fed_pred/' con domain/, application/, infrastructure/, entrypoints/.]`
  * `[VOZ - César: "Arquitectura hexagonal estricta. En domain viven modelos inmutables, el guardián anti-leakage, el anonimizador y las métricas, sin pandas, sin red y sin disco, verificado por AST. Todo lo que cambia entre bancos está en un único perfil: series, tipo objetivo, indicadores y reglas. Los casos de uso no saben si hablan de la Fed o del BCE; añadir un tercer banco es escribir otro perfil y otro scraper."]`

* **`3:00–3:25` — El BCE, con sus límites a la vista (César)**
  * `[PANTALLA: Cambiar a "European Central Bank" en Macro dashboard. Señalar un indicador con "not available at cutoff" y el bloque "Data notes".]`
  * `[VOZ - César: "El BCE usa el tipo de la facilidad de depósito como objetivo y 88 reuniones reales. Aquí hay una decisión de diseño importante: ALFRED no tiene versión de época de todas las series europeas. El paro solo está disponible en 39 de las 88 reuniones. Donde falta, lo dejamos vacío y lo decimos; nunca lo rellenamos con el dato revisado de hoy. Y el BCE aún no tiene predicciones del LLM, solo reglas. Ismael, enseña el porqué de una llamada."]`

* **`3:25–4:30` — AI analysis y salto `v1` → `v2` (Ismael)**
  * `[PANTALLA: Volver a Federal Reserve. AI analysis en M-038 (18-09-2019). Señalar la pregunta, la conclusión y los "Key drivers".]`
  * `[VOZ - Ismael: "Esta es la sección que nos diferencia. Para cada reunión vemos qué esperaba el modelo, con qué confianza, su razonamiento y los factores que cita, tal cual los escribió. Debajo, las reglas deterministas como contraste y la foto exacta de indicadores que recibió."]`
  * `[PANTALLA: En el desplegable "Inference round" cambiar de ronda 1 a ronda 2. Luego "Open full audit file" y alternar "Prompt v1" / "Prompt v2".]`
  * `[VOZ - Ismael: "Entre rondas cambiamos el prompt sin tocar una sola fecha futura. En v1 el modelo veía una foto estática. En v2 añadimos momentum a 3 y 6 meses dentro del mismo vintage, el régimen de la curva 10 años menos 2 años, un tipo real aproximado y la instrucción de contrastar el comunicado previo con los datos recientes. Aquí veis los dos prompts exactos, ya anonimizados."]`

---

### Bloque 4 (`4:30–6:00`) — Dónde falla y cierre
**Lidera:** Ismael *(cierre conjunto)*

* **`4:30–5:20`**
  * `[PANTALLA: Backtesting (Fed), bajar a "Confusion matrix", "Calibration" y "Turning points". Alternar el modelo entre ronda 1 y ronda 2.]`
  * `[VOZ - Ismael: "Igual de importante es dónde fallamos. En la ronda 1, sobre 89 reuniones, erramos la dirección en 6 de los 15 puntos de giro, en 6 de 11 recortes y en 13 de 58 mantenimientos. La ronda 2 arregló las subidas, 0 fallos de 9, y los puntos de giro, 0 de 11, e incluso acertó el recorte de 100 puntos de marzo de 2020. A cambio disparó las subidas falsas: 17 errores en 31 mantenimientos, 14 de ellos prediciendo subida en las pausas de 2016, porque el tipo real negativo la volvió demasiado dura."]`
  * `[PANTALLA: En la línea temporal, pasar el ratón por marzo de 2020 (M-042 y M-043).]`
  * `[VOZ - Ismael: "Y hay límites estructurales: shocks fuera de calendario como el COVID, donde las series mensuales aún describen la economía anterior, y no tener discursos entre reuniones ni el dot plot."]`

* **`5:20–6:00`** *(Cierre)*
  * `[PANTALLA: Volver a Overview con las dos tarjetas.]`
  * `[VOZ - Ismael: "En lo operativo respetamos la cuota de Codex: concurrencia acotada, backoff exponencial y caché reanudable reunión a reunión."]`
  * `[VOZ - César: "En resumen: no presentamos una caja negra. Presentamos una plataforma que dice qué esperaba el modelo, por qué, y deja auditar dato a dato que no hubo trampa, para dos bancos centrales y con 167 tests pasando. Gracias, listos para vuestras preguntas."]`

---

## Lo que NO debemos afirmar

* **Que batimos al mercado.** No hay comparación contra futuros de fed funds ni contra FedWatch.
* **Que es una predicción en vivo.** El dataset termina en diciembre de 2025; la Overview muestra la última reunión evaluada.
* **Que el BCE tiene modelo de IA.** Solo tiene reglas deterministas, y varias series con huecos.
* **Que la ronda 2 es comparable a la ronda 1 sobre 89 reuniones.** Solo lo es sobre las 45 compartidas.
* **Que las barras de probabilidad son una distribución que emite el modelo.** Se derivan de su confianza declarada, repartiendo el resto a partes iguales (igual que se calcula el Brier).

---

## Batería de defensa — preguntas duras (`2:00` Q&A)

### 1. ¿Cómo garantizáis cero *look-ahead bias* y que el LLM no esté usando su memoria de preentrenamiento?
* **Responde César:**
  > "Por dos capas independientes. En datos, cada serie macro y diaria de mercado se pide a ALFRED con `vintage_date = cutoff_date` (`T-1`) y validamos en dominio que `obs_date <= cutoff_date` y que los comunicados posteriores no existan. En el LLM, `anonymizer.py` elimina todos los años `1990–2029`, meses en inglés y español, fechas numéricas y presidentes de la Fed, pasando solo offsets relativos (`t-1d`, `t-49d`, `Meeting M-042`) y un regex `leakage_guard` falla con excepción si se cuela cualquier identificador; además `codex exec` corre en una carpeta vacía con `--sandbox read-only --ignore-user-config`, sin red ni repo. ¿Puede recordar implícitamente una combinación macro exacta de 2022? En parte sí si coincide un patrón extremo, pero al ocultarle fechas y nombres y exigir `reasoning` anclado al texto anonimizado reducimos drásticamente el atajo memorístico."

### 2. ¿Por qué Ronda 2 bajó en accuracy global frente a Ronda 1 y cómo evitáis el *overfitting*?
* **Responde Ismael:**
  > "Precisamente porque no sobreajustamos ningún umbral al dataset. En `v2` añadimos momentum 3m/6m, signo de la curva `10y-2y` y `real_rate_proxy` bajo una hipótesis económica limpia. El resultado empírico fue mixto y muy instructivo: subió el recall en *hikes* al 100% (`9/9`) y eliminó errores en *turning points* (`0/11`), pero provocó 14 falsos *hikes* en pausas de 2016 cuando el tipo real era negativo. Contarlo tal cual demuestra evaluación honesta sin *cherry-picking* y marca la hipótesis de Ronda 3: anclar el umbral de pausa al `spread_2y_target_mid`."

### 3. ¿Cómo habéis gestionado el coste, la latencia y los límites de cuota multi-agente con Codex?
* **Responde César:**
  > "Con persistencia incremental y control de concurrencia desde el diseño. Cada predicción de `gpt-6-luna` se guarda al instante en `artifacts/predictions_cache.jsonl` indexada por `(round_id, meeting_id, model_name)`, así que si se interrumpe o salta un 429 nunca re-ejecutamos reuniones ya cacheadas. Ejecutamos con concurrencia acotada (`1`–`2` workers) y backoff exponencial (`10s, 20s, 40s, 80s`), monitorizando tokens de entrada, cache hit y salida en `results/run_state.json` en vivo vía SSE. Además reservamos cuota separando modelos por rol: `gpt-6.2-sol` para ingeniería y `gpt-6-luna` para la inferencia masiva."

### 4. ¿Por qué sigue fallando el modelo en los *turning points* o en reuniones concretas?
* **Responde Ismael:**
  > "Por dos razones reales del problema que no intentamos maquillar: primero, la asimetría de información frente a la realidad —en `T-1` el predictor solo tiene series macro mensuales con su lag de publicación y el comunicado de hace 6 semanas, sin discursos del presidente entre reuniones, sin *dot plot* y sin noticias de última hora como una quiebra bancaria o el estallido del COVID en marzo de 2020 (`M-042`, `M-043`). Segundo, porque los giros de ciclo son escasos (`15` *turning points* en `89` reuniones) y la Fed tiende a telegrafiarlos progresivamente en el tono del comunicado antes de mover tipos."

### 5. ¿Por qué montar una Arquitectura Hexagonal completa para un prototipo de hackathon?
* **Responde César:**
  > "Precisamente porque en un reto de *no look-ahead bias* la arquitectura es la garantía del resultado, no burocracia. Al aislar `domain/` sin imports de red, disco o frameworks —verificado por un test AST en `pytest`— es físicamente imposible que una regla de features, el anonimizador o las métricas hagan llamadas ocultas a FRED o lean ficheros del futuro. Y además nos permitió intercambiar sin fricción los baselines deterministas, el cliente ALFRED cacheado y el predictor aislado de Codex bajo el mismo puerto `RatePredictor` y la misma evaluación."

### 6. ¿Por qué el BCE no tiene predicciones del LLM y por qué le faltan datos?
* **Responde César:**
  > "Por la misma regla que protege a la Fed. El anonimizador solo conoce los comunicados y las series de la Fed; lanzarlo sobre textos del BCE podría dejar pasar fechas o nombres como Draghi o Lagarde, así que `fed-pred --bank ecb run-predictor` falla a propósito hasta que lo ampliemos. Y en datos, ALFRED no tiene vintage de todas las series de la eurozona en todas las fechas: el paro solo está fresco en 39 de las 88 reuniones y el interbancario a 3 meses y el bono a 10 años en 64. Donde no hay vintage a fecha de corte, el indicador se queda vacío; nunca lo rellenamos con el dato revisado de hoy. Preferimos un hueco visible a una fuga invisible."

### 7. ¿Qué os diferencia de CME FedWatch o de un mercado de predicción?
* **Responde Ismael:**
  > "Ellos dan una probabilidad extraída de precios, sin explicación y sin forma de auditarla. Nosotros damos la llamada, los factores que cita el modelo y el expediente exacto de datos que vio, con fecha de vintage, descargable en JSON. No afirmamos batir al mercado: no tenemos su serie histórica para compararnos. Lo que vendemos es poder explicar y auditar una decisión monetaria usando solo información disponible ese día."
