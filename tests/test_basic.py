"""Tests básicos — se pueden ejecutar sin API key de OpenAI.

    pytest tests/ -v
"""

from __future__ import annotations

import sys
from pathlib import Path

import pandas as pd
import pytest

# Permitir imports relativos al root del repo
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.data import DataRepository
from src.bot.tools import (
    aggregate_metric,
    analyze_growth,
    compare_segments,
    correlate_metrics,
    filter_zones,
    get_time_series,
    list_metrics,
    multivariable_query,
)
from src.insights.engine import InsightsEngine
from src.insights.detectors import (
    detect_anomalies, detect_trends, detect_benchmarks, detect_correlations,
    detect_opportunities,
)
from src.insights.report import render_markdown, render_html


# -------------------------------------------------------------------
# Fixture: dataset sintético pequeño, no requiere archivo real
# -------------------------------------------------------------------
@pytest.fixture(scope="module")
def repo() -> DataRepository:
    """Construye un DataRepository con datos sintéticos."""
    metrics_rows = []
    for country, city, zone, ztype, prio in [
        ("CO", "Bogota",   "Chapinero",       "Wealthy",     "High Priority"),
        ("CO", "Bogota",   "Usaquen",         "Wealthy",     "Prioritized"),
        ("CO", "Medellin", "Poblado",         "Wealthy",     "High Priority"),
        ("CO", "Medellin", "Las_Estrellas",   "Non Wealthy", "Not Prioritized"),
        ("MX", "CDMX",     "Polanco",         "Wealthy",     "High Priority"),
        ("MX", "CDMX",     "Iztapalapa",      "Non Wealthy", "Not Prioritized"),
        ("PE", "Lima",     "Miraflores",      "Wealthy",     "Prioritized"),
        ("PE", "Lima",     "San_isidro",      "Wealthy",     "High Priority"),
        ("AR", "BsAs",     "Palermo",         "Wealthy",     "High Priority"),
        ("BR", "SaoPaulo", "Vila_Madalena",   "Wealthy",     "Prioritized"),
    ]:
        for metric, base_val in [("Lead Penetration", 0.5),
                                 ("Perfect Orders", 0.85),
                                 ("Gross Profit UE", 2.5)]:
            # Generamos valores tendencia: la primera zona tiene caída
            noise = [-0.02 if i == 0 and zone == "Chapinero" else 0.0
                     for i in range(9)]
            values = [base_val + 0.02 * i + noise[i] for i in range(9)]
            # Forzamos una anomalía WoW en "Polanco" Perfect Orders: -15%
            if zone == "Polanco" and metric == "Perfect Orders":
                values[-1] = values[-2] * 0.85
            # Forzamos tendencia descendente en "Iztapalapa" Lead Penetration
            if zone == "Iztapalapa" and metric == "Lead Penetration":
                values = [0.6 - 0.03 * i for i in range(9)]

            row = {
                "COUNTRY": country, "CITY": city, "ZONE": zone,
                "ZONE_TYPE": ztype, "ZONE_PRIORITIZATION": prio,
                "METRIC": metric,
                **{f"L{8-i}W": v for i, v in enumerate(values)},
            }
            metrics_rows.append(row)

    orders_rows = []
    for country, city, zone, _ztype, _prio in [
        ("CO", "Bogota",   "Chapinero", "Wealthy", "High Priority"),
        ("MX", "CDMX",     "Polanco",   "Wealthy", "High Priority"),
        ("PE", "Lima",     "Miraflores", "Wealthy", "Prioritized"),
    ]:
        row = {"COUNTRY": country, "CITY": city, "ZONE": zone, "METRIC": "Orders"}
        values = [10000 + 200 * i for i in range(9)]
        row.update({f"L{8-i}W": v for i, v in enumerate(values)})
        orders_rows.append(row)

    return DataRepository(
        metrics_wide=pd.DataFrame(metrics_rows),
        orders_wide=pd.DataFrame(orders_rows),
    )


# ===================================================================
# DataRepository
# ===================================================================
class TestRepository:
    def test_countries(self, repo):
        assert set(repo.countries) >= {"CO", "MX", "PE"}

    def test_metrics_list(self, repo):
        assert "Orders" in repo.metric_names
        assert "Lead Penetration" in repo.metric_names

    def test_long_format_shape(self, repo):
        # 10 zonas × 3 métricas × 9 semanas = 270
        assert len(repo.metrics_long) == 10 * 3 * 9

    def test_combined_includes_orders(self, repo):
        orders_in_combined = repo.combined_long[repo.combined_long["METRIC"] == "Orders"]
        assert len(orders_in_combined) == 3 * 9  # 3 zonas × 9 semanas


