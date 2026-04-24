"""Rappi Insights System — Streamlit app.

Uso:
    streamlit run app.py

Estructura multi-página: este archivo es el home. Los otros se auto-descubren
en la carpeta `ui/` y se enrutan vía `st.Page`.
"""

from __future__ import annotations

import streamlit as st

from src.config import settings
from src.data import load_data

# -------------------------------------------------------------------
st.set_page_config(
    page_title=" Rappi Insights",
    page_icon=" 📈",
    layout="wide",
    initial_sidebar_state="expanded",
)


@st.cache_resource(show_spinner="Cargando datos...")
def get_repo():
    """Cache global del DataRepository (se recarga solo si cambia el archivo)."""
    return load_data()


# -------------------------------------------------------------------
# Sidebar: info del sistema
with st.sidebar:
    st.markdown("###Rappi Insights")
    st.caption("Sistema de Análisis Inteligente para Operaciones")
    st.divider()
    if settings.has_api_key:
        st.success("✅ API Key OpenAI configurada")
    else:
        st.error("⚠️ Falta OPENAI_API_KEY en .env")
    st.caption(f"**Modelo:** `{settings.openai_model}`")
    st.caption(f"**Dataset:** `{settings.data_file.name}`")


# -------------------------------------------------------------------
# Página principal (home)
def home():
    st.title("Rappi Insights System")
    st.markdown(
        "Bienvenido al sistema de análisis inteligente para operaciones Rappi. "
        "Elige una herramienta en la barra lateral"
    )

    try:
        repo = get_repo()
    except FileNotFoundError as e:
        st.error(str(e))
        st.info(
            "Coloca el archivo Excel en `data/raw/rappi_data.xlsx` "
            "(o actualiza la variable `DATA_FILE` en `.env`)."
        )
        st.stop()

    # KPIs del dataset
    col1, col2, col3, col4 = st.columns(4)
    col1.metric("Países", len(repo.countries))
    col2.metric("Zonas", repo.metrics_wide["ZONE"].nunique())
    col3.metric("Métricas", len(repo.metric_names))
    col4.metric("Semanas", len(settings.week_cols))

    st.divider()

    c1, c2 = st.columns(2)
    with c1:
        st.markdown("### 💬 [Chatbot conversacional](./Chatbot)")
        st.markdown(
            "Haz preguntas en **lenguaje natural** sobre métricas, zonas, "
            "tendencias y correlaciones. El bot usa function-calling para "
            "responder con datos reales — no inventa números."
        )
        st.caption("Ejemplos:\n"
                   "- *Top 5 zonas con mayor Lead Penetration*\n"
                   "- *Compara Perfect Orders entre Wealthy y Non Wealthy en MX*\n"
                   "- *Zonas que más crecen en órdenes últimas 5 semanas*")

    with c2:
        st.markdown("### 📊 [Reporte ejecutivo automático](./Reporte_Ejecutivo)")
        st.markdown(
            "Genera un reporte con los **hallazgos más relevantes** detectados "
            "automáticamente: anomalías WoW, tendencias preocupantes, "
            "benchmarks desviados, correlaciones y oportunidades. "
            "Exportable a Markdown/HTML."
        )

    st.divider()
    with st.expander("📁 Datos cargados (vista previa)"):
        st.dataframe(repo.metrics_wide.head(20), use_container_width=True)


# -------------------------------------------------------------------
# Routing multi-página
home_page = st.Page(home, title="Home", icon="🏠", default=True)
chatbot_page = st.Page("ui/chatbot_page.py", title="Chatbot", icon="💬")
insights_page = st.Page("ui/insights_page.py", title="Reporte Ejecutivo", icon="📊")

nav = st.navigation({
    "Inicio": [home_page],
    "Herramientas": [chatbot_page, insights_page],
})
nav.run()
