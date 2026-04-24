"""Wrappers de Plotly con estilo consistente (tema Rappi).

Cada función retorna un `go.Figure` listo para `st.plotly_chart(...)`.
"""

from __future__ import annotations

import pandas as pd
import plotly.express as px
import plotly.graph_objects as go

# Paleta inspirada en Rappi
RAPPI_ORANGE = "#FF4400"
RAPPI_COLORS = ["#FF4400", "#2B6CB0", "#38A169", "#D69E2E", "#805AD5",
                "#DD6B20", "#3182CE", "#319795"]

_DEFAULT_LAYOUT = dict(
    template="simple_white",
    font=dict(family="Inter, system-ui, sans-serif", size=12),
    margin=dict(l=40, r=20, t=50, b=40),
    hovermode="x unified",
    colorway=RAPPI_COLORS,
)


def line_chart(
    df: pd.DataFrame, x: str, y: str, color: str | None = None,
    title: str = "", y_label: str | None = None,
) -> go.Figure:
    """Line chart para series temporales. df debe tener columnas `x`, `y`
    (y opcionalmente `color` para múltiples series).
    """
    fig = px.line(df, x=x, y=y, color=color, markers=True, title=title)
    fig.update_layout(
        **_DEFAULT_LAYOUT,
        yaxis_title=y_label or y,
        xaxis_title=x,
    )
    fig.update_traces(line=dict(width=2))
    return fig


def bar_chart(
    df: pd.DataFrame, x: str, y: str, title: str = "", orientation: str = "v",
    color: str | None = None,
) -> go.Figure:
    fig = px.bar(df, x=x, y=y, color=color, orientation=orientation, title=title,
                 text_auto=".3f")
    fig.update_layout(**_DEFAULT_LAYOUT, showlegend=False)
    fig.update_traces(textposition="outside", marker_color=RAPPI_ORANGE)
    return fig


def comparison_chart(df: pd.DataFrame, group_col: str, value_col: str,
                     title: str = "") -> go.Figure:
    """Box + scatter: compara distribuciones entre grupos."""
    fig = px.box(df, x=group_col, y=value_col, points="all", title=title,
                 color=group_col)
    fig.update_layout(**_DEFAULT_LAYOUT, showlegend=False)
    return fig


def heatmap_correlation(corr_matrix: pd.DataFrame, title: str = "") -> go.Figure:
    """Heatmap para matrices de correlación."""
    fig = go.Figure(
        data=go.Heatmap(
            z=corr_matrix.values,
            x=list(corr_matrix.columns),
            y=list(corr_matrix.index),
            colorscale="RdBu_r",
            zmid=0, zmin=-1, zmax=1,
            text=corr_matrix.round(2).values,
            texttemplate="%{text}",
            colorbar=dict(title="r"),
        )
    )
    fig.update_layout(**_DEFAULT_LAYOUT, title=title, height=500)
    return fig