# ===================================================================
# Tools
# ===================================================================
class TestTools:
    def test_list_metrics(self, repo):
        res = list_metrics(repo)
        assert "Lead Penetration" in res["metrics"]

    def test_filter_zones_top5(self, repo):
        res = filter_zones(repo, metric="Lead Penetration", top_n=3)
        assert len(res["rows"]) == 3
        # Descendente por default
        vals = [r["VALUE"] for r in res["rows"]]
        assert vals == sorted(vals, reverse=True)

    def test_filter_zones_country_filter(self, repo):
        res = filter_zones(repo, metric="Lead Penetration", country="CO", top_n=10)
        for row in res["rows"]:
            assert row["COUNTRY"] == "CO"

    def test_compare_segments(self, repo):
        res = compare_segments(repo, metric="Perfect Orders", segment_by="ZONE_TYPE")
        segs = {s["ZONE_TYPE"]: s for s in res["segments"]}
        assert "Wealthy" in segs and "Non Wealthy" in segs

    def test_time_series(self, repo):
        res = get_time_series(repo, metric="Lead Penetration", zone="Chapinero",
                              weeks_back=8)
        assert len(res["values"]) == 8
        assert res["delta_pct_first_to_last"] is not None

    def test_aggregate_metric(self, repo):
        res = aggregate_metric(repo, metric="Gross Profit UE", group_by="COUNTRY")
        assert len(res["groups"]) == len(repo.countries)

    def test_multivariable(self, repo):
        res = multivariable_query(repo, conditions=[
            {"metric": "Lead Penetration", "operator": "gt", "percentile": 50},
            {"metric": "Perfect Orders",   "operator": "gt", "percentile": 50},
        ])
        assert res["matches"] >= 0
        assert "conditions_applied" in res

    def test_analyze_growth(self, repo):
        res = analyze_growth(repo, metric="Orders", weeks=5, top_n=3)
        assert "top" in res
        assert len(res["top"]) <= 3

    def test_correlate(self, repo):
        res = correlate_metrics(repo, metric_a="Lead Penetration",
                                metric_b="Perfect Orders")
        assert "pearson_r" in res
        assert -1 <= res["pearson_r"] <= 1

    def test_fuzzy_metric_resolution(self, repo):
        # minúsculas + espacios ⇒ debe resolver
        res = filter_zones(repo, metric="lead penetration", top_n=2)
        assert res["metric"] == "Lead Penetration"

    def test_invalid_metric_raises(self, repo):
        import pytest as _p
        with _p.raises(ValueError):
            filter_zones(repo, metric="NoExisto", top_n=2)


# ===================================================================
# Detectores
# ===================================================================
class TestDetectors:
    def test_anomalies_finds_polanco(self, repo):
        results = detect_anomalies(repo, threshold_pct=0.10)
        zones = {i.metadata["zone"] for i in results}
        assert "Polanco" in zones

    def test_trends_finds_iztapalapa(self, repo):
        results = detect_trends(repo, min_weeks=3)
        zones = {i.metadata["zone"] for i in results}
        assert "Iztapalapa" in zones

    def test_benchmarks_runs(self, repo):
        # Con dataset chico puede retornar vacío; solo chequeamos que no crashea
        results = detect_benchmarks(repo, z_threshold=1.0)
        assert isinstance(results, list)

    def test_correlations_runs(self, repo):
        results = detect_correlations(repo, threshold=0.3)
        assert isinstance(results, list)

    def test_opportunities_runs(self, repo):
        results = detect_opportunities(repo)
        assert isinstance(results, list)


# ===================================================================
# Engine + Reportes
# ===================================================================
class TestEngine:
    def test_engine_run(self, repo):
        engine = InsightsEngine(repo=repo)
        report = engine.run(top_k=3)
        assert report.total_insights >= 0
        assert len(report.top_findings) <= 3

    def test_markdown_render(self, repo):
        engine = InsightsEngine(repo=repo)
        report = engine.run(top_k=3)
        md = render_markdown(report)
        assert "# 📊 Reporte Ejecutivo" in md
        assert "Resumen ejecutivo" in md

    def test_html_render(self, repo):
        engine = InsightsEngine(repo=repo)
        report = engine.run(top_k=3)
        html = render_html(report)
        assert "<!DOCTYPE html>" in html
        assert "Rappi Operations" in html
