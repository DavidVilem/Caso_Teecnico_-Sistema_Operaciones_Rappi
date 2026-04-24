"""Detectores de insights automáticos.

Cada detector recibe el `DataRepository` y devuelve una lista de `Insight`
ordenada por severidad. El engine combina los resultados en el reporte.

Insight = objeto estructurado con:
    * category: anomaly | trend | benchmark | correlation | opportunity
    * severity: critical | high | medium | low
    * title: string corto
    * description: explicación de 1-3 frases
    * recommendation: acción sugerida
    * metadata: dict con los números / zonas referenciadas
"""

from __future__ import annotations

import logging
from dataclasses import asdict, dataclass, field
from typing import Any, Literal

import numpy as np
import pandas as pd

from src.config import settings
from src.data import DataRepository

logger = logging.getLogger(__name__)

Severity = Literal["critical", "high", "medium", "low"]
Category = Literal["anomaly", "trend", "benchmark", "correlation", "opportunity"]

SEVERITY_ORDER: dict[str, int] = {"critical": 0, "high": 1, "medium": 2, "low": 3}

# Métricas donde "más alto = mejor" (deterioro = caída)
HIGHER_IS_BETTER = {
    "Lead Penetration", "Perfect Orders", "Gross Profit UE", "Pro Adoption",
    "Pro Adoption (Last Week Status)", "% PRO Users Who Breakeven",
    "MLTV Top Verticals Adoption", "Turbo Adoption", "Non-Pro PTC > OP",
    "Restaurants SS > ATC CVR", "Restaurants SST > SS CVR", "Retail SST > SS CVR",
    "% Restaurants Sessions With Optimal Assortment", "Orders",
}
# Métricas donde "más bajo = mejor"
LOWER_IS_BETTER = {"Restaurants Markdowns / GMV"}


@dataclass
class Insight:
    category: Category
    severity: Severity
    title: str
    description: str
    recommendation: str
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _direction_is_bad(metric: str, delta: float) -> bool:
    """True si el cambio es deterioro según la métrica."""
    if metric in LOWER_IS_BETTER:
        return delta > 0
    # Default: todas las demás asumen higher-is-better
    return delta < 0


# ==================================================================
# Detector 1: Anomalías WoW
# ==================================================================
def detect_anomalies(
    repo: DataRepository, threshold_pct: float | None = None
) -> list[Insight]:
    """Detecta zonas con cambio WoW superior al umbral (default 10%)."""
    threshold = threshold_pct if threshold_pct is not None else settings.anomaly_threshold_pct
    df = repo.combined_long.copy()

    # Nos quedamos con L1W (semana previa) y L0W (actual)
    pivot = df.pivot_table(
        index=["COUNTRY", "CITY", "ZONE", "METRIC"],
        columns="WEEK", values="VALUE", aggfunc="first",
    ).reset_index()
    if "L0W" not in pivot.columns or "L1W" not in pivot.columns:
        return []

    pivot["delta"] = pivot["L0W"] - pivot["L1W"]
    # pct change protegido contra división por cero
    pivot["delta_pct"] = pivot["delta"] / pivot["L1W"].replace(0, np.nan)
    pivot = pivot.dropna(subset=["delta_pct", "L0W", "L1W"])
    pivot = pivot[pivot["delta_pct"].abs() >= threshold]

    insights: list[Insight] = []
    for _, r in pivot.iterrows():
        is_bad = _direction_is_bad(r["METRIC"], r["delta"])
        # Severidad: scales con magnitud del cambio
        abs_pct = abs(r["delta_pct"])
        if abs_pct >= 0.30:
            sev: Severity = "critical" if is_bad else "high"
        elif abs_pct >= 0.20:
            sev = "high" if is_bad else "medium"
        else:
            sev = "medium" if is_bad else "low"

        direction = "deterioro" if is_bad else "mejora"
        insights.append(Insight(
            category="anomaly",
            severity=sev,
            title=f"{direction.capitalize()} WoW en {r['METRIC']} — {r['ZONE']} ({r['COUNTRY']})",
            description=(
                f"La zona **{r['ZONE']}** ({r['CITY']}, {r['COUNTRY']}) muestra un "
                f"cambio de {r['delta_pct']:+.1%} en **{r['METRIC']}** entre L1W "
                f"({r['L1W']:.4f}) y L0W ({r['L0W']:.4f})."
            ),
            recommendation=(
                f"Validar con equipo de operaciones de {r['COUNTRY']} si hubo evento "
                f"específico (marketing, clima, capacidad). Monitorear próximas 2 semanas."
                if is_bad else
                f"Documentar buenas prácticas de **{r['ZONE']}** y evaluar replicación "
                "a zonas similares."
            ),
            metadata={
                "zone": r["ZONE"], "country": r["COUNTRY"], "city": r["CITY"],
                "metric": r["METRIC"], "l1w": float(r["L1W"]), "l0w": float(r["L0W"]),
                "delta_pct": float(r["delta_pct"]),
            },
        ))

    insights.sort(key=lambda i: (SEVERITY_ORDER[i.severity], -abs(i.metadata["delta_pct"])))
    return insights


