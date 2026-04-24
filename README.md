# Sistema de Análisis Inteligente para Operaciones Rappi

Este proyecto propone una forma más simple y práctica de acercar los datos operacionales de Rappi a los equipos de negocio. La idea central es que cualquier persona pueda hacer preguntas en lenguaje natural, obtener respuestas claras sobre las métricas por zona y, además, recibir hallazgos automáticos que ayuden a detectar riesgos, oportunidades y cambios relevantes en la operación.

La solución combina dos componentes principales:

- Un **bot conversacional**, que responde preguntas sobre los datos usando OpenAI function calling sobre funciones controladas en pandas.
- Un **motor de insights**, que analiza la base completa y genera un reporte ejecutivo con anomalías, tendencias, benchmarks, correlaciones y oportunidades.

> En términos simples: el bot responde lo que el usuario pregunta; el motor de insights encuentra lo importante aunque nadie lo haya preguntado todavía.

---

## 1. Por qué se eligió esta arquitectura

### 1.1 Function calling en lugar de Text-to-SQL

Una alternativa natural era conectar el modelo directamente a una base SQL y permitirle generar consultas. Sin embargo, para este caso decidimos usar **function calling** porque ofrece más control, seguridad y trazabilidad.

| Dimensión | Text-to-SQL | Function calling elegido |
|---|---|---|
| Seguridad | El modelo puede generar SQL arbitrario, con riesgo de consultas no deseadas o peligrosas | El modelo solo puede ejecutar funciones previamente definidas |
| Determinismo | Una misma pregunta puede producir consultas SQL diferentes | Los parámetros siguen esquemas JSON tipados y validados |
| Auditabilidad | Es necesario revisar cada consulta generada | Se registra la función llamada, sus parámetros y el resultado |
| Latencia | Requiere generar, interpretar y ejecutar SQL | Los datos se consultan en memoria con pandas |
| Costo del LLM | El modelo debe razonar sobre sintaxis SQL | El modelo solo decide qué herramienta usar y con qué argumentos |

En esta arquitectura, el LLM **no programa ni consulta libremente la base**. Su rol es orquestar. El modelo recibe una lista de herramientas disponibles, interpreta la intención del usuario, selecciona la función adecuada y luego explica el resultado en lenguaje natural.

Por ejemplo, herramientas como `top_zones_by_metric`, `compare_segments` o `multivariable_query` son funciones pandas con parámetros claramente definidos. Esto hace que el sistema sea más seguro, más fácil de auditar y más estable para una demo técnica o para una futura evolución productiva.

### 1.2 Modelo seleccionado: `gpt-4o-mini` por defecto

El modelo configurado por defecto es `gpt-4o-mini`, principalmente por su equilibrio entre costo, velocidad y calidad. Para un escenario de function calling con herramientas bien documentadas, no se necesita que el modelo resuelva toda la lógica analítica desde cero; necesita entender la pregunta, elegir la herramienta correcta y comunicar bien el resultado.

Por eso, `gpt-4o-mini` resulta suficiente para la mayoría de consultas esperadas, con menor latencia y menor costo que modelos más grandes. De todas formas, el modelo puede cambiarse fácilmente desde el archivo `.env` mediante la variable `OPENAI_MODEL`.

### 1.3 Separación entre chatbot e insights

El sistema separa claramente dos necesidades distintas:

- El **chatbot** atiende preguntas puntuales del usuario. Es reactivo y funciona bajo demanda.
- El **motor de insights** analiza toda la información de forma proactiva. No espera preguntas; busca señales relevantes dentro de los datos.

Ambos componentes comparten el mismo `DataRepository`, pero su lógica está desacoplada. Esto permite evolucionarlos de manera independiente: se pueden agregar nuevas herramientas al bot sin afectar los detectores, o mejorar el motor de insights sin cambiar la experiencia conversacional.

### 1.4 Normalización de formato wide a long

