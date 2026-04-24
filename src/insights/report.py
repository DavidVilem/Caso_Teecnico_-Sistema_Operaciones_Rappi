"""Renderizado del reporte ejecutivo.

Soportamos:
  * Markdown (copiar-pegar en Notion/Confluence)
  * HTML (para compartir por email / abrir en navegador)
  * PDF opcional vía weasyprint
"""

from __future__ import annotations

import logging
from datetime import datetime

from src.insights.engine import InsightsReport, Insight

logger = logging.getLogger(__name__)


CATEGORY_EMOJI = {
    "anomaly":     "⚠️",
    "trend":       "📉",
    "benchmark":   "📊",
    "correlation": "🔗",
    "opportunity": "🎯",
}
SEVERITY_BADGE = {
    "critical": "🔴 CRÍTICO",
    "high":     "🟠 ALTO",
    "medium":   "🟡 MEDIO",
    "low":      "🟢 BAJO",
}


# ---------- MARKDOWN ----------
def render_markdown(report: InsightsReport) -> str:
    lines = []
    lines.append("# 📊 Reporte Ejecutivo de Insights — Rappi Operations")
    lines.append(f"_Generado: {report.generated_at:%Y-%m-%d %H:%M}_\n")

    # Resumen
    lines.append("## 🎯 Resumen ejecutivo")
    lines.append(
        f"Se detectaron **{report.total_insights} insights** en esta ejecución, "
        "distribuidos así:\n"
    )
    for cat, n in sorted(report.by_category.items(), key=lambda x: -x[1]):
        lines.append(f"- {CATEGORY_EMOJI.get(cat, '•')} **{cat.title()}**: {n}")
    lines.append("")

    # Top findings
    lines.append("## 🏆 Top hallazgos priorizados")
    lines.append("Los siguientes requieren atención ejecutiva inmediata:\n")
    for i, ins in enumerate(report.top_findings, 1):
        lines.append(f"### {i}. {ins.title}")
        lines.append(f"**{SEVERITY_BADGE[ins.severity]}** · categoría: `{ins.category}`\n")
        lines.append(ins.description)
        lines.append(f"\n> 💡 **Acción:** {ins.recommendation}\n")

    # Detalle por categoría
    lines.append("## 📂 Detalle por categoría\n")
    for category in ["anomaly", "trend", "benchmark", "correlation", "opportunity"]:
        in_cat = [i for i in report.all_insights if i.category == category]
        if not in_cat:
            continue
        emoji = CATEGORY_EMOJI[category]
        lines.append(f"### {emoji} {category.title()} ({len(in_cat)})\n")
        lines.append(_category_intro(category))
        for ins in in_cat[:10]:
            lines.append(f"- **{SEVERITY_BADGE[ins.severity]}** — {ins.title}")
            lines.append(f"  - {ins.description}")
            lines.append(f"  - _Acción sugerida_: {ins.recommendation}")
        if len(in_cat) > 10:
            lines.append(f"\n_({len(in_cat) - 10} insights adicionales omitidos por brevedad)_\n")

    lines.append("\n---")
    lines.append("_Reporte generado por Rappi Insights System v1.0 · "
                 "basado en datos L8W..L0W_")
    return "\n".join(lines)


def _category_intro(category: str) -> str:
    return {
        "anomaly":
            "Cambios drásticos week-over-week que superan el umbral configurado.\n",
        "trend":
            "Métricas en deterioro consistente durante múltiples semanas.\n",
        "benchmark":
            "Zonas con performance muy por debajo de su peer group "
            "(mismo país + tipo de zona).\n",
        "correlation":
            "Relaciones estadísticamente relevantes entre pares de métricas. "
            "**No implica causalidad** — validar con equipos de negocio.\n",
        "opportunity":
            "Zonas High Priority con performance en cuartil inferior de su segmento. "
            "Impacto potencial alto por la priorización estratégica.\n",
    }.get(category, "")


# ---------- HTML ----------
# Template con str.Template (evita colisión con llaves de CSS)
from string import Template