# ==================================================================
# Detector 2: Tendencias preocupantes
# ==================================================================
def detect_trends(
    repo: DataRepository, min_weeks: int | None = None
) -> list[Insight]:
    """Detecta métricas en deterioro consistente durante N+ semanas seguidas."""
    min_weeks = min_weeks if min_weeks is not None else settings.trend_min_weeks
    insights: list[Insight] = []

    df = repo.combined_long.dropna(subset=["VALUE"])

    # Iteramos zona-métrica, chequeamos monotonía en las últimas 4 semanas
    window_weeks = ["L3W", "L2W", "L1W", "L0W"]
    pivot = df.pivot_table(
        index=["COUNTRY", "CITY", "ZONE", "METRIC"],
        columns="WEEK", values="VALUE", aggfunc="first",
    )
    pivot = pivot[[c for c in window_weeks if c in pivot.columns]].dropna()

    for (country, city, zone, metric), row in pivot.iterrows():
        values = row.values
        if len(values) < min_weeks:
            continue
        diffs = np.diff(values)
        # Todas las diferencias mismo signo
        if np.all(diffs < 0):
            direction, delta = "descendente", values[-1] - values[0]
        elif np.all(diffs > 0):
            direction, delta = "ascendente", values[-1] - values[0]
        else:
            continue

        is_bad = _direction_is_bad(metric, delta)
        if not is_bad:
            continue  # Solo reportamos deterioros; las mejoras van a "opportunities"

        pct_total = delta / values[0] if values[0] != 0 else 0
        sev: Severity = "high" if abs(pct_total) >= 0.15 else "medium"

        insights.append(Insight(
            category="trend",
            severity=sev,
            title=f"Tendencia {direction} en {metric} — {zone} ({country})",
            description=(
                f"**{metric}** en {zone} ha caído {len(values)} semanas consecutivas "
                f"({values[0]:.4f} → {values[-1]:.4f}, Δ={pct_total:+.1%})."
                if is_bad else
                f"**{metric}** en {zone} viene subiendo {len(values)} semanas consecutivas."
            ),
            recommendation=(
                "Priorizar esta zona-métrica en la revisión operacional. "
                "Cruzar con otras métricas para identificar causa raíz."
            ),
            metadata={
                "zone": zone, "country": country, "city": city, "metric": metric,
                "values": [float(v) for v in values],
                "delta_pct": float(pct_total),
            },
        ))

    insights.sort(key=lambda i: (SEVERITY_ORDER[i.severity],
                                 -abs(i.metadata.get("delta_pct", 0))))
    return insights


# ==================================================================
# Detector 3: Benchmarking (zonas similares con performance divergente)
# ==================================================================
def detect_benchmarks(
    repo: DataRepository, z_threshold: float = 1.5
) -> list[Insight]:
    """Identifica zonas con performance muy por debajo de su peer group.

    Peer = mismo (COUNTRY, ZONE_TYPE). Calculamos z-score dentro del peer
    group para cada métrica en L0W. |z| >= z_threshold ⇒ outlier.
    """
    insights: list[Insight] = []
    m = repo.metrics_long
    m = m[m["WEEK"] == "L0W"].dropna(subset=["VALUE", "ZONE_TYPE"])

    grouped = m.groupby(["COUNTRY", "ZONE_TYPE", "METRIC"])
    for (country, ztype, metric), g in grouped:
        if len(g) < 5:  # peer group muy chico
            continue
        mean, std = g["VALUE"].mean(), g["VALUE"].std()
        if not std or std == 0:
            continue
        g = g.assign(z=(g["VALUE"] - mean) / std)
        # Underperformers
        under = g[g["z"] <= -z_threshold].copy()
        for _, r in under.iterrows():
            # Solo si el "bajo" es malo para la métrica
            if not _direction_is_bad(metric, -1):
                continue
            sev: Severity = "high" if r["z"] <= -2 else "medium"
            insights.append(Insight(
                category="benchmark",
                severity=sev,
                title=f"{r['ZONE']} ({country}) por debajo de peers en {metric}",
                description=(
                    f"Entre zonas {ztype} de {country}, **{r['ZONE']}** tiene "
                    f"{metric}={r['VALUE']:.4f}, mientras el peer group promedia "
                    f"{mean:.4f} (z-score={r['z']:+.2f}, n={len(g)} zonas)."
                ),
                recommendation=(
                    f"Revisar qué están haciendo distinto las zonas {ztype} top "
                    f"de {country} en {metric} y definir plan de acción específico."
                ),
                metadata={
                    "zone": r["ZONE"], "country": country, "zone_type": ztype,
                    "metric": metric, "value": float(r["VALUE"]),
                    "peer_mean": float(mean), "z_score": float(r["z"]),
                    "peer_count": int(len(g)),
                },
            ))

    insights.sort(key=lambda i: (SEVERITY_ORDER[i.severity],
                                 i.metadata.get("z_score", 0)))
    return insights


