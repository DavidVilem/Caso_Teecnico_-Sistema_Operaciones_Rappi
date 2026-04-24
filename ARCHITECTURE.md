# ARQUITECTURA DEL SISTEMA — Rappi Insights

> Documento técnico de referencia. Explica **cada archivo**, **cómo se conectan**, **por qué está diseñado así** y **qué contratos mantiene**. Es la lectura obligatoria antes de modificar el código.
>
> El `README.md` es el "qué y cómo ejecutar". Este documento es el "por qué" y el "cómo funciona por dentro".

---

## Tabla de contenidos

1. [Principios de diseño](#1-principios-de-diseño)
2. [Vista de alto nivel](#2-vista-de-alto-nivel)
3. [Flujos end-to-end](#3-flujos-end-to-end)
4. [Capa por capa (archivo por archivo)](#4-capa-por-capa-archivo-por-archivo)
   - [4.1 Configuración — `src/config.py`](#41-configuración--srcconfigpy)
   - [4.2 Datos — `src/data/loader.py`](#42-datos--srcdataloaderpy)
   - [4.3 Bot — `src/bot/`](#43-bot--srcbot)
   - [4.4 Insights — `src/insights/`](#44-insights--srcinsights)
   - [4.5 Visualización — `src/viz/charts.py`](#45-visualización--srcvizchartspy)
   - [4.6 UI — `ui/` + `app.py`](#46-ui--ui--apppy)
   - [4.7 Tests — `tests/test_basic.py`](#47-tests--teststest_basicpy)
5. [Contratos entre capas](#5-contratos-entre-capas)
6. [Decisiones clave y sus trade-offs](#6-decisiones-clave-y-sus-trade-offs)
7. [Cómo extender el sistema](#7-cómo-extender-el-sistema)
8. [Apéndice: convenciones de código](#8-apéndice-convenciones-de-código)

---

## 1. Principios de diseño

El sistema se construyó sobre **cinco principios no negociables**. Toda decisión puntual en el código es derivable de ellos.

### 1.1 El LLM orquesta, no programa

El modelo **elige** qué función llamar y con qué argumentos. **No genera** código, SQL, ni cálculos. Esto es *function-calling*, no *text-to-SQL*.

**Consecuencias:**
- Auditabilidad: cada respuesta puede trazarse a una llamada tipada a una función conocida.
- Determinismo: `top_zones_by_metric(metric="Lead Penetration", top_n=5)` siempre devuelve lo mismo.
- Seguridad: el LLM no puede ejecutar nada arbitrario — solo invoca funciones pre-aprobadas.
- Costo: el modelo ahorra tokens porque no tiene que razonar sintaxis SQL ni pandas.

### 1.2 Separación estricta de capas

```
config → data → (bot | insights) → ui
```

Flechas **en una sola dirección**. `data` nunca importa de `bot`. `bot` y `insights` no se conocen entre sí. Lo que ambos comparten vive en `data` (el repositorio).

Esto permite evolucionar el bot sin tocar el engine (y viceversa), y testear cada capa de forma aislada.

### 1.3 Pureza donde importa, estado donde toca

- **Tools** (`src/bot/tools.py`): puras. Entradas → salida. Sin side effects.
- **Detectores** (`src/insights/detectors.py`): puros. DataFrame → lista de Insights.
- **Agent** (`src/bot/agent.py`): mantiene estado (historial) porque es **por definición** conversacional.
- **DataRepository**: inmutable tras construcción; solo cachea vistas derivadas.

Regla: si una función podría ser un test unitario trivial, debe serlo.

### 1.4 Datos en memoria, no en SQL

El dataset completo (~14K filas combinando metrics + orders) cabe en RAM con holgura. **No hay base de datos**. Pandas en memoria es:
- Más rápido (sin roundtrip a DB).
- Más simple de testear (fixtures sintéticos).
- Más portable (un `pip install` y ya).

Si algún día la empresa tiene 10M filas esto deja de ser cierto. Ver §7 para cómo migrar.

### 1.5 Configuración por `.env`, no por código

Todo parámetro ajustable (umbrales, modelo LLM, ruta de datos, log level) vive en `.env`. `src/config.py` es el único lugar que lee variables de entorno. Los módulos importan `settings` — nunca leen `os.environ` directamente.

---

## 2. Vista de alto nivel

### 2.1 Grafo de dependencias

```
                 ┌──────────────┐
                 │  src/config  │   (lee .env, expone Settings)
                 └──────┬───────┘
                        │
                ┌───────▼────────┐
                │ src/data/loader │  (DataRepository: wide, long, combined)
                └───────┬────────┘
                        │
       ┌────────────────┼────────────────┐
       │                │                │
┌──────▼──────┐  ┌──────▼──────┐  ┌──────▼──────┐
│  src/bot    │  │ src/insights│  │   src/viz   │
│  (agente)   │  │  (engine)   │  │  (charts)   │
└──────┬──────┘  └──────┬──────┘  └──────┬──────┘
       │                │                │
       └────────────────┼────────────────┘
                        │
                ┌───────▼───────┐
                │  ui/ + app.py  │  (Streamlit)
                └────────────────┘
```

### 2.2 Dos subsistemas, un repositorio

```
┌─────────────────────────────────────────────────────┐
│              DataRepository (src/data)              │
│  ┌──────────────┐  ┌─────────────┐  ┌────────────┐ │
│  │ metrics_wide │  │ metrics_long│  │ combined_  │ │
│  │              │  │             │  │    long    │ │
│  └──────────────┘  └─────────────┘  └────────────┘ │
└───────────────┬─────────────────────┬───────────────┘
                │                     │
                ▼                     ▼
     ┌────────────────────┐  ┌──────────────────┐
     │  BOT (reactivo)    │  │ ENGINE (proactivo)│
     │  ─────────────────  │  │  ─────────────────│
     │  responde lo que    │  │  descubre lo que  │
     │  le preguntan       │  │  nadie preguntó   │
     └────────────────────┘  └──────────────────┘
```

- El bot es *pull*: activado por un usuario.
- El engine es *push*: corre sobre toda la base y emite hallazgos no solicitados.

Ambos consumen **el mismo repositorio**. Si se agrega una columna nueva al Excel, solo hay que actualizar el loader; bot y engine la heredan automáticamente.

---

## 3. Flujos end-to-end

### 3.1 Flujo del bot: un turno de conversación

```
USUARIO: "Dame las 5 zonas con mayor Lead Penetration en MX"
    │
    ▼
┌───────────────────────────────────────────────────────┐
│ ui/chatbot_page.py                                    │
│   - Captura input con st.chat_input                   │
│   - Llama agent.chat(user_message)                    │
└──────────────────────────┬────────────────────────────┘
                           ▼
┌───────────────────────────────────────────────────────┐
│ src/bot/agent.py :: RappiAgent.chat()                 │
│                                                        │
│   1. Agrega mensaje a history                         │
│   2. Loop (máx 6 iteraciones):                        │
│      a. POST /v1/chat/completions con:                │
│         - messages = history                          │
│         - tools = TOOL_SCHEMAS                        │
│      b. Si msg.tool_calls está vacío → return         │
│      c. Para cada tool_call:                          │
│         - _dispatch_tool(name, args)                  │
│         - Guarda resultado en history como role=tool  │
│         - Registra en last_trace                      │
│   3. Si se excede el máximo → mensaje de error        │
└──────────────────────────┬────────────────────────────┘
                           ▼
┌───────────────────────────────────────────────────────┐
│ src/bot/tools.py :: filter_zones(repo, metric=..., )  │
│                                                        │
│   - _resolve_metric_name("Lead Penetration")          │
│   - _filter_metrics(repo, metric="Lead Penetration",  │
│                     country="MX")                     │
│   - Ordena por VALUE desc, toma top 5                 │
│   - Retorna dict con {metric, week, rows, count}      │
└──────────────────────────┬────────────────────────────┘
                           ▼
┌───────────────────────────────────────────────────────┐
│ El LLM recibe el dict como tool_result                │
│ Genera respuesta en lenguaje natural                  │
│ "Las 5 zonas con mayor Lead Penetration en MX son..."│
└──────────────────────────┬────────────────────────────┘
                           ▼
┌───────────────────────────────────────────────────────┐
│ ui/chatbot_page.py                                    │
│   - Muestra respuesta con st.chat_message             │
│   - Opcionalmente expande trace (debug)               │
│   - Si hay time_series en trace → dibuja plotly       │
└───────────────────────────────────────────────────────┘
```

**Detalle importante:** el `history` se envía completo cada turno (el LLM no tiene estado). Esto da memoria conversacional "gratis" — el modelo puede referenciar respuestas anteriores.

### 3.2 Flujo del engine: generar reporte

```
USUARIO: click en "Generar Reporte"
    │
    ▼
┌───────────────────────────────────────────────────────┐
│ ui/insights_page.py                                   │
│   engine = InsightsEngine(repo)                       │
│   report = engine.run(top_k=5)                        │
└──────────────────────────┬────────────────────────────┘
                           ▼
┌───────────────────────────────────────────────────────┐
│ src/insights/engine.py :: InsightsEngine.run()        │
│                                                        │
│   1. all_insights = run_all_detectors(repo)           │
│   2. Ordenar por (severity, category_boost)           │
│   3. Top-5 de ese ranking → top_findings              │
│   4. Construir InsightsReport                         │
└──────────────────────────┬────────────────────────────┘
                           ▼
┌───────────────────────────────────────────────────────┐
│ src/insights/detectors.py :: run_all_detectors()      │
│                                                        │
│   Corre en secuencia:                                 │
│   - detect_anomalies_wow()    (cambio WoW > 10%)      │
│   - detect_trends()            (3+ semanas consist.)  │
│   - detect_benchmarks()        (z-score vs peers)     │
│   - detect_correlations()      (Pearson ≥ 0.6)        │
│   - detect_opportunities()     (gap vs mediana peer)  │
│                                                        │
│   Concatena todas las listas de Insight               │
└──────────────────────────┬────────────────────────────┘
                           ▼
┌───────────────────────────────────────────────────────┐
│ ui/insights_page.py                                   │
│   - KPIs (total, por categoría)                       │
│   - Top-5 en cards con severity color                 │
│   - Tabs con todos los insights por categoría         │
│   - Botones de descarga:                              │
│     · render_markdown(report) → .md                   │
│     · render_html(report)     → .html                 │
└───────────────────────────────────────────────────────┘
```

---

## 4. Capa por capa (archivo por archivo)

### 4.1 Configuración — `src/config.py`

**Propósito:** fuente única de verdad para toda la configuración del sistema.

**Componentes:**

| Elemento | Responsabilidad |
|---|---|
| `ROOT_DIR` | Ruta absoluta a la raíz del repo. Resuelta desde `__file__`, no desde `cwd` — esto hace que funcione igual invocado como `streamlit run app.py` o como `pytest` desde cualquier carpeta. |
| `load_dotenv(ROOT_DIR / ".env")` | Carga variables en `os.environ` en import-time. |
| `Settings` (dataclass frozen) | Inmutable. Contiene OpenAI creds, paths, umbrales, y constantes del dominio (`week_cols`). |
| `settings` (instancia global) | Se construye una vez. Todos los módulos hacen `from src.config import settings`. |
| `_setup_logging()` | Configura formato y nivel de logs uniforme. Se invoca al final del módulo. |

**Por qué así:**
- `frozen=True` → nadie puede mutar `settings.openai_model` en runtime (evita bugs sutiles).
- `field(default_factory=...)` → las lambdas se evalúan al instanciar, no al definir la clase → si alguien hace `monkeypatch` de `os.environ` en un test, refleja el cambio.
- Los umbrales (`anomaly_threshold_pct`, `trend_min_weeks`, `correlation_threshold`) son **configurables sin tocar código**. Un analista de ops puede ajustar el `.env` y ver más/menos insights.

### 4.2 Datos — `src/data/loader.py`

**Propósito:** aislar el resto del código de la estructura física del Excel. Es la *única* capa que conoce nombres de hojas, sufijos raros (`_ROLL`), y dtypes.

**Decisión central: normalización wide → long**

El Excel viene así (wide):

```
COUNTRY | CITY   | ZONE      | METRIC           | L8W_ROLL | L7W_ROLL | ... | L0W_ROLL
CO      | Bogotá | Chapinero | Lead Penetration | 0.42     | 0.45     | ... | 0.51
```

El loader lo convierte a esto (long):

```
COUNTRY | CITY   | ZONE      | METRIC           | WEEK | WEEK_IDX | VALUE
CO      | Bogotá | Chapinero | Lead Penetration | L8W  | 0        | 0.42
CO      | Bogotá | Chapinero | Lead Penetration | L7W  | 1        | 0.45
...
CO      | Bogotá | Chapinero | Lead Penetration | L0W  | 8        | 0.51
```

**¿Por qué?** Porque las operaciones que haremos son agregaciones y comparaciones **a través del tiempo**. En formato long:
- `groupby('WEEK_IDX').mean()` es trivial.
- Una regresión para detectar tendencia es `linregress(df.WEEK_IDX, df.VALUE)`.
- Un join con orders es limpio (mismo esquema).

En formato wide cada cálculo requiere iterar columnas — feo y lento.

**Componentes:**

| Elemento | Función |
|---|---|
| `_strip_roll_suffix(df)` | Renombra `L0W_ROLL` → `L0W` para unificar con la hoja de orders. |
| `_to_long(df_wide, id_cols)` | `pd.melt` + agrega `WEEK_IDX` numérico (0..8). |
| `DataRepository` (dataclass) | Contenedor con 6 vistas lazy-evaluadas. |
| `DataRepository.from_excel(path)` | Fábrica: lee ambas hojas, fija dtypes. |
| `metrics_long` (@cached_property) | La forma canónica: una fila por zona-métrica-semana. |
| `orders_long` (@cached_property) | Igual pero solo para la hoja de orders (que tiene el mismo esquema sin `ZONE_TYPE`). |
| `combined_long` (@cached_property) | Union de ambos. `Orders` aparece como una métrica más. Permite que las tools tratan "Orders" uniformemente. |
| `countries`, `metric_names`, `zone_types`, `prioritizations` | Catálogos derivados, útiles para validaciones y UI. |
| `list_zones(country, city)` | Helper para dropdowns y listas en el bot. |

**Detalle sutil:** `combined_long` se construye preservando el mismo orden de columnas que `metrics_long`. Esto es crítico porque `pd.concat` hace "outer join" por nombre de columna, pero si queremos alinear para que el consumidor no tenga sorpresas, forzamos el orden.

### 4.3 Bot — `src/bot/`

#### 4.3.1 `src/bot/tools.py` — las 10 funciones que el LLM puede invocar

**Filosofía (repite lo del docstring):**
- Cada tool recibe argumentos tipados.
- Cada tool devuelve un `dict` JSON-serializable (no `np.float64`, no `pd.Series`).
- Cada tool es determinista.
- Cada tool incluye metadatos para que el LLM sepa qué filtros aplicó.

**Las 10 tools:**

| Tool | Query prototípica | Implementación clave |
|---|---|---|
| `list_metrics` | "¿qué métricas hay?" | Retorna `repo.metric_names` |
| `list_countries` | "¿qué países?" | Retorna `repo.countries` |
| `list_zones` | "zonas de Bogotá" | Filtro simple sobre `metrics_wide` |
| `filter_zones` | "top 5 zonas por Lead Penetration" | `combined_long` → filtra métrica y semana → sort → head(N) |
| `compare_segments` | "compara Wealthy vs Non Wealthy" | `groupby(segment_by).agg([mean, median, std, count])` |
| `get_time_series` | "evolución de X en Chapinero" | `groupby(WEEK_IDX).mean()` — si hay múltiples zonas agrega |
| `aggregate_metric` | "promedio por país" | `groupby(group_by).agg(agg)` |
| `multivariable_query` | "alto LP pero bajo PO" | Pivot para tener una columna por métrica, aplica condiciones con máscaras booleanas |
| `analyze_growth` | "zonas que más crecen" | Pivot wide, media primer tercio vs último tercio, sort por %∆ |
| `correlate_metrics` | "¿LP correlaciona con PO?" | Pivot por ZONE, calcula Pearson con `pair.corr()` |

**Helpers internos** (no expuestos al LLM):

- `_filter_metrics(repo, metric, ...)`: aplica todos los filtros estándar. Usa `combined_long` para soportar "Orders" como métrica más.
- `_records(df, max_rows)`: serializa a lista de dicts limpiando `NaN` → `None` y redondeando floats. **Crítico** porque `json.dumps(np.float64(...))` falla sin `default=str`.
- `_resolve_metric_name(repo, user_input)`: fuzzy matching. Si el LLM escribe `"lead penetration"` (minúsculas), lo resuelve a `"Lead Penetration"`. Si hay ambigüedad prefiere el match más corto.
- `_interpret_corr(r)`: traduce un Pearson a lenguaje natural ("correlación fuerte positiva").

**Registry: `TOOL_FUNCTIONS`**

Dict que mapea `"filter_zones"` → la función. El agent hace `TOOL_FUNCTIONS[name](repo, **args)` para ejecutar.

**Por qué un registry explícito:**
- Fail-fast: si el LLM alucina un nombre de tool, cae en el `if fn is None` y se convierte en un mensaje de error limpio — no una excepción.
- Inspeccionable: `len(TOOL_FUNCTIONS)` = 10, y están todos listados en un solo lugar.

#### 4.3.2 `src/bot/schemas.py` — contratos JSON para OpenAI

Lista de schemas en formato OpenAI function-calling. Cada schema describe:
- `name`: debe coincidir con la key de `TOOL_FUNCTIONS`.
- `description`: **crítica**. El LLM decide qué tool usar leyendo estas descripciones. Están en **español** porque los usuarios preguntan en español → el modelo matchea mejor por idioma.
- `parameters`: JSON Schema con tipos, enums, defaults, y `required`.

**Ejemplo:**

```json
{
  "name": "multivariable_query",
  "description": "Devuelve zonas que cumplen múltiples condiciones sobre distintas métricas. Úsala para preguntas como 'zonas con alto X pero bajo Y'.",
  "parameters": {
    "type": "object",
    "properties": {
      "conditions": {
        "type": "array",
        "items": {
          "type": "object",
          "properties": {
            "metric":     {"type": "string"},
            "operator":   {"enum": ["gt", "lt", "gte", "lte"]},
            "percentile": {"type": "number"},
            "value":      {"type": "number"}
          }
        }
      }
    },
    "required": ["conditions"]
  }
}
```

**Por qué mantener schemas separados de las funciones:**
- Las funciones pueden evolucionar sin cambiar el contrato con el LLM.
- Schemas son JSON-serializables y se pueden exponer a otros consumidores (ej: un MCP server).
- Fácil de auto-documentar: se renderiza como tabla en el README.

#### 4.3.3 `src/bot/prompts.py` — el system prompt

Un solo string `SYSTEM_PROMPT` que define:
1. **Rol**: "Eres un analista senior de Rappi que responde preguntas sobre datos operacionales."
2. **Contexto del dominio**: explica qué son las métricas, qué significan `L0W..L8W`, qué es `ZONE_TYPE`, etc.
3. **Reglas de comportamiento**:
   - Siempre responder en español
   - Si faltan datos, decirlo explícitamente (nunca inventar números)
   - Si la pregunta es ambigua, pedir aclaración
   - Al presentar rankings mencionar siempre la semana de referencia
4. **Ejemplos de mapeo query → tool** (few-shot): ayuda al modelo a elegir la tool correcta en casos ambiguos.

**Por qué un prompt en español con contexto rico:**
- Reduce drasticamente las alucinaciones sobre nombres de métricas.
- Pre-carga al modelo con el vocabulario del dominio (Wealthy, Perfect Orders, etc.).
- El few-shot evita que "correlación" mapee a `compare_segments` en vez de a `correlate_metrics`.

#### 4.3.4 `src/bot/agent.py` — el orquestador

**Clase `RappiAgent`** (dataclass con estado):

Atributos:
- `repo: DataRepository` (inyectado)
- `model`, `temperature` (de settings, sobreescribibles)
- `history: list` — mensajes acumulados, incluye system prompt al inicio
- `last_trace: list[dict]` — traza del último turno (tool name + args + preview del resultado)
- `_client: OpenAI` — lazy, solo se crea cuando se necesita

Métodos:
- `reset()`: limpia historial pero conserva system prompt. Usado por el botón "Nueva conversación".
- `chat(user_message)`: el método central. Ver flujo en §3.1.
- `_dispatch_tool(name, args)`: ejecuta una tool capturando `TypeError`/`ValueError` como mensajes de error para el LLM. **Importante**: si una tool falla, el LLM ve el error y puede corregirse en la siguiente iteración.
- `proactive_suggestions()`: devuelve 6 queries de ejemplo pre-cargadas para la UI.

**El loop tool-use (corazón del agente):**

```python
for i in range(MAX_TOOL_ITERATIONS):  # 6
    response = client.chat.completions.create(
        model=..., messages=history, tools=TOOL_SCHEMAS, tool_choice="auto"
    )
    msg = response.choices[0].message
    history.append(msg)

    if not msg.tool_calls:
        return msg.content  # respuesta final

    for call in msg.tool_calls:
        result = _dispatch_tool(call.function.name, json.loads(call.function.arguments))
        history.append({"role": "tool", "tool_call_id": call.id,
                        "content": json.dumps(result, default=str)})
```

**Por qué `MAX_TOOL_ITERATIONS = 6`:**
- El peor caso legítimo que observé en tests: `list_metrics → list_countries → filter_zones → get_time_series → compare_segments → respuesta` = 5 iteraciones.
- 6 da un margen extra sin permitir loops infinitos.
- Si se excede, retorna mensaje al usuario sugiriendo reformular. Mejor UX que un timeout.

**`ensure_ascii=False, default=str`** al serializar el resultado: evita escaping innecesario de tildes y maneja tipos no nativos (pd.Timestamp, np.int64).

### 4.4 Insights — `src/insights/`

#### 4.4.1 `src/insights/detectors.py` — los 5 detectores

**Esqueleto común** de cada detector:

```python
def detect_X(repo: DataRepository) -> list[Insight]:
    df = repo.metrics_long  # o combined_long
    # filtros / agregaciones / cálculos
    insights = []
    for row in candidates:
        if <condición de severidad>:
            insights.append(Insight(
                category="X",
                severity=<computed>,
                title=<string corto>,
                description=<3 frases>,
                recommendation=<acción>,
                metadata={...números...}
            ))
    return insights
```

**Los 5 detectores en detalle:**

##### `detect_anomalies_wow()`
- Compara `L0W` vs `L1W` por (zona, métrica).
- Si `|Δ%| > anomaly_threshold_pct` (default 10%), genera un insight.
- `_direction_is_bad(metric, delta)` determina si es "deterioro" o "mejora" usando el set `HIGHER_IS_BETTER`.
- Severity: `critical` si `>30%`, `high` si `>20%`, `medium` en adelante.
- Recommendation cambia según dirección: "investigar causa raíz" si es malo, "replicar prácticas" si es bueno.

##### `detect_trends()`
- Para cada (zona, métrica), toma la serie `L8W..L0W`.
- Corre regresión lineal (`scipy.stats.linregress`).
- Marca tendencia si:
  - Al menos `trend_min_weeks` semanas sin NaN
  - `p_value < 0.05` (significativo)
  - La pendiente va en dirección coherente por más de la mitad del periodo
- Severity según la magnitud de la pendiente relativa a la media.

##### `detect_benchmarks()`
- Agrupa por `(COUNTRY, ZONE_TYPE)` = peer group.
- Si el grupo tiene n ≥ 5 zonas, calcula media y std del grupo.
- Para cada zona del grupo, calcula `z = (valor - media) / std`.
- Si `|z| ≥ 1.5`, genera insight.
- `z < 0` + métrica higher-is-better → underperformance (insight "rojo").
- `z > 0` + métrica higher-is-better → outperformance (insight "verde", se puede replicar).

##### `detect_correlations()`
- Pivot a nivel zona: una columna por métrica (valores L0W).
- Calcula matriz de correlaciones Pearson.
- Para cada par `(métrica_a, métrica_b)` con `|r| ≥ correlation_threshold` (default 0.6), genera insight.
- No emite un insight por cada zona — emite uno por par de métricas relacionadas a nivel global.
- Útil para descubrir palancas: "si subimos LP, ¿qué otra métrica tiende a subir?"

##### `detect_opportunities()`
- Para cada zona, compara su valor actual con la mediana de su peer group (`COUNTRY + ZONE_TYPE`).
- Si está por debajo y el gap es significativo, marca como oportunidad.
- La "recomendación" estima potencial: "si esta zona alcanzara la mediana del peer, el valor subiría X puntos."
- No genera un insight por deterioro (para eso está el detector de anomalías); este detector busca **potencial de crecimiento alcanzable**.

**Función agregadora `run_all_detectors(repo)`:**

```python
def run_all_detectors(repo):
    return (
        detect_anomalies_wow(repo) +
        detect_trends(repo) +
        detect_benchmarks(repo) +
        detect_correlations(repo) +
        detect_opportunities(repo)
    )
```

Secuencial y no paralelo. Justificación: cada detector tarda <1s y paralelizar añade complejidad (GIL, thread safety de pandas) sin ganancia real a esta escala.

#### 4.4.2 `src/insights/engine.py` — orquestador del reporte

Dos dataclasses:
- `InsightsReport`: contiene `generated_at`, `total_insights`, `by_category` (dict), `top_findings` (lista de 5), `all_insights` (lista completa).
- `InsightsEngine`: tiene un método `run(top_k=5)`.

**El ranking combinado:**

```python
category_boost = {"anomaly": 0, "opportunity": 0, "trend": 1,
                  "benchmark": 2, "correlation": 3}
rank_key = (severity_order, category_boost)
```

`severity_order` asigna `critical=0, high=1, medium=2, low=3`. `category_boost` da precedencia a lo más accionable:
- Anomalías: algo cambió, alguien debe verificar.
- Oportunidades: hay margen concreto de mejora.
- Tendencias: importantes pero menos urgentes.
- Benchmarks: contexto para decidir.
- Correlaciones: conocimiento estructural, no accionable por sí mismo.

El top-5 del reporte ejecutivo está dominado por anomalías y oportunidades. El analista que tenga 30 segundos para mirar el reporte ve lo más útil.

#### 4.4.3 `src/insights/report.py` — renderizado

Tres funciones puras:
- `render_markdown(report) -> str`: genera un `.md` con headers, tablas, emojis por severidad.
- `render_html(report) -> str`: usa `string.Template` con CSS inline. **No usa Jinja2** porque el CSS tiene llaves `{` que chocan con Jinja.
- `render_pdf(report, output_path)`: opcional, usa `weasyprint` si está instalado. Falla gracefully si no.

**El porqué de `string.Template`:** Inicialmente usé `str.format()` y fallaba por las llaves del CSS. Jinja requiere dependencia extra. `string.Template` usa `$variable` en vez de `{variable}` — zero conflicto. Es una librería estándar de Python, no es dependencia externa.

**Todo el HTML es autocontenido** (CSS inline, sin imágenes externas). Se puede mandar por email directamente o abrir en cualquier navegador offline.

### 4.5 Visualización — `src/viz/charts.py`

Funciones que producen `plotly.graph_objects.Figure`:

| Función | Uso |
|---|---|
| `line_chart(df, x, y, title, color=None)` | Series temporales |
| `bar_chart(df, x, y, title, color=None)` | Rankings, comparaciones entre categóricas |
| `comparison_chart(segments_data, metric, title)` | Output de `compare_segments` → barras con error bars |
| `heatmap_correlation(corr_matrix, title)` | Matriz de correlaciones |

**Paleta Rappi**: naranja `#FF4400` como primario, grises neutros como secundarios. Define `RAPPI_COLORS` constante en el módulo.

**Por qué plotly y no matplotlib:**
- Interactivos out-of-the-box (hover, zoom, descarga como PNG).
- `st.plotly_chart(fig)` en Streamlit es una sola línea.
- Mejor estética por default que matplotlib.

### 4.6 UI — `ui/` + `app.py`

#### 4.6.1 `app.py` — entry point y routing

Usa la API multi-página nativa de Streamlit (`st.Page` + `st.navigation`):

```python
home_page = st.Page(home, title="Home", icon="🏠", default=True)
chatbot_page = st.Page("ui/chatbot_page.py", title="Chatbot", icon="💬")
insights_page = st.Page("ui/insights_page.py", title="Reporte Ejecutivo", icon="📊")

nav = st.navigation({
    "Inicio": [home_page],
    "Herramientas": [chatbot_page, insights_page],
})
nav.run()
```

**La función `home()`** muestra KPIs del dataset (países, zonas, métricas, semanas) y cards con descripciones de las dos herramientas.

**`@st.cache_resource`** en `get_repo()`: el repositorio se carga **una sola vez** para toda la sesión — no se re-lee el Excel en cada interacción.

#### 4.6.2 `ui/chatbot_page.py`

Maneja:
- **Memoria de sesión**: `st.session_state.agent` persiste entre interacciones. Primera visita → crea `RappiAgent`. Visitas siguientes → reutiliza.
- **Sugerencias proactivas**: en primera visita muestra 6 botones con queries de ejemplo. Al clickear, se inyecta como si el usuario la hubiera escrito.
- **Chat UI**: `st.chat_message("user")` y `st.chat_message("assistant")` para el historial. `st.chat_input` para el input.
- **Trace debug**: checkbox "Mostrar trace". Si está activado, expande `agent.last_trace` con JSON de cada tool call.
- **Auto-chart**: inspecciona `last_trace`. Si detecta que se llamó a `get_time_series` con `weeks_included` y `values`, genera un `line_chart` automáticamente debajo de la respuesta.
- **Botón Reset**: llama `agent.reset()` y hace `st.rerun()`.

#### 4.6.3 `ui/insights_page.py`

Maneja:
- **Botón "Generar reporte"**: llama `engine.run(top_k=5)`.
- **KPIs agregados**: `st.metric` con total de hallazgos y breakdown por categoría.
- **Top-5 cards**: cada finding se muestra con color según severity (rojo/naranja/amarillo) y expander con metadata.
- **Tabs por categoría**: 5 tabs, uno por tipo de detector. Cada tab tiene tabla filtrada + botón para descargar CSV.
- **Descarga**: dos `st.download_button` que llaman `render_markdown()` y `render_html()` y entregan el archivo.

### 4.7 Tests — `tests/test_basic.py`

23 tests organizados en 4 clases. Usan un **fixture sintético** para ser deterministas y rápidos (<4s).

**Fixture `synthetic_repo`:**

Construye un `DataRepository` con un mini DataFrame hecho a mano (10 zonas × 3 métricas × 9 semanas). Valores elegidos para:
- Tener una anomalía evidente (caída 40% en zona "Anomalia" entre L1W y L0W).
- Tener una tendencia monotónica (zona "Decayendo" con caída lineal).
- Tener un outlier de benchmark (zona "Estrella" 3σ encima de la media).
- Tener correlación fuerte entre dos métricas.

**Las 4 clases:**

| Clase | Qué cubre |
|---|---|
| `TestRepository` (5 tests) | Carga de datos, vistas long/wide, catálogos, cache, `list_zones` |
| `TestTools` (8 tests) | Cada tool principal con assertions sobre el dict de salida |
| `TestDetectors` (5 tests) | Que cada detector encuentre su caso plantado en el fixture |
| `TestEngine` (5 tests) | Orquestación, ranking, render MD/HTML, estructura del `InsightsReport` |

**Qué NO se testea:**
- Las llamadas a la API de OpenAI. Esa capa se valida manualmente (end-to-end con queries reales).
- La UI de Streamlit. No hay forma razonable de testear automáticamente; se valida a ojo.

**Filosofía**: tests rápidos y determinísticos para la lógica pura (pandas, stats) que es donde están los bugs reales. La capa LLM es más costosa de testear y menos propensa a bugs silenciosos (si el bot responde raro, lo ves al instante).

---

## 5. Contratos entre capas

Esta sección documenta los **contratos implícitos** que hacen que las capas encajen. Son las reglas que, si se rompen, todo se desordena.

### 5.1 `DataRepository` → tools / detectores

- `metrics_wide`, `metrics_long`, `combined_long` **siempre** tienen las columnas documentadas en sus docstrings.
- La columna `WEEK_IDX` siempre es int 0..8 (0 = más antiguo).
- Nombres de columnas en **MAYÚSCULAS** (convención del Excel original).
- Valores `NaN` permitidos en `VALUE` — las tools y detectores deben manejar esto (usan `.dropna(subset=["VALUE"])`).

### 5.2 Tool → agent

- **Entrada**: `repo` + `**kwargs` (los argumentos validados contra el schema).
- **Salida**: `dict` JSON-serializable con:
  - Metadatos contextuales (qué métrica/filtros se usaron).
  - Los datos en sí (records, groups, values, etc.).
  - En caso de error: `{"error": "mensaje legible"}` (el LLM lo ve y puede reformular).
- **Nunca** levantar excepciones no capturadas — romper el loop del agente da mala UX. Por eso `_dispatch_tool` en agent.py tiene un `try/except` amplio.

### 5.3 `Insight` → reporte

Todo detector devuelve `list[Insight]`. La clase `Insight` es:

```python
@dataclass
class Insight:
    category: Literal["anomaly", "trend", "benchmark", "correlation", "opportunity"]
    severity: Literal["critical", "high", "medium", "low"]
    title: str
    description: str
    recommendation: str
    metadata: dict[str, Any]
```

- `title`: una línea, <60 chars, lo que se ve en el ranking.
- `description`: 1-3 frases explicando qué se observó.
- `recommendation`: acción concreta (no "investigar" sin más — algo como "revisar cambios en pricing de la zona X").
- `metadata`: números reales (zona, métrica, valor, delta, z-score). Queda serializable a JSON para el reporte y para la UI.

### 5.4 Streamlit session state

Claves usadas en `st.session_state`:

| Key | Tipo | Página |
|---|---|---|
| `agent` | `RappiAgent` | chatbot_page |
| `messages` | `list[dict]` | chatbot_page (espejo del history para rendering) |
| `report` | `InsightsReport` | insights_page (cacheada entre reruns) |

Cualquier cambio en estos contratos **debe reflejarse en los tests** (por eso están: para prevenir regresiones).

---

## 6. Decisiones clave y sus trade-offs

### 6.1 Function-calling vs text-to-SQL
**Elegido**: function-calling.
**Trade-off**: menos flexible (solo puede hacer lo que 10 funciones predefinidas permitan), pero mucho más auditable, seguro y determinista.
**Mitigación de la rigidez**: `multivariable_query` cubre el 90% de los "¿X pero Y?" que no encajan en las otras tools.

### 6.2 Modelo `gpt-4o-mini` por default
**Trade-off**: más rápido y ~15× más barato que `gpt-4o`. Calidad marginalmente menor en razonamiento complejo, pero para elegir entre 10 tools con schemas claros **no se nota**.
**Escape hatch**: cambiable por `.env`. Si aparece una query compleja que `gpt-4o-mini` resuelve mal, se sube a `gpt-4o` sin redeployar.

### 6.3 Todo en memoria con pandas
**Trade-off**: funciona perfecto hasta ~1M filas. A esa escala hay que migrar a DuckDB o Polars. Con 14K filas actuales sobra.
**Señal para migrar**: si el startup time de la app supera los 5 segundos.

### 6.4 Secuencial en lugar de paralelo en el engine
**Trade-off**: paralelizando con `concurrent.futures` se ganarían ~300ms. Pero añade complejidad de thread safety, races en logging, y no escala con el GIL para pandas. No vale la pena.

### 6.5 Streamlit en vez de FastAPI + React
**Trade-off**: Streamlit es limitado para UX avanzada pero tiene curva de aprendizaje casi nula. Para un demo interno que enseña un concepto es la herramienta correcta.
**Señal para migrar**: si alguien pide autenticación SSO, roles, o presencia en producción real.

### 6.6 Sin base de datos
**Trade-off**: el Excel se re-lee en cada startup. `@st.cache_resource` lo mitiga; en desarrollo es <2s.
**Señal para cambiar**: cuando haya histórico de reportes que consultar.

### 6.7 Tests no cubren la capa LLM
**Trade-off**: reemplazar con snapshot testing sería caro (cuesta dinero cada test) y frágil (el modelo cambia con updates).
**Mitigación**: un plan a futuro es tener un "golden set" de 50 Q&A que se corre manualmente antes de releases. Ver §7.

### 6.8 Español como idioma primario
**Trade-off**: menos universal, pero coincide con el usuario target (ops de Rappi en LatAm). El modelo funciona mejor en español cuando los schemas están en español.
**Si se necesita inglés**: traducir `prompts.py` y `schemas.py` — el resto del sistema es idioma-agnóstico.

---

## 7. Cómo extender el sistema

### 7.1 Agregar una nueva tool al bot

1. Escribir la función en `src/bot/tools.py`:
   ```python
   def my_new_tool(repo, foo: str, bar: int = 10) -> dict:
       # lógica
       return {"result": ..., "metadata": {...}}
   ```
2. Registrarla en `TOOL_FUNCTIONS`.
3. Agregar su schema en `src/bot/schemas.py`:
   ```python
   {
     "type": "function",
     "function": {
       "name": "my_new_tool",
       "description": "...",
       "parameters": {...}
     }
   }
   ```
4. Agregar un test en `TestTools` que construya el fixture, llame la tool, y verifique el output.
5. (Opcional) mencionarla en el system prompt con un ejemplo de uso.

### 7.2 Agregar un nuevo detector

1. Escribir `detect_X(repo)` en `src/insights/detectors.py` con el patrón establecido.
2. Agregarlo al `return` de `run_all_detectors()`.
3. Si introduce una nueva `category`, agregarla al `category_boost` en `engine.py`.
4. Test en `TestDetectors` que verifique detección en el fixture.
5. Si aplica, agregar umbral configurable en `src/config.py` + `.env.example`.

### 7.3 Agregar una métrica o columna al Excel

Solo hay que ajustar:
- `HIGHER_IS_BETTER` / `LOWER_IS_BETTER` en `src/insights/detectors.py` si es una métrica nueva.
- Los catálogos en `DataRepository` se actualizan solos.
- Las tools heredan la nueva métrica automáticamente vía `_resolve_metric_name`.

### 7.4 Migrar a base de datos real

- Reemplazar `DataRepository.from_excel` por `from_postgres(conn_string)`.
- Mantener las mismas vistas (`metrics_long`, `combined_long`).
- **Ningún otro módulo necesita cambios** — esa es precisamente la ganancia del patrón repositorio.

### 7.5 Exponer el bot en Slack

- Instalar Slack SDK.
- En vez de `st.chat_input`, escuchar eventos Slack.
- Llamar `agent.chat(mention_text)` y responder en el canal.
- El `agent` es portable: no depende de Streamlit.

### 7.6 Enviar el reporte por email semanalmente

- Agregar `src/insights/emailer.py` que llame `render_html(report)` y use `smtplib` o SendGrid.
- Programar con cron o GitHub Actions: `python -m src.insights.weekly_job`.
- El reporte ya es autocontenido (CSS inline), así que se ve igual en cualquier cliente.

---

## 8. Apéndice: convenciones de código

- **Python 3.10+** (usa `from __future__ import annotations` y `X | None`).
- **Type hints** en funciones públicas. Internas pueden omitirse si es obvio.
- **Docstrings estilo Google** con secciones `Args:` y `Returns:` cuando hay ≥2 parámetros.
- **Imports**: stdlib → third-party → local, separados por línea en blanco.
- **Logging** en vez de `print`. Nivel por `.env`.
- **Dataclasses** para objetos de datos inmutables/mutables simples; clases normales solo si hay comportamiento real.
- **Funciones puras** cuando se pueda; efectos secundarios aislados y explícitos.
- **Tests antes de merge** de cualquier cambio en `tools.py` o `detectors.py`.

---
