"""Configuración central del proyecto.

Carga variables desde .env y expone objetos tipados para el resto del
código. Evita que los módulos lean os.environ directamente.
"""

from __future__ import annotations

import logging
import os
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv

# Resuelve la raíz del repo sin depender del cwd
ROOT_DIR = Path(__file__).resolve().parent.parent
load_dotenv(ROOT_DIR / ".env")


@dataclass(frozen=True)
class Settings:
    """Configuración inmutable del sistema.

    Se construye una única vez en import-time (ver `settings` abajo).
    """

    # --- OpenAI ---
    openai_api_key: str = field(default_factory=lambda: os.getenv("OPENAI_API_KEY", ""))
    openai_model: str = field(default_factory=lambda: os.getenv("OPENAI_MODEL", "gpt-4o-mini"))
    openai_temperature: float = field(
        default_factory=lambda: float(os.getenv("OPENAI_TEMPERATURE", "0.2"))
    )

    # --- Datos ---
    data_file: Path = field(
        default_factory=lambda: ROOT_DIR / os.getenv("DATA_FILE", "data/raw/rappi_data.xlsx")
    )

    # --- Logging ---
    log_level: str = field(default_factory=lambda: os.getenv("LOG_LEVEL", "INFO").upper())

    # --- Umbrales de insights ---
    anomaly_threshold_pct: float = field(
        default_factory=lambda: float(os.getenv("ANOMALY_THRESHOLD_PCT", "0.10"))
    )
    trend_min_weeks: int = field(default_factory=lambda: int(os.getenv("TREND_MIN_WEEKS", "3")))
    correlation_threshold: float = field(
        default_factory=lambda: float(os.getenv("CORRELATION_THRESHOLD", "0.6"))
    )

    # --- Constantes del dominio ---
    week_cols: tuple[str, ...] = (
        "L8W", "L7W", "L6W", "L5W", "L4W", "L3W", "L2W", "L1W", "L0W",
    )
    """Orden temporal: L8W (más antigua) → L0W (semana actual).

    Nota: en el Excel original las columnas de métricas tienen sufijo `_ROLL`,
    pero el loader lo normaliza a estos nombres.
    """

    @property
    def has_api_key(self) -> bool:
        return bool(self.openai_api_key and self.openai_api_key.startswith("sk-"))


def _setup_logging(level: str) -> None:
    logging.basicConfig(
        level=level,
        format="%(asctime)s | %(levelname)-7s | %(name)s | %(message)s",
        datefmt="%H:%M:%S",
    )


settings = Settings()
_setup_logging(settings.log_level)