_HTML_TEMPLATE = Template("""<!DOCTYPE html>
<html lang="es">
<head>
<meta charset="utf-8">
<title>Reporte Ejecutivo — Rappi Insights</title>
<style>
  :root {
    --bg: #ffffff; --fg: #1a1a1a; --muted: #6b6b6b;
    --accent: #ff4400; --border: #e8e8e8; --card: #fafafa;
    --critical: #c62828; --high: #e65100; --medium: #f9a825; --low: #2e7d32;
  }
  * { box-sizing: border-box; }
  body { font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
         max-width: 960px; margin: 2em auto; padding: 0 1.5em; color: var(--fg);
         background: var(--bg); line-height: 1.55; }
  h1 { border-bottom: 3px solid var(--accent); padding-bottom: .3em; }
  h2 { margin-top: 2em; color: var(--accent); }
  h3 { margin-top: 1.5em; }
  .meta { color: var(--muted); font-size: .9em; }
  .summary-grid { display: grid; grid-template-columns: repeat(auto-fit,
                   minmax(160px, 1fr)); gap: 12px; margin: 1em 0; }
  .summary-card { background: var(--card); border: 1px solid var(--border);
                  border-radius: 8px; padding: 1em; text-align: center; }
  .summary-card .num { font-size: 2em; font-weight: 600; color: var(--accent); }
  .finding { background: var(--card); border-left: 4px solid var(--accent);
             border-radius: 4px; padding: 1em 1.2em; margin: 1em 0; }
  .badge { display: inline-block; font-size: .75em; font-weight: 600;
           padding: 3px 8px; border-radius: 4px; margin-right: 6px;
           text-transform: uppercase; letter-spacing: .5px; }
  .b-critical { background: var(--critical); color: white; }
  .b-high     { background: var(--high);     color: white; }
  .b-medium   { background: var(--medium);   color: #333; }
  .b-low      { background: var(--low);      color: white; }
  .cat-chip { display: inline-block; font-size: .75em; padding: 2px 8px;
              background: #eee; border-radius: 12px; color: var(--muted); }
  .action { background: #fff8f0; border-left: 3px solid var(--accent);
            padding: .5em 1em; margin-top: .8em; font-size: .9em; }
  blockquote { border-left: 3px solid var(--border); margin-left: 0;
                padding-left: 1em; color: var(--muted); }
  table { border-collapse: collapse; width: 100%; margin: 1em 0; }
  th, td { border: 1px solid var(--border); padding: 8px; text-align: left; }
  th { background: var(--card); }
  footer { margin-top: 3em; padding-top: 1em; border-top: 1px solid var(--border);
           color: var(--muted); font-size: .85em; text-align: center; }
</style>
</head>
<body>
<h1>📊 Reporte Ejecutivo — Rappi Operations</h1>
<p class="meta">Generado: $generated_at · $total_insights insights totales</p>

<h2>🎯 Resumen</h2>
<div class="summary-grid">
$summary_cards
</div>

<h2>🏆 Top hallazgos priorizados</h2>
$top_findings

<h2>📂 Detalle por categoría</h2>
$categories_detail

<footer>Rappi Insights System v1.0 · datos L8W..L0W</footer>
</body>
</html>
""")


def _finding_html(ins: Insight) -> str:
    badge_cls = f"b-{ins.severity}"
    return (
        f'<div class="finding">'
        f'<span class="badge {badge_cls}">{SEVERITY_BADGE[ins.severity]}</span>'
        f'<span class="cat-chip">{CATEGORY_EMOJI.get(ins.category,"")} {ins.category}</span>'
        f'<h3 style="margin:.3em 0 .2em">{_html_escape(ins.title)}</h3>'
        f'<p>{_html_escape(ins.description)}</p>'
        f'<div class="action">💡 <b>Acción:</b> {_html_escape(ins.recommendation)}</div>'
        f'</div>'
    )


def _html_escape(s: str) -> str:
    return (s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
              .replace("**", "<b>", 1).replace("**", "</b>", 1))  # renderizado simple


def render_html(report: InsightsReport) -> str:
    summary_cards = "".join(
        f'<div class="summary-card"><div class="num">{n}</div>'
        f'<div>{CATEGORY_EMOJI.get(c,"")} {c.title()}</div></div>'
        for c, n in sorted(report.by_category.items(), key=lambda x: -x[1])
    )
    top_findings_html = "".join(_finding_html(i) for i in report.top_findings)

    detail_blocks = []
    for category in ["anomaly", "trend", "benchmark", "correlation", "opportunity"]:
        in_cat = [i for i in report.all_insights if i.category == category]
        if not in_cat:
            continue
        emoji = CATEGORY_EMOJI[category]
        detail_blocks.append(
            f'<h3>{emoji} {category.title()} ({len(in_cat)})</h3>'
            f'<p><em>{_category_intro(category)}</em></p>'
            + "".join(_finding_html(i) for i in in_cat[:10])
        )
        if len(in_cat) > 10:
            detail_blocks.append(
                f'<p><em>({len(in_cat)-10} insights adicionales omitidos)</em></p>'
            )

    return _HTML_TEMPLATE.substitute(
        generated_at=report.generated_at.strftime("%Y-%m-%d %H:%M"),
        total_insights=report.total_insights,
        summary_cards=summary_cards,
        top_findings=top_findings_html,
        categories_detail="".join(detail_blocks),
    )


# ---------- PDF (opcional) ----------
def render_pdf(report: InsightsReport, output_path: str) -> str:
    """Renderiza PDF desde el HTML. Requiere weasyprint instalado.

    Returns path del archivo generado. Si weasyprint falla (común en Windows),
    captura el error y explica la alternativa.
    """
    try:
        from weasyprint import HTML  # type: ignore
    except ImportError as e:
        raise RuntimeError(
            "weasyprint no disponible. En Linux/Mac: `pip install weasyprint`. "
            "En Windows alternativa: exportar el HTML a PDF desde el navegador."
        ) from e

    html_str = render_html(report)
    HTML(string=html_str).write_pdf(output_path)
    return output_path