El archivo original viene en formato wide, con columnas como `L8W_ROLL`, `L7W_ROLL` o `L0W_ROLL`. Para facilitar el análisis, el sistema transforma esa estructura a formato long, donde cada fila representa una combinación de zona, métrica y semana.

Esta transformación se hace una sola vez y queda cacheada con `@cached_property`. Así, las herramientas y los detectores trabajan sobre una vista homogénea, más sencilla de filtrar, agrupar y analizar.

Esta decisión simplifica bastante la lógica posterior porque:

- Todas las métricas quedan en una estructura común.
- Las series de tiempo se pueden construir fácilmente con `groupby` y `sort`.
- La columna `WEEK_IDX`, con valores numéricos de 0 a 8, permite calcular tendencias y regresiones de forma directa.

---

## 2. Stack técnico

| Capa | Tecnología | Por qué se usa |
|---|---|---|
| UI | **Streamlit** | Permite construir una demo multipágina de forma rápida y clara |
| LLM | **OpenAI API** con `gpt-4o-mini` por defecto | Buen soporte para function calling, baja latencia y costo controlado |
| Datos | **Pandas + NumPy** | El volumen del dataset cabe cómodamente en memoria |
| Estadística | **SciPy** | Se usa para correlaciones y regresiones mediante `pearsonr` y `linregress` |
| Visualización | **Plotly** | Gráficos interactivos, exportables y fáciles de integrar en Streamlit |
| Reportes | **Jinja2 + string.Template** | Permite generar reportes Markdown y HTML autocontenidos |
| Tests | **pytest** | Pruebas rápidas, deterministas y fáciles de ejecutar en cualquier entorno |

---

## 3. Instalación y ejecución

### 3.1 Requisitos

Para ejecutar el proyecto se necesita:

- Python **3.10 o superior**
- Una API key de OpenAI, normalmente con formato `sk-proj-...`

### 3.2 Configuración inicial

El proyecto se puede levantar con tres pasos principales:

```bash
# 1. Instalar dependencias
pip install -r requirements.txt

# 2. Configurar la API key
cp .env.example .env
# Luego editar el archivo .env y agregar OPENAI_API_KEY

# 3. Ejecutar la aplicación
streamlit run app.py
```

Después de ejecutar el comando, la aplicación queda disponible en:

```text
http://localhost:8501
```

La interfaz tiene dos páginas principales:

- **Chatbot**: para hacer preguntas libres sobre los datos.
- **Reporte de Insights**: para ejecutar el motor de análisis y descargar el reporte.

### 3.3 Variables de entorno

El archivo `.env` permite configurar el modelo, la ruta de datos y los principales umbrales del motor de insights sin modificar el código.

```bash
OPENAI_API_KEY=sk-...               # Requerido
OPENAI_MODEL=gpt-4o-mini            # Puede cambiarse a gpt-4o si se necesita más razonamiento
DATA_PATH=data/raw/rappi_data.xlsx  # Ruta al archivo Excel

# Umbrales del motor de insights
ANOMALY_WOW_THRESHOLD=0.10          # Cambio WoW mayor a 10% dispara una anomalía
TREND_MIN_WEEKS=3                   # Semanas consecutivas para marcar tendencia
BENCHMARK_ZSCORE_THRESHOLD=1.5      # |z| >= 1.5 frente al grupo comparable
CORRELATION_THRESHOLD=0.6           # |r| >= 0.6 para considerar una correlación relevante
```

### 3.4 Ejecución de pruebas

```bash
pytest tests/ -v
```

Las pruebas usan una fixture sintética, por lo que no dependen del Excel real ni de la API de OpenAI. Esto permite validar la lógica determinista del sistema, como carga de datos, transformaciones, herramientas y detectores, de forma rápida y reproducible.

---

## 4. Estructura del proyecto

