"""Motor de insights: ejecuta detectores y arma ranking ejecutivo."""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import datetime

from src.data import DataRepository
from src.insights.detectors import Insight, SEVERITY_ORDER, run_all_detectors

logger = logging.getLogger(__name__)


@dataclass
class InsightsReport:
    generated_at: datetime
    total_insights: int
    by_category: dict[str, int]
    top_findings: list[Insight]
    all_insights: list[Insight]

    def to_dict(self) -> dict:
        return {
            "generated_at": self.generated_at.isoformat(),
            "total_insights": self.total_insights,
            "by_category": self.by_category,
            "top_findings": [i.to_dict() for i in self.top_findings],
            "all_insights": [i.to_dict() for i in self.all_insights],
        }


@dataclass
class InsightsEngine:
    repo: DataRepository

    def run(self, top_k: int = 5) -> InsightsReport:
        """Ejecuta todos los detectores y ranquea.

        Ranking para top_findings:
          1. Severity (critical > high > medium > low)
          2. Categorías 'anomaly' y 'opportunity' pesan más (accionables)
          3. Dentro del mismo bucket, preservamos orden del detector
        """
        all_insights = run_all_detectors(self.repo)

        category_boost = {"anomaly": 0, "opportunity": 0, "trend": 1,
                          "benchmark": 2, "correlation": 3}

        def rank_key(i: Insight) -> tuple:
            return (SEVERITY_ORDER[i.severity], category_boost.get(i.category, 4))

        ranked = sorted(all_insights, key=rank_key)
        top_findings = ranked[:top_k]

        by_cat: dict[str, int] = {}
        for i in all_insights:
            by_cat[i.category] = by_cat.get(i.category, 0) + 1

        logger.info("Reporte: %d insights totales. Categorías: %s",
                    len(all_insights), by_cat)

        return InsightsReport(
            generated_at=datetime.now(),
            total_insights=len(all_insights),
            by_category=by_cat,
            top_findings=top_findings,
            all_insights=ranked,
        )
