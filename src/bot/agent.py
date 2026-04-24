"""Agente conversacional Rappi.

Orquesta el loop:
    user turn → LLM → (tool_calls) → ejecutar tools → LLM → respuesta final
Mantiene historial para dar memoria conversacional (el modelo ve los turnos
previos y las llamadas a tools resultantes).

Diseño
------
* `RappiAgent` no guarda estado persistente; el historial vive en memoria
  del objeto (conveniente para Streamlit via `st.session_state`).
* Tope de 6 iteraciones tool-use por turno para evitar loops (protección).
* Si no hay API key configurada, el agente responde con un mensaje claro
  en vez de fallar silenciosamente → UX mejor durante el setup.
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field
from typing import Any, Iterable

from openai import OpenAI
from openai.types.chat import ChatCompletionMessage

from src.bot.prompts import SYSTEM_PROMPT
from src.bot.schemas import TOOL_SCHEMAS
from src.bot.tools import TOOL_FUNCTIONS
from src.config import settings
from src.data import DataRepository

logger = logging.getLogger(__name__)

MAX_TOOL_ITERATIONS = 6


@dataclass
class RappiAgent:
    repo: DataRepository
    model: str = field(default_factory=lambda: settings.openai_model)
    temperature: float = field(default_factory=lambda: settings.openai_temperature)

    # Historial: lista de dicts o ChatCompletionMessage
    history: list[Any] = field(default_factory=list)
    # Trace del último turno (útil para debugging en la UI)
    last_trace: list[dict[str, Any]] = field(default_factory=list)

    _client: OpenAI | None = field(default=None, init=False, repr=False)

    # ------------------------------------------------------------------
    def __post_init__(self) -> None:
        if not self.history:
            self.history.append({"role": "system", "content": SYSTEM_PROMPT})

    @property
    def client(self) -> OpenAI:
        if self._client is None:
            if not settings.has_api_key:
                raise RuntimeError(
                    "OPENAI_API_KEY no configurada. Copia .env.example a .env "
                    "y añade tu clave."
                )
            self._client = OpenAI(api_key=settings.openai_api_key)
        return self._client

    # ------------------------------------------------------------------
    def reset(self) -> None:
        """Reinicia el historial conservando el system prompt."""
        self.history = [{"role": "system", "content": SYSTEM_PROMPT}]
        self.last_trace = []

    def chat(self, user_message: str) -> str:
        """Procesa un turno del usuario y retorna la respuesta final.

        Durante el turno puede hacer múltiples llamadas a tools; todas
        quedan registradas en `self.last_trace` para inspección.
        """
        self.last_trace = []
        self.history.append({"role": "user", "content": user_message})

        for i in range(MAX_TOOL_ITERATIONS):
            response = self.client.chat.completions.create(
                model=self.model,
                temperature=self.temperature,
                messages=self.history,
                tools=TOOL_SCHEMAS,
                tool_choice="auto",
            )
            msg: ChatCompletionMessage = response.choices[0].message

            # El SDK devuelve un objeto; lo guardamos tal cual porque OpenAI
            # exige roles específicos (assistant con tool_calls, tool con tool_call_id)
            self.history.append(msg)

            if not msg.tool_calls:
                logger.debug("Respuesta final recibida en iteración %d", i)
                return msg.content or ""

            # Hay tool calls → ejecutarlas y agregar resultados
            for call in msg.tool_calls:
                tool_name = call.function.name
                try:
                    args = json.loads(call.function.arguments or "{}")
                except json.JSONDecodeError:
                    args = {}
                result = self._dispatch_tool(tool_name, args)

                self.last_trace.append({
                    "tool": tool_name,
                    "arguments": args,
                    "result_preview": str(result)[:500],
                })

                self.history.append({
                    "role": "tool",
                    "tool_call_id": call.id,
                    "content": json.dumps(result, ensure_ascii=False, default=str),
                })

        # Si salimos del loop sin respuesta final
        logger.warning("Alcanzado MAX_TOOL_ITERATIONS sin respuesta final")
        return ("Excedí el límite de llamadas a herramientas sin llegar a una respuesta. "
                "Podrías reformular la pregunta de forma más específica.")

    # ------------------------------------------------------------------
    def _dispatch_tool(self, name: str, args: dict[str, Any]) -> Any:
        """Ejecuta una tool por nombre. Captura errores para que el modelo
        pueda corregirse en la siguiente iteración.
        """
        fn = TOOL_FUNCTIONS.get(name)
        if fn is None:
            return {"error": f"Tool desconocida: {name}"}
        try:
            return fn(self.repo, **args)
        except TypeError as e:
            return {"error": f"Argumentos inválidos para {name}: {e}"}
        except ValueError as e:
            return {"error": str(e)}
        except Exception as e:
            logger.exception("Error ejecutando tool %s", name)
            return {"error": f"Error interno en {name}: {e}"}

    # ------------------------------------------------------------------
    def proactive_suggestions(self) -> list[str]:
        """Sugerencias iniciales para arrancar conversaciones."""
        return [
            "Top 5 zonas con mayor Lead Penetration esta semana",
            "Compara Perfect Orders entre zonas Wealthy y Non Wealthy en México",
            "Zonas que más crecen en órdenes las últimas 5 semanas",
            "¿Hay correlación entre Lead Penetration y Perfect Orders?",
            "Zonas con bajo Gross Profit UE pero alta prioridad estratégica",
            "Evolución de Turbo Adoption en Bogotá las últimas 8 semanas",
        ]
