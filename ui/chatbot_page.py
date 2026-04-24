"""Página Streamlit del chatbot conversacional."""

from __future__ import annotations

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from app import get_repo
from src.bot import RappiAgent
from src.config import settings
from src.viz import line_chart

st.title("Chatbot Rappi Insights")
st.caption("Pregúntame lo que necesites sobre las métricas operacionales por zona.")

# -------------------------------------------------------------------
# Inicialización
if not settings.has_api_key:
    st.error(
        "🔑 Falta configurar `OPENAI_API_KEY` en `.env`. "
        "Copia `.env.example`, añade tu clave y relanza `streamlit run app.py`."
    )
    st.stop()

repo = get_repo()

if "agent" not in st.session_state:
    st.session_state.agent = RappiAgent(repo=repo)
if "messages" not in st.session_state:
    st.session_state.messages = []  # lista de {"role", "content"}

# -------------------------------------------------------------------
# Sidebar: controles
with st.sidebar:
    st.markdown("### ⚙️ Controles")
    if st.button("🔄 Nueva conversación", use_container_width=True):
        st.session_state.agent.reset()
        st.session_state.messages = []
        st.rerun()

    with st.expander("🛠️ Debug (último turno)", expanded=False):
        trace = getattr(st.session_state.agent, "last_trace", [])
        if not trace:
            st.caption("Aún no hay trazas.")
        for step in trace:
            st.markdown(f"**🔧 `{step['tool']}`**")
            st.json(step["arguments"])
            st.code(step["result_preview"], language="json")

# -------------------------------------------------------------------
# Sugerencias proactivas (solo al inicio)
if not st.session_state.messages:
    st.info("💡 Sugerencias para empezar — haz click en cualquiera:")
    cols = st.columns(2)
    for i, sug in enumerate(st.session_state.agent.proactive_suggestions()):
        if cols[i % 2].button(sug, key=f"sug_{i}", use_container_width=True):
            st.session_state.messages.append({"role": "user", "content": sug})
            with st.spinner("Analizando datos..."):
                reply = st.session_state.agent.chat(sug)
            st.session_state.messages.append({"role": "assistant", "content": reply})
            st.rerun()

# -------------------------------------------------------------------
# Renderizar historial
for m in st.session_state.messages:
    with st.chat_message(m["role"]):
        st.markdown(m["content"])
        # Si el mensaje del asistente tiene una figura asociada, mostrarla
        if m.get("figure") is not None:
            st.plotly_chart(m["figure"], use_container_width=True)


# -------------------------------------------------------------------
# Input del usuario
def _extract_chart_from_trace(trace: list[dict]) -> go.Figure | None:
    """Si la última tool usada fue `get_time_series`, graficamos."""
    if not trace:
        return None
    last = trace[-1]
    # Parseamos el preview (es un str de JSON truncado); para robustez,
    # recorremos el trace buscando get_time_series con datos válidos
    import json
    for step in reversed(trace):
        if step["tool"] != "get_time_series":
            continue
        try:
            data = json.loads(step["result_preview"])
        except Exception:
            continue
        if "values" not in data or not data.get("values"):
            continue
        df = pd.DataFrame({
            "Semana": data["weeks_included"],
            "Valor": data["values"],
        })
        scope = data.get("scope", {})
        scope_label = (scope.get("zone") or scope.get("city")
                       or scope.get("country") or "Agregado")
        return line_chart(
            df, x="Semana", y="Valor",
            title=f"{data['metric']} — {scope_label}",
        )
    return None


prompt = st.chat_input("Escribe tu pregunta...")
if prompt:
    st.session_state.messages.append({"role": "user", "content": prompt})
    with st.chat_message("user"):
        st.markdown(prompt)

    with st.chat_message("assistant"):
        with st.spinner("Analizando datos..."):
            reply = st.session_state.agent.chat(prompt)
            fig = _extract_chart_from_trace(st.session_state.agent.last_trace)
        st.markdown(reply)
        if fig is not None:
            st.plotly_chart(fig, use_container_width=True)

    st.session_state.messages.append({
        "role": "assistant", "content": reply, "figure": fig,
    })