```text
rappi-insights-system/
├── app.py                      # Punto de entrada de Streamlit y router de páginas
├── requirements.txt
├── .env.example                # Plantilla de configuración
├── .gitignore
├── README.md                   # Documentación principal
│
├── data/
│   └── raw/
│       └── rappi_data.xlsx     # Dataset provisto
│
├── src/
│   ├── config.py               # Settings con dataclass y carga de variables .env
│   │
│   ├── data/
│   │   └── loader.py           # DataRepository con vistas wide, long y combined cacheadas
│   │
│   ├── bot/
│   │   ├── agent.py            # RappiAgent y loop de uso de herramientas
│   │   ├── tools.py            # Funciones pandas expuestas al LLM
│   │   ├── schemas.py          # JSON schemas para OpenAI function calling
│   │   └── prompts.py          # System prompt con contexto de negocio
│   │
│   ├── insights/
│   │   ├── engine.py           # Orquestación de detectores y generación del reporte
│   │   ├── detectors.py        # Detectores de anomalías, tendencias, benchmarks, correlaciones y oportunidades
│   │   └── report.py           # Render de reportes Markdown, HTML y PDF opcional
│   │
│   └── viz/
│       └── charts.py           # Gráficos Plotly con paleta visual de Rappi
│
├── ui/
│   ├── chatbot_page.py         # Página del bot: historial, sugerencias y trace debug
│   └── insights_page.py        # Página del reporte: KPIs, tabs y descargas
│
└── tests/
    └── test_basic.py           # Pruebas con datos sintéticos deterministas
```

---

## 5. Bot conversacional

### 5.1 Herramientas disponibles para el LLM

El bot cuenta con diez herramientas principales. Cada una cubre un tipo de pregunta común dentro de un contexto operacional.

| Tool | Tipo de pregunta que resuelve |
|---|---|
| `list_metrics` | “¿Qué métricas hay disponibles?” |
| `list_geography` | “¿Qué ciudades o países están en la base?” |
| `top_zones_by_metric` | “¿Cuáles son las zonas con mayor Lead Penetration?” |
| `filter_zones` | “Muéstrame zonas de Bogotá con ZONE_TYPE = Wealthy” |
| `compare_segments` | “Compara Perfect Orders entre Wealthy y Non Wealthy en México” |
| `get_time_series` | “Muéstrame la evolución de Gross Profit UE en Chapinero” |
| `aggregate_metric` | “¿Cuál es el promedio de Lead Penetration por país?” |
| `multivariable_query` | “Encuentra zonas con alto Lead Penetration pero bajo Perfect Orders” |
| `analyze_growth` | “¿Qué zonas crecen más en órdenes durante las últimas semanas?” |
| `correlate_metrics` | “¿Existe correlación entre Lead Penetration y Perfect Orders?” |

Cada herramienta devuelve un diccionario JSON serializable. El LLM usa ese resultado para construir una respuesta clara, contextualizada y fácil de entender para el usuario final.

### 5.2 Capacidades transversales

El bot incluye varias capacidades pensadas para mejorar la experiencia de usuario y la trazabilidad técnica:

- **Memoria conversacional**: `st.session_state.messages` conserva el historial de conversación para que el agente mantenga contexto entre turnos.
- **Sugerencias iniciales**: la interfaz muestra preguntas de ejemplo para ayudar al usuario a empezar.
- **Fuzzy matching de métricas**: entradas como `lead penetration`, `Lead Penetration` o `lp` se resuelven al nombre canónico de la métrica.
- **Trace debug**: permite ver qué herramienta llamó el modelo, con qué parámetros y qué resultado obtuvo.
- **Auto-chart**: cuando la respuesta incluye una serie temporal o comparación, el sistema puede renderizar automáticamente un gráfico con Plotly.
- **Control de loops**: se limita el uso de herramientas a seis iteraciones por turno para evitar ciclos innecesarios y controlar el consumo de tokens.

### 5.3 Ejemplos de preguntas validadas

Estas son algunas preguntas probadas de extremo a extremo con los datos reales:

