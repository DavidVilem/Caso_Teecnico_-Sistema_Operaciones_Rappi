"""Página Streamlit del reporte ejecutivo de insights automáticos."""

from __future__ import annotations

from datetime import datetime

import streamlit as st

from app import get_repo
from src.insights import InsightsEngine, render_html, render_markdown

st.title("📊 Reporte Ejecutivo Automático")
st.caption(
    "Insights detectados automáticamente: anomalías, tendencias, benchmarks, "
    "correlaciones y oportunidades."
)

repo = get_repo()

# Controles
with st.sidebar:
    st.markdown("### ⚙️ Parámetros")
    top_k = st.slider("Top hallazgos a destacar", 3, 15, 5)
    st.caption("Los umbrales detallados se ajustan en `.env`:\n"
               "- `ANOMALY_THRESHOLD_PCT`\n"
               "- `TREND_MIN_WEEKS`\n"
               "- `CORRELATION_THRESHOLD`")
    st.divider()

# Generación del reporte
if st.button("🔄 Regenerar reporte", type="primary", use_container_width=True):
    st.cache_data.clear()


@st.cache_data(show_spinner="Ejecutando detectores...")
def run_report(top_k: int):
    engine = InsightsEngine(repo=repo)
    return engine.run(top_k=top_k)


report = run_report(top_k=top_k)

# -------------------------------------------------------------------
# KPIs
st.markdown("### 🎯 Resumen")
cols = st.columns(len(report.by_category) + 1)
cols[0].metric("📊 Total insights", report.total_insights)
CATEGORY_EMOJI = {
    "anomaly": "⚠️", "trend": "📉", "benchmark": "📊",
    "correlation": "🔗", "opportunity": "🎯",
}
for i, (cat, n) in enumerate(
    sorted(report.by_category.items(), key=lambda x: -x[1]), start=1
):
    cols[i].metric(f"{CATEGORY_EMOJI.get(cat, '•')} {cat.title()}", n)

st.divider()

# -------------------------------------------------------------------
# Top hallazgos
st.markdown("### 🏆 Top hallazgos priorizados")

SEVERITY_STYLE = {
    "critical": ("🔴 CRÍTICO", "#c62828"),
    "high":     ("🟠 ALTO",    "#e65100"),
    "medium":   ("🟡 MEDIO",   "#f9a825"),
    "low":      ("🟢 BAJO",    "#2e7d32"),
}

for i, ins in enumerate(report.top_findings, 1):
    badge, color = SEVERITY_STYLE[ins.severity]
    with st.container(border=True):
        c1, c2 = st.columns([4, 1])
        c1.markdown(f"**{i}. {ins.title}**")
        c2.markdown(f"<span style='color:{color}; font-weight:600'>{badge}</span> "
                    f"`{ins.category}`", unsafe_allow_html=True)
        st.markdown(ins.description)
        st.info(f"💡 **Acción sugerida:** {ins.recommendation}")

st.divider()

# -------------------------------------------------------------------
# Detalle por categoría (tabs)
st.markdown("### 📂 Detalle por categoría")
tabs = st.tabs([f"{CATEGORY_EMOJI[c]} {c.title()} ({n})"
                for c, n in report.by_category.items()])

for tab, (category, _) in zip(tabs, report.by_category.items()):
    with tab:
        cat_insights = [i for i in report.all_insights if i.category == category]
        st.caption(f"{len(cat_insights)} hallazgos en esta categoría")
        for ins in cat_insights[:20]:
            badge, color = SEVERITY_STYLE[ins.severity]
            with st.expander(f"{badge} — {ins.title}"):
                st.markdown(ins.description)
                st.info(f"💡 {ins.recommendation}")
                with st.expander("🧾 metadata"):
                    st.json(ins.metadata)
        if len(cat_insights) > 20:
            st.caption(f"... {len(cat_insights) - 20} insights adicionales omitidos.")

st.divider()

# -------------------------------------------------------------------
# Exportar
st.markdown("### 📥 Exportar reporte")
col1, col2 = st.columns(2)

md_content = render_markdown(report)
col1.download_button(
    "⬇️ Descargar Markdown",
    data=md_content,
    file_name=f"rappi_insights_{datetime.now():%Y%m%d_%H%M}.md",
    mime="text/markdown",
    use_container_width=True,
)

html_content = render_html(report)
col2.download_button(
    "⬇️ Descargar HTML",
    data=html_content,
    file_name=f"rappi_insights_{datetime.now():%Y%m%d_%H%M}.html",
    mime="text/html",
    use_container_width=True,
)

with st.expander("👀 Previsualizar markdown"):
    st.code(md_content[:3000] + ("\n..." if len(md_content) > 3000 else ""),
            language="markdown")