# ==================================================================
# Detector 4: Correlaciones entre métricas
# ==================================================================
def detect_correlations(
    repo: DataRepository, threshold: float | None = None
) -> list[Insight]:
    """Correlaciones fuertes entre pares de métricas a nivel zona (L0W)."""
    threshold = threshold if threshold is not None else settings.correlation_threshold
    pivot = (
        repo.combined_long[repo.combined_long["WEEK"] == "L0W"]
        .pivot_table(index="ZONE", columns="METRIC", values="VALUE", aggfunc="first")
    )

    # Descartamos columnas con menos de 50 valores no nulos
    valid = [c for c in pivot.columns if pivot[c].notna().sum() >= 50]
    corr = pivot[valid].corr()

    insights: list[Insight] = []
    seen = set()
    for a in corr.columns:
        for b in corr.columns:
            if a == b or (b, a) in seen:
                continue
            seen.add((a, b))
            r = corr.loc[a, b]
            if pd.isna(r) or abs(r) < threshold:
                continue
            sign = "positiva" if r > 0 else "negativa"
            sev: Severity = "medium" if abs(r) < 0.8 else "high"
            insights.append(Insight(
                category="correlation",
                severity=sev,
                title=f"Correlación {sign} {abs(r):.2f}: {a} ↔ {b}",
                description=(
                    f"Entre zonas, **{a}** y **{b}** muestran correlación {sign} "
                    f"de r={r:+.2f} en L0W. "
                    + ("Sugiere movimientos conjuntos." if r > 0 else
                       "Sugiere relación inversa.")
                ),
                recommendation=(
                    "Validar con el equipo si la relación tiene sentido de negocio. "
                    "Si se confirma, palancas sobre una métrica podrían afectar la otra. "
                    "IMPORTANTE: correlación ≠ causalidad."
                ),
                metadata={"metric_a": a, "metric_b": b, "pearson_r": float(r)},
            ))

    insights.sort(key=lambda i: -abs(i.metadata["pearson_r"]))
    return insights


# ==================================================================
# Detector 5: Oportunidades (alta prioridad + underperformance)
# ==================================================================
def detect_opportunities(repo: DataRepository) -> list[Insight]:
    """Zonas `High Priority` con baja performance en métricas clave.

    Estas son oportunidades naturales porque el esfuerzo está justificado
    por la priorización estratégica.
    """
    key_metrics = ["Perfect Orders", "Lead Penetration", "Gross Profit UE"]
    insights: list[Insight] = []

    m = repo.metrics_long
    m = m[(m["WEEK"] == "L0W") &
          (m["ZONE_PRIORITIZATION"] == "High Priority")].dropna(subset=["VALUE"])

    for metric in key_metrics:
        sub = m[m["METRIC"] == metric]
        if sub.empty:
            continue
        # Zonas por debajo del percentil 25 del peer group "High Priority"
        p25 = sub["VALUE"].quantile(0.25)
        low = sub[sub["VALUE"] <= p25].sort_values("VALUE")

        for _, r in low.head(15).iterrows():
            insights.append(Insight(
                category="opportunity",
                severity="high",
                title=f"Oportunidad: {r['ZONE']} ({r['COUNTRY']}) — low {metric}",
                description=(
                    f"Zona **High Priority** con **{metric}={r['VALUE']:.4f}**, "
                    f"en el percentil 25 inferior del segmento (umbral={p25:.4f}). "
                    "Impacto potencial alto si se cierra el gap."
                ),
                recommendation=(
                    f"Definir iniciativa de mejora específica para {metric} en esta zona. "
                    "Tener presupuesto dedicado justificado por la priorización."
                ),
                metadata={
                    "zone": r["ZONE"], "country": r["COUNTRY"], "metric": metric,
                    "value": float(r["VALUE"]), "p25_threshold": float(p25),
                },
            ))
    return insights


# ==================================================================
# Orquestador: runall
# ==================================================================
def run_all_detectors(repo: DataRepository) -> list[Insight]:
    all_insights: list[Insight] = []
    logger.info("Ejecutando detectores de insights...")
    all_insights.extend(detect_anomalies(repo))
    logger.info(" -> anomalies: %d", len(all_insights))
    prev = len(all_insights)
    all_insights.extend(detect_trends(repo))
    logger.info(" -> trends: +%d", len(all_insights) - prev); prev = len(all_insights)
    all_insights.extend(detect_benchmarks(repo))
    logger.info(" -> benchmarks: +%d", len(all_insights) - prev); prev = len(all_insights)
    all_insights.extend(detect_correlations(repo))
    logger.info(" -> correlations: +%d", len(all_insights) - prev); prev = len(all_insights)
    all_insights.extend(detect_opportunities(repo))
    logger.info(" -> opportunities: +%d", len(all_insights) - prev)
    return all_insights