```text
Dame las 5 zonas con mayor Lead Penetration esta semana
Compara Perfect Orders entre Wealthy y Non Wealthy en México
Muéstrame la evolución de Gross Profit UE en Chapinero
¿Cuál es el promedio de Pro Adoption por país?
Encuentra zonas con alto Lead Penetration pero bajo Perfect Orders
¿Qué zonas crecen más en órdenes en las últimas 5 semanas?
¿Hay correlación entre Lead Penetration y Perfect Orders?
```

---

## 6. Motor de insights

El motor de insights analiza toda la base y ejecuta cinco detectores estadísticos. Su objetivo es encontrar señales útiles para la operación sin depender de que alguien formule una pregunta específica.

El resultado final es un `InsightsReport` ordenado por relevancia y severidad.

### 6.1 Detectores

| Detector | Qué busca | Lógica principal |
|---|---|---|
| **Anomalías WoW** | Cambios fuertes entre la última y la penúltima semana | `|Δ%| > 10%`, configurable |
| **Tendencias** | Mejora o deterioro consistente | Tres o más semanas monotónicas y regresión con `p < 0.05` |
| **Benchmarks** | Zonas desalineadas frente a sus pares | z-score dentro de `COUNTRY × ZONE_TYPE`, con `|z| ≥ 1.5` y `n ≥ 5` |
| **Correlaciones** | Métricas que se mueven juntas | Pearson entre métricas de la semana actual, con `|r| ≥ 0.6` |
| **Oportunidades** | Zonas con potencial de mejora alcanzable | Brecha frente a la mediana del grupo comparable |

### 6.2 Niveles de severidad

Los hallazgos se clasifican en tres niveles:

- `critical`: cambios superiores al 30% o z-score mayor a 2.5.
- `high`: cambios superiores al 20% o z-score mayor a 2.0.
- `medium`: casos que superan el umbral mínimo configurado.

El ranking combina severidad y tipo de hallazgo. Las anomalías y oportunidades reciben mayor prioridad porque suelen estar más cerca de una acción operativa concreta. Las correlaciones, aunque son útiles, se tratan más como contexto analítico.

### 6.3 Métricas direccionales

El archivo `detectors.py` define qué métricas se interpretan como “mientras más alto, mejor” mediante el conjunto `HIGHER_IS_BETTER`.

Casi todas las métricas siguen esa lógica, excepto `Restaurants Markdowns / GMV`, donde un valor menor es preferible porque representa menor nivel de descuentos.

Esta definición es importante porque permite interpretar si una subida o una caída es positiva o negativa según la naturaleza de cada métrica.

### 6.4 Reporte generado

La página **Reporte de Insights** presenta el análisis de forma ejecutiva. Incluye:

- KPIs agregados con el total de hallazgos por categoría.
- Top 5 de insights críticos con acción recomendada.
- Tabs por categoría para explorar el detalle completo.
- Botones para descargar el reporte en **Markdown** o **HTML**.

El reporte HTML es autocontenido, con estilos incluidos en el mismo archivo. Esto permite enviarlo por correo o compartirlo sin depender del entorno donde se generó.

---

## 7. Tests

El proyecto incluye 23 pruebas automatizadas con datos sintéticos. Estas pruebas cubren los componentes principales del sistema:

```text
TestRepository (5)    → carga de datos, vistas wide/long, joins y cache
TestTools      (8)    → herramientas principales expuestas al LLM
TestDetectors  (5)    → detectores estadísticos independientes
TestEngine     (5)    → orquestación, ranking y render de reportes
```

Resultado esperado:

```bash
$ pytest tests/ -q
.......................                                                  [100%]
23 passed in 3.39s
```

Una decisión importante es que estas pruebas **no llaman a la API de OpenAI**. La capa del LLM se valida manualmente de extremo a extremo, mientras que la lógica determinista de datos, estadísticas y renderizado queda cubierta por pruebas automatizadas.

Esto ayuda a separar lo que debe ser reproducible de lo que depende del comportamiento del modelo.

---

## 8. Pensamiento estratégico y extensiones futuras

Además de resolver el caso técnico, el sistema deja abierta una ruta clara de evolución. Estas son las mejoras que tendrían mayor sentido por retorno esperado.

