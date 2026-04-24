"""Tools de análisis que el LLM puede invocar vía function calling.


  * Recibe argumentos tipados (validados por el schema JSON en schemas.py).
  * Devuelve un dict JSON-serializable (no arrays numpy ni objetos pandas).
  * Es **determinista**: mismas entradas ⇒ mismo output. El LLM no "ejecuta
    queries" sino que compone llamadas a estas funciones; esto hace el
    sistema auditable y reproducible.
  * Cada dict incluye metadatos (`metric_used`, `week_used`, etc.) para que
    el LLM responda con precisión sobre qué filtros aplicó.

Todas las tools reciben un `DataRepository` por inyección.
"""

from __future__ import annotations

import logging
from typing import Any, Literal

import numpy as np
import pandas as pd

from src.config import settings
from src.data import DataRepository

logger = logging.getLogger(__name__)

# Orden cronológico de semanas (referencia: index 0 = L8W, 8 = L0W)
WEEK_COLS = list(settings.week_cols)

# ==================================================================
# Helpers internos
# ==================================================================
def _filter_metrics(
    repo: DataRepository,
    metric: str,
    country: str | None = None,
    city: str | None = None,
    zone: str | None = None,
    zone_type: str | None = None,
    prioritization: str | None = None,
) -> pd.DataFrame:
    """Aplica filtros comunes. Usa `combined_long` para soportar 'Orders'."""
    df = repo.combined_long
    df = df[df["METRIC"].str.lower() == metric.lower()]
    if country:
        df = df[df["COUNTRY"].str.upper() == country.upper()]
    if city:
        df = df[df["CITY"].str.lower() == city.lower()]
    if zone:
        df = df[df["ZONE"].str.lower() == zone.lower()]
    if zone_type and "ZONE_TYPE" in df.columns:
        df = df[df["ZONE_TYPE"].str.lower() == zone_type.lower()]
    if prioritization and "ZONE_PRIORITIZATION" in df.columns:
        df = df[df["ZONE_PRIORITIZATION"].str.lower() == prioritization.lower()]
    return df


def _records(df: pd.DataFrame, max_rows: int = 50) -> list[dict[str, Any]]:
    """Convierte DataFrame a lista de dicts limpios (redondea floats, quita NaN)."""
    df = df.head(max_rows).copy()
    for c in df.select_dtypes(include="number").columns:
        df[c] = df[c].round(4)
    return df.where(pd.notna(df), None).to_dict(orient="records")


def _resolve_metric_name(repo: DataRepository, user_input: str) -> str:
    """Matcheo fuzzy sencillo: el LLM a veces escribe 'lead penetration'
    vs nombre oficial 'Lead Penetration'.
    """
    user_low = user_input.strip().lower()
    for name in repo.metric_names:
        if name.lower() == user_low:
            return name
    # substring match
    matches = [n for n in repo.metric_names if user_low in n.lower()]
    if len(matches) == 1:
        return matches[0]
    if len(matches) > 1:
        # prefer shortest match (más específico)
        return min(matches, key=len)
    raise ValueError(
        f"Métrica '{user_input}' no existe. Disponibles: {', '.join(repo.metric_names)}"
    )


# ==================================================================
# TOOLS expuestas al LLM
# ==================================================================
def list_metrics(repo: DataRepository) -> dict[str, Any]:
    """Lista todas las métricas disponibles (incluye 'Orders')."""
    return {"metrics": repo.metric_names, "total": len(repo.metric_names)}


def list_countries(repo: DataRepository) -> dict[str, Any]:
    return {"countries": repo.countries}


def list_zones(
    repo: DataRepository,
    country: str | None = None,
    city: str | None = None,
    limit: int = 50,
) -> dict[str, Any]:
    zones = repo.list_zones(country=country, city=city)
    return {
        "zones": zones[:limit],
        "total": len(zones),
        "truncated": len(zones) > limit,
    }


