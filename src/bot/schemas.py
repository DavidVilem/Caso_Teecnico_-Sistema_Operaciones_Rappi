"""Schemas de tools en formato OpenAI function-calling.

Estos schemas se envían en cada turno y el modelo decide qué función llamar
y con qué argumentos. Mantener sincronizados con `tools.py`.
"""

from __future__ import annotations

TOOL_SCHEMAS = [
    {
        "type": "function",
        "function": {
            "name": "list_metrics",
            "description": "Lista todas las métricas disponibles en el dataset. Úsala si el usuario pregunta '¿qué métricas tienes?' o cuando necesites confirmar nombres exactos.",
            "parameters": {"type": "object", "properties": {}, "required": []},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "list_countries",
            "description": "Lista los códigos de país disponibles (AR, BR, CL, CO, CR, EC, MX, PE, UY).",
            "parameters": {"type": "object", "properties": {}, "required": []},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "list_zones",
            "description": "Lista zonas disponibles, opcionalmente filtradas por país y/o ciudad.",
            "parameters": {
                "type": "object",
                "properties": {
                    "country": {"type": "string", "description": "Código país ISO-2 (ej: 'CO')."},
                    "city":    {"type": "string", "description": "Nombre de ciudad."},
                    "limit":   {"type": "integer", "default": 50},
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "filter_zones",
            "description": (
                "Ranking: top N zonas ordenadas por una métrica en una semana. "
                "Úsala para preguntas tipo 'top 5 zonas con mayor X', 'cuáles son las peores zonas en Y', etc."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "metric": {"type": "string", "description": "Nombre de la métrica (ej: 'Lead Penetration', 'Orders')."},
                    "week":   {"type": "string", "enum": ["L8W","L7W","L6W","L5W","L4W","L3W","L2W","L1W","L0W"], "default": "L0W"},
                    "country": {"type": "string"},
                    "zone_type": {"type": "string", "enum": ["Wealthy", "Non Wealthy"]},
                    "prioritization": {"type": "string", "enum": ["High Priority", "Prioritized", "Not Prioritized"]},
                    "top_n":   {"type": "integer", "default": 5, "minimum": 1, "maximum": 50},
                    "order":   {"type": "string", "enum": ["desc", "asc"], "default": "desc"},
                },
                "required": ["metric"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "compare_segments",
            "description": "Compara una métrica entre segmentos (ZONE_TYPE, ZONE_PRIORITIZATION o COUNTRY). Devuelve media, mediana, std y conteo por grupo.",
            "parameters": {
                "type": "object",
                "properties": {
                    "metric":     {"type": "string"},
                    "segment_by": {"type": "string", "enum": ["ZONE_TYPE","ZONE_PRIORITIZATION","COUNTRY"]},
                    "week":       {"type": "string", "default": "L0W"},
                    "country":    {"type": "string"},
                },
                "required": ["metric", "segment_by"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_time_series",
            "description": "Serie temporal de una métrica para una zona/ciudad/país específicos. Ideal para preguntas sobre tendencias y evolución.",
            "parameters": {
                "type": "object",
                "properties": {
                    "metric":     {"type": "string"},
                    "zone":       {"type": "string"},
                    "city":       {"type": "string"},
                    "country":    {"type": "string"},
                    "weeks_back": {"type": "integer", "default": 8, "minimum": 2, "maximum": 9},
                },
                "required": ["metric"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "aggregate_metric",
            "description": "Agregación (promedio, mediana, suma, etc.) de una métrica agrupada por país/ciudad/tipo/priorización.",
            "parameters": {
                "type": "object",
                "properties": {
                    "metric":   {"type": "string"},
                    "group_by": {"type": "string", "enum": ["COUNTRY","CITY","ZONE_TYPE","ZONE_PRIORITIZATION"]},
                    "week":     {"type": "string", "default": "L0W"},
                    "agg":      {"type": "string", "enum": ["mean","median","sum","min","max","std"], "default": "mean"},
                },
                "required": ["metric", "group_by"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "multivariable_query",
            "description": (
                "Encuentra zonas que cumplen condiciones sobre VARIAS métricas simultáneamente. "
                "Úsala para preguntas como '¿qué zonas tienen alto X pero bajo Y?'. "
                "Cada condición es {metric, operator, percentile|value}."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "conditions": {
                        "type": "array",
                        "minItems": 1,
                        "items": {
                            "type": "object",
                            "properties": {
                                "metric":     {"type": "string"},
                                "operator":   {"type": "string", "enum": ["gt","lt","gte","lte"], "default": "gt"},
                                "percentile": {"type": "number", "minimum": 0, "maximum": 100, "description": "Umbral relativo: 75 = top 25%; 25 = bottom 25%."},
                                "value":      {"type": "number", "description": "Umbral absoluto; usar sólo si el usuario dice un número explícito."},
                            },
                            "required": ["metric"],
                        },
                    },
                    "week":    {"type": "string", "default": "L0W"},
                    "country": {"type": "string"},
                    "limit":   {"type": "integer", "default": 20},
                },
                "required": ["conditions"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "analyze_growth",
            "description": (
                "Top zonas con mayor crecimiento (o caída) en una métrica sobre las últimas N semanas. "
                "Compara primer tercio vs último tercio del periodo para reducir ruido."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "metric":    {"type": "string", "default": "Orders"},
                    "weeks":     {"type": "integer", "default": 5, "minimum": 2, "maximum": 9},
                    "top_n":     {"type": "integer", "default": 10},
                    "country":   {"type": "string"},
                    "direction": {"type": "string", "enum": ["up","down"], "default": "up"},
                },
                "required": ["metric"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "correlate_metrics",
            "description": "Correlación de Pearson entre dos métricas a nivel zona para una semana dada.",
            "parameters": {
                "type": "object",
                "properties": {
                    "metric_a": {"type": "string"},
                    "metric_b": {"type": "string"},
                    "week":     {"type": "string", "default": "L0W"},
                    "country":  {"type": "string"},
                },
                "required": ["metric_a", "metric_b"],
            },
        },
    },
]