### 8.1 Quick wins: 1 a 2 semanas

1. **Envío automático del reporte**  
   Programar el envío del reporte todos los lunes a las 7:00 a. m. usando SMTP o SendGrid. Como el reporte ya se genera en HTML autocontenido, la implementación sería relativamente directa.

2. **Cache de respuestas del LLM**  
   Guardar respuestas usando un hash de `(query, data_fingerprint)`. Esto permitiría responder de inmediato consultas repetidas, reduciendo costo y latencia.

3. **Golden set para evaluar el bot**  
   Crear un conjunto de 50 preguntas de referencia con respuestas esperadas. Esto permitiría medir regresiones después de cada cambio y tratar el bot como un producto que mejora de forma controlada, no como una demo difícil de mantener.

### 8.2 Mediano plazo: 1 a 2 meses

4. **Bot en Slack o Teams**  
   Exponer el mismo agente como bot corporativo para que los equipos de operación puedan hacer preguntas desde las herramientas donde ya trabajan.

5. **Análisis causal**  
   Integrar librerías como DoWhy o causalml para avanzar desde “qué pasó” hacia “por qué pudo haber pasado”. Por ejemplo, identificar si una caída en Perfect Orders está relacionada con un cambio operativo específico o con un lanzamiento reciente.

6. **Embeddings de zonas**  
   Representar cada zona como un vector de métricas normalizadas. Esto permitiría comparar zonas de forma más semántica, encontrando zonas similares aunque pertenezcan a países o segmentos distintos.

7. **Roles y permisos**  
   Incorporar filtros por perfil. Por ejemplo, un country manager de México debería ver únicamente información relacionada con México. El agente aplicaría esos filtros antes de ejecutar cualquier herramienta.

### 8.3 Evolución estratégica: trimestre o más

8. **Histórico de reportes en base de datos**  
   Guardar cada reporte generado para analizar patrones en el tiempo. Esto permitiría responder preguntas como: “¿Qué insights aparecen semana tras semana sin que se tome acción?”.

9. **MCP server**  
   Exponer las herramientas como un servidor MCP para que otros sistemas o agentes puedan consumir la misma capa analítica. Esto convertiría las funciones del proyecto en una plataforma reutilizable.

10. **Del insight a la acción**  
   Cerrar el ciclo operativo. Por ejemplo, si aparece un insight crítico, el sistema podría crear automáticamente un ticket en Jira, asignarlo a un responsable y definir una fecha de seguimiento. En ese punto, la solución deja de ser solo un reporte y empieza a comportarse como un sistema de gestión operacional.

---

## 9. Notas honestas sobre los datos dummy

Durante la validación de extremo a extremo, el motor encontró **4.501 hallazgos** sobre el dataset completo. Este número debe interpretarse con cuidado porque los datos son sintéticos.

Hay dos puntos importantes:

- Varias anomalías críticas en `Gross Profit UE` aparecen por valores negativos o cercanos a cero. En esos casos, los porcentajes de cambio pueden crecer de forma exagerada.
- Las correlaciones Pearson son bajas, alrededor de `r ≈ 0.04`, porque los datos dummy no tienen relaciones estructurales reales entre variables.

Esto no significa que el sistema esté fallando. Significa que el motor está leyendo correctamente una base que no necesariamente representa patrones reales de negocio.

Con datos productivos, los rankings deberían tener más sentido operacional. Además, el código ya incluye defensas como clipping, mínimos de muestra y manejo de valores nulos para hacerlo más robusto ante escenarios reales.

---

## 10. Stack en números

El proyecto queda resumido así:

- **Aproximadamente 2.000 líneas** de Python productivo.
- **10 herramientas** documentadas con JSON schema.
- **5 detectores** estadísticos.
- **23 pruebas automatizadas**, todas verdes y con ejecución menor a 4 segundos.
- **2 páginas** en Streamlit, incluyendo chatbot, reporte y trace debug.
- **0 llamadas SQL**, porque todo el análisis se ejecuta en memoria con pandas.