def filter_zones(
    repo: DataRepository,
    metric: str,
    week: str = "L0W",
    country: str | None = None,
    zone_type: str | None = None,
    prioritization: str | None = None,
    top_n: int = 5,
    order: Literal["desc", "asc"] = "desc",
) -> dict[str, Any]:
    """Ranking: top N zonas por métrica en una semana.

    Ejemplo LLM: "¿Cuáles son las 5 zonas con mayor % Lead Penetration esta semana?"
    → filter_zones(metric="Lead Penetration", top_n=5, order="desc")
    """
    metric = _resolve_metric_name(repo, metric)
    df = _filter_metrics(repo, metric, country=country, zone_type=zone_type,
                         prioritization=prioritization)
    df = df[df["WEEK"] == week].dropna(subset=["VALUE"])

    ascending = order == "asc"
    df = df.sort_values("VALUE", ascending=ascending).head(top_n)

    cols = ["COUNTRY", "CITY", "ZONE", "ZONE_TYPE", "ZONE_PRIORITIZATION", "VALUE"]
    cols = [c for c in cols if c in df.columns]
    return {
        "metric": metric,
        "week": week,
        "order": order,
        "filters": {"country": country, "zone_type": zone_type,
                    "prioritization": prioritization},
        "rows": _records(df[cols], max_rows=top_n),
        "count": len(df),
    }


def compare_segments(
    repo: DataRepository,
    metric: str,
    segment_by: Literal["ZONE_TYPE", "ZONE_PRIORITIZATION", "COUNTRY"],
    week: str = "L0W",
    country: str | None = None,
) -> dict[str, Any]:
    """Compara estadísticos (media, mediana, etc.) de una métrica entre segmentos.

    Ejemplo: "Compara Perfect Order entre Wealthy y Non Wealthy en México"
    → compare_segments(metric="Perfect Orders", segment_by="ZONE_TYPE", country="MX")
    """
    metric = _resolve_metric_name(repo, metric)
    df = _filter_metrics(repo, metric, country=country)
    df = df[df["WEEK"] == week].dropna(subset=["VALUE"])

    if segment_by not in df.columns or df[segment_by].isna().all():
        return {
            "error": f"No se puede segmentar por {segment_by} (columna vacía o inexistente)."
        }

    agg = df.groupby(segment_by)["VALUE"].agg(["mean", "median", "std", "count"]).round(4)
    agg = agg.reset_index()
    return {
        "metric": metric,
        "week": week,
        "segment_by": segment_by,
        "country_filter": country,
        "segments": _records(agg),
    }


def get_time_series(
    repo: DataRepository,
    metric: str,
    zone: str | None = None,
    city: str | None = None,
    country: str | None = None,
    weeks_back: int = 8,
) -> dict[str, Any]:
    """Serie temporal de una métrica. Si no se pasa zona, agrega por los filtros.

    Ejemplo: "Evolución de Gross Profit UE en Chapinero últimas 8 semanas"
    → get_time_series(metric="Gross Profit UE", zone="Chapinero", weeks_back=8)
    """
    metric = _resolve_metric_name(repo, metric)
    df = _filter_metrics(repo, metric, country=country, city=city, zone=zone)
    if df.empty:
        return {"error": "Sin datos para esos filtros.", "rows": []}

    # Si hay múltiples zonas ⇒ agregamos por semana (media)
    series = (
        df.groupby("WEEK_IDX")
        .agg(VALUE=("VALUE", "mean"), WEEK=("WEEK", "first"), N_ZONES=("ZONE", "nunique"))
        .reset_index()
        .sort_values("WEEK_IDX")
    )
    # Filtramos weeks_back (0 = L8W, 8 = L0W)
    min_idx = max(0, 8 - weeks_back + 1)
    series = series[series["WEEK_IDX"] >= min_idx]

    # Delta vs primera semana reportada
    if len(series) >= 2:
        first, last = series["VALUE"].iloc[0], series["VALUE"].iloc[-1]
        delta_pct = ((last - first) / first * 100) if first not in (0, None) else None
    else:
        delta_pct = None

    return {
        "metric": metric,
        "scope": {"country": country, "city": city, "zone": zone},
        "weeks_included": list(series["WEEK"]),
        "values": [round(v, 4) if pd.notna(v) else None for v in series["VALUE"]],
        "n_zones_aggregated": int(series["N_ZONES"].iloc[0]) if len(series) else 0,
        "delta_pct_first_to_last": round(delta_pct, 2) if delta_pct is not None else None,
    }


