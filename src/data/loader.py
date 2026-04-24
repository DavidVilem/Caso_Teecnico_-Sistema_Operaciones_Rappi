"""Carga y normalización de los datasets Rappi.

Esta capa aísla al resto del proyecto de la estructura física del Excel.
Decisiones:
  * Se normaliza **ancho → largo**: una fila por (zona, métrica, semana).
    Esto hace trivial hacer groupby y cálculos de tendencia.
  * Se unifican las columnas de semanas: tanto `L0W_ROLL` (input_metrics)
    como `L0W` (orders) quedan como `L0W`.
  * Todo queda en memoria (~12k filas) → cacheable con Streamlit.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from functools import cached_property
from pathlib import Path

import pandas as pd

from src.config import settings

logger = logging.getLogger(__name__)

WEEK_COLS_LONG = list(settings.week_cols)  # ['L8W', ..., 'L0W']


# -------------------------------------------------------------------
# Funciones puras
# -------------------------------------------------------------------
def _strip_roll_suffix(df: pd.DataFrame) -> pd.DataFrame:
    """Elimina el sufijo `_ROLL` de las columnas de semanas (L0W_ROLL → L0W)."""
    return df.rename(columns={c: c.replace("_ROLL", "") for c in df.columns})


def _to_long(df_wide: pd.DataFrame, id_cols: list[str]) -> pd.DataFrame:
    """Pivotea 9 columnas de semanas a formato largo con columna `WEEK` y `VALUE`.

    Args:
        df_wide: DataFrame con columnas L8W..L0W.
        id_cols: Columnas que identifican la fila (country, zone, metric, ...).

    Returns:
        DataFrame largo con una fila por combinación (id_cols × semana).
        La columna `WEEK_IDX` es un entero 0..8 (0 = hace 8 semanas, 8 = actual).
    """
    long_df = df_wide.melt(
        id_vars=id_cols,
        value_vars=WEEK_COLS_LONG,
        var_name="WEEK",
        value_name="VALUE",
    )
    # Índice numérico útil para ordenar y hacer regresiones
    week_to_idx = {w: i for i, w in enumerate(WEEK_COLS_LONG)}
    long_df["WEEK_IDX"] = long_df["WEEK"].map(week_to_idx).astype(int)
    return long_df


# -------------------------------------------------------------------
# Repositorio
# -------------------------------------------------------------------
@dataclass
class DataRepository:
    """Vistas de los datos en distintos formatos.

    Atributos lazy-evaluados vía @cached_property. Crear la instancia NO
    hace trabajo; cada vista se materializa al pedirse la primera vez.
    """

    metrics_wide: pd.DataFrame
    orders_wide: pd.DataFrame

    # --- Fábricas ---
    @classmethod
    def from_excel(cls, path: str | Path) -> "DataRepository":
        """Carga el `.xlsx` original con las dos hojas crudas."""
        path = Path(path)
        if not path.exists():
            raise FileNotFoundError(
                f"No se encontró el archivo de datos en {path}. "
                "Colócalo ahí o ajusta DATA_FILE en .env."
            )
        logger.info("Cargando datos desde %s", path)

        metrics = pd.read_excel(path, sheet_name="RAW_INPUT_METRICS")
        orders = pd.read_excel(path, sheet_name="RAW_ORDERS")

        metrics = _strip_roll_suffix(metrics)

        # Aseguremos dtypes previsibles (pyarrow a veces devuelve StringArray)
        for c in ("COUNTRY", "CITY", "ZONE", "ZONE_TYPE", "ZONE_PRIORITIZATION", "METRIC"):
            if c in metrics.columns:
                metrics[c] = metrics[c].astype(str)
        for c in ("COUNTRY", "CITY", "ZONE", "METRIC"):
            orders[c] = orders[c].astype(str)

        logger.info(
            "Cargados: %d filas métricas, %d filas órdenes, %d zonas únicas",
            len(metrics), len(orders), metrics["ZONE"].nunique(),
        )
        return cls(metrics_wide=metrics, orders_wide=orders)

    # --- Vistas ---
    @cached_property
    def metrics_long(self) -> pd.DataFrame:
        """Métricas en formato largo. Columnas:
        COUNTRY, CITY, ZONE, ZONE_TYPE, ZONE_PRIORITIZATION, METRIC, WEEK, WEEK_IDX, VALUE.
        """
        id_cols = ["COUNTRY", "CITY", "ZONE", "ZONE_TYPE", "ZONE_PRIORITIZATION", "METRIC"]
        return _to_long(self.metrics_wide, id_cols)

    @cached_property
    def orders_long(self) -> pd.DataFrame:
        """Órdenes en formato largo. Columnas:
        COUNTRY, CITY, ZONE, METRIC='Orders', WEEK, WEEK_IDX, VALUE."""
        return _to_long(self.orders_wide, ["COUNTRY", "CITY", "ZONE", "METRIC"])

    @cached_property
    def combined_long(self) -> pd.DataFrame:
        """Unión de métricas + órdenes en formato largo.

        Útil cuando queremos tratar "Orders" como una métrica más. Las filas
        de orders heredan NaN en ZONE_TYPE/ZONE_PRIORITIZATION (no aplica).
        """
        orders_enriched = self.orders_long.copy()
        orders_enriched["ZONE_TYPE"] = pd.NA
        orders_enriched["ZONE_PRIORITIZATION"] = pd.NA
        orders_enriched = orders_enriched[self.metrics_long.columns]
        return pd.concat([self.metrics_long, orders_enriched], ignore_index=True)

    # --- Catálogos ---
    @cached_property
    def countries(self) -> list[str]:
        return sorted(self.metrics_wide["COUNTRY"].dropna().unique().tolist())

    @cached_property
    def metric_names(self) -> list[str]:
        names = set(self.metrics_wide["METRIC"].unique()) | {"Orders"}
        return sorted(names)

    @cached_property
    def zone_types(self) -> list[str]:
        return sorted(self.metrics_wide["ZONE_TYPE"].dropna().unique().tolist())

    @cached_property
    def prioritizations(self) -> list[str]:
        return sorted(self.metrics_wide["ZONE_PRIORITIZATION"].dropna().unique().tolist())

    def list_zones(self, country: str | None = None, city: str | None = None) -> list[str]:
        df = self.metrics_wide
        if country:
            df = df[df["COUNTRY"] == country]
        if city:
            df = df[df["CITY"] == city]
        return sorted(df["ZONE"].unique().tolist())


# -------------------------------------------------------------------
# Conveniencia
# -------------------------------------------------------------------
def load_data(path: str | Path | None = None) -> DataRepository:
    """Carga el repositorio por defecto (ruta en .env)."""
    return DataRepository.from_excel(path or settings.data_file)