def aggregate_metric(
    repo: DataRepository,
    metric: str,
    group_by: Literal["COUNTRY", "CITY", "ZONE_TYPE", "ZONE_PRIORITIZATION"],
    week: str = "L0W",
    agg: Literal["mean", "median", "sum", "min", "max", "std"] = "mean",
) -> dict[str, Any]:
    """Agregación por grupo. Ej: "promedio de Lead Penetration por país"."""
    metric = _resolve_metric_name(repo, metric)
    df = _filter_metrics(repo, metric)
    df = df[df["WEEK"] == week].dropna(subset=["VALUE"])

    if group_by not in df.columns:
        return {"error": f"Columna {group_by} no existe."}

    result = (
        df.groupby(group_by)["VALUE"]
        .agg(agg)
        .round(4)
        .reset_index()
        .sort_values("VALUE", ascending=False)
    )
    return {
        "metric": metric,
        "group_by": group_by,
        "week": week,
        "aggregation": agg,
        "groups": _records(result, max_rows=50),
    }


def multivariable_query(
    repo: DataRepository,
    conditions: list[dict[str, Any]],
    week: str = "L0W",
    country: str | None = None,
    limit: int = 20,
) -> dict[str, Any]:
    """Zonas que cumplen condiciones sobre MÚLTIPLES métricas simultáneamente.

    Cada condición es un dict:
        {"metric": "Lead Penetration", "operator": "gt", "percentile": 75}
        {"metric": "Perfect Orders",   "operator": "lt", "percentile": 25}

    Alternativamente se puede pasar "value" absoluto en vez de "percentile".

    Ejemplo: "¿Qué zonas tienen alto Lead Penetration pero bajo Perfect Order?"
    → dos condiciones con percentiles 75 / 25.
    """
    if not conditions:
        return {"error": "Debes pasar al menos una condición."}

    pivot = (
        repo.combined_long[repo.combined_long["WEEK"] == week]
        .pivot_table(
            index=["COUNTRY", "CITY", "ZONE", "ZONE_TYPE", "ZONE_PRIORITIZATION"],
            columns="METRIC",
            values="VALUE",
            aggfunc="first",
        )
        .reset_index()
    )
    if country:
        pivot = pivot[pivot["COUNTRY"].str.upper() == country.upper()]

    description = []
    mask = pd.Series(True, index=pivot.index)
    for cond in conditions:
        metric = _resolve_metric_name(repo, cond["metric"])
        if metric not in pivot.columns:
            return {"error": f"Métrica {metric} no presente tras el pivot."}
        op = cond.get("operator", "gt").lower()

        if "percentile" in cond:
            pct = float(cond["percentile"])
            threshold = pivot[metric].quantile(pct / 100)
            desc_threshold = f"p{pct:.0f}={threshold:.4f}"
        else:
            threshold = float(cond["value"])
            desc_threshold = f"{threshold:.4f}"

        if op in ("gt", ">"):
            cond_mask = pivot[metric] > threshold
            desc_op = ">"
        elif op in ("lt", "<"):
            cond_mask = pivot[metric] < threshold
            desc_op = "<"
        elif op in ("gte", ">="):
            cond_mask = pivot[metric] >= threshold
            desc_op = ">="
        elif op in ("lte", "<="):
            cond_mask = pivot[metric] <= threshold
            desc_op = "<="
        else:
            return {"error": f"Operador inválido: {op}"}

        mask &= cond_mask
        description.append(f"{metric} {desc_op} {desc_threshold}")

    result = pivot[mask].copy()
    # Mostramos solo las métricas usadas en las condiciones + identificadores
    metric_cols = [_resolve_metric_name(repo, c["metric"]) for c in conditions]
    id_cols = ["COUNTRY", "CITY", "ZONE", "ZONE_TYPE", "ZONE_PRIORITIZATION"]
    result = result[id_cols + metric_cols]
    return {
        "conditions_applied": description,
        "week": week,
        "country_filter": country,
        "matches": len(result),
        "zones": _records(result, max_rows=limit),
    }


def analyze_growth(
    repo: DataRepository,
    metric: str = "Orders",
    weeks: int = 5,
    top_n: int = 10,
    country: str | None = None,
    direction: Literal["up", "down"] = "up",
) -> dict[str, Any]:
    """Zonas con mayor crecimiento (o caída) en una métrica sobre N semanas.

    Ejemplo: "Zonas que más crecen en órdenes en las últimas 5 semanas"
    → analyze_growth(metric="Orders", weeks=5, direction="up")

    El crecimiento se calcula como % entre la media de las primeras y últimas
    (weeks/2) semanas del periodo, para suavizar ruido de una sola semana.
    """
    metric = _resolve_metric_name(repo, metric)
    df = _filter_metrics(repo, metric, country=country)

    # Tomamos las últimas `weeks` semanas
    df = df[df["WEEK_IDX"] >= (9 - weeks)]

    # Pivot wide: filas = zona, columnas = semana
    pv = df.pivot_table(
        index=["COUNTRY", "CITY", "ZONE"], columns="WEEK_IDX", values="VALUE",
        aggfunc="first",
    ).dropna(how="any")

    if pv.empty:
        return {"error": "Sin datos suficientes para el periodo solicitado."}

    half = max(1, weeks // 2)
    first_cols = list(pv.columns[:half])
    last_cols = list(pv.columns[-half:])
    avg_first = pv[first_cols].mean(axis=1)
    avg_last = pv[last_cols].mean(axis=1)

    growth = (avg_last - avg_first) / avg_first.replace(0, np.nan) * 100
    growth = growth.dropna()

    result = pd.DataFrame({
        "AVG_FIRST": avg_first.round(2),
        "AVG_LAST": avg_last.round(2),
        "GROWTH_PCT": growth.round(2),
    }).reset_index()

    ascending = direction == "down"
    result = result.sort_values("GROWTH_PCT", ascending=ascending).head(top_n)

    return {
        "metric": metric,
        "weeks_analyzed": weeks,
        "direction": direction,
        "top": _records(result, max_rows=top_n),
    }


def correlate_metrics(
    repo: DataRepository,
    metric_a: str,
    metric_b: str,
    week: str = "L0W",
    country: str | None = None,
) -> dict[str, Any]:
    """Correlación de Pearson entre dos métricas a nivel zona.

    Ejemplo: "¿Hay correlación entre Lead Penetration y Perfect Orders?"
    """
    metric_a = _resolve_metric_name(repo, metric_a)
    metric_b = _resolve_metric_name(repo, metric_b)

    pivot = (
        repo.combined_long[repo.combined_long["WEEK"] == week]
        .pivot_table(index=["ZONE"], columns="METRIC", values="VALUE", aggfunc="first")
    )
    if country:
        # re-filtro usando mapping ZONE → COUNTRY
        zone_country = repo.metrics_wide[["ZONE", "COUNTRY"]].drop_duplicates().set_index("ZONE")
        pivot = pivot.join(zone_country)
        pivot = pivot[pivot["COUNTRY"].str.upper() == country.upper()]
        pivot = pivot.drop(columns="COUNTRY")

    if metric_a not in pivot.columns or metric_b not in pivot.columns:
        return {"error": "Alguna métrica no está disponible tras el pivot."}

    pair = pivot[[metric_a, metric_b]].dropna()
    if len(pair) < 10:
        return {"error": f"Muy pocos puntos tras limpieza ({len(pair)})"}

    corr = pair.corr().iloc[0, 1]
    return {
        "metric_a": metric_a,
        "metric_b": metric_b,
        "week": week,
        "country_filter": country,
        "pearson_r": round(float(corr), 4),
        "n_zones": int(len(pair)),
        "interpretation": _interpret_corr(corr),
    }


def _interpret_corr(r: float) -> str:
    abs_r = abs(r)
    if abs_r < 0.2:
        strength = "muy débil / nula"
    elif abs_r < 0.4:
        strength = "débil"
    elif abs_r < 0.6:
        strength = "moderada"
    elif abs_r < 0.8:
        strength = "fuerte"
    else:
        strength = "muy fuerte"
    sign = "positiva" if r >= 0 else "negativa"
    return f"correlación {strength} {sign} (r={r:.2f})"


# ==================================================================
# Registry: mapa nombre → función
# ==================================================================
TOOL_FUNCTIONS = {
    "list_metrics": list_metrics,
    "list_countries": list_countries,
    "list_zones": list_zones,
    "filter_zones": filter_zones,
    "compare_segments": compare_segments,
    "get_time_series": get_time_series,
    "aggregate_metric": aggregate_metric,
    "multivariable_query": multivariable_query,
    "analyze_growth": analyze_growth,
    "correlate_metrics": correlate_metrics,
}
