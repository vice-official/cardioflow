"""Граф обработки одной реплики AdherenceAgent."""

from collections.abc import Callable
from typing import Literal, NotRequired, TypedDict

from langgraph.graph import END, START, StateGraph
from langsmith import tracing_context

from .adherence import AdherenceAgentOutput, AdherenceSession, AdherenceState
from .adherence_service import AdherenceAgent, AdherenceClassificationError


ReplyKind = Literal["text", "quick"]


class TurnState(TypedDict):
    session: AdherenceSession
    kind: ReplyKind
    reply: str
    systematic_refusal_in_history: bool
    classification: NotRequired[AdherenceAgentOutput]
    clarifying: NotRequired[bool]


class AdherenceWorkflow:
    def __init__(self, classify_text: Callable[[str, str], str] | None = None) -> None:
        self._agent = AdherenceAgent(classify_text) if classify_text is not None else None
        graph = StateGraph(TurnState)
        graph.add_node("begin_reply", self._begin_reply)
        graph.add_node("classify_text", self._text)
        graph.add_node("classify_quick_reply", self._quick)
        graph.add_node("apply_transition", self._apply_transition)
        graph.add_edge(START, "begin_reply")
        graph.add_conditional_edges(
            "begin_reply", self._reply_kind, {"text": "classify_text", "quick": "classify_quick_reply"}
        )
        graph.add_edge("classify_text", "apply_transition")
        graph.add_edge("classify_quick_reply", "apply_transition")
        graph.add_edge("apply_transition", END)
        self._graph = graph.compile()

    def handle_text(
        self, session: AdherenceSession, text: str, *, systematic_refusal_in_history: bool = False
    ) -> AdherenceSession:
        return self._run(session, "text", text, systematic_refusal_in_history)

    def handle_quick_reply(
        self, session: AdherenceSession, selection: str, *, systematic_refusal_in_history: bool = False
    ) -> AdherenceSession:
        return self._run(session, "quick", selection, systematic_refusal_in_history)

    def _run(
        self,
        session: AdherenceSession,
        kind: ReplyKind,
        reply: str,
        systematic_refusal_in_history: bool,
    ) -> AdherenceSession:
        state: TurnState = {
            "session": session,
            "kind": kind,
            "reply": reply,
            "systematic_refusal_in_history": systematic_refusal_in_history,
        }
        with tracing_context(enabled=False):
            return self._graph.invoke(state)["session"]

    @staticmethod
    def _begin_reply(state: TurnState) -> dict[str, AdherenceSession | bool]:
        session = state["session"]
        return {
            "session": session.begin_classification(),
            "clarifying": session.state == AdherenceState.CLARIFYING,
        }

    @staticmethod
    def _reply_kind(state: TurnState) -> ReplyKind:
        return state["kind"]

    def _text(self, state: TurnState) -> dict[str, AdherenceAgentOutput]:
        if self._agent is None:
            raise AdherenceClassificationError("Текстовый классификатор не настроен.")
        return {
            "classification": self._agent.classify_text(state["reply"], clarifying=state.get("clarifying", False))
        }

    @staticmethod
    def _quick(state: TurnState) -> dict[str, AdherenceAgentOutput]:
        return {
            "classification": AdherenceAgent.classify_quick_reply(
                state["reply"],
                systematic_refusal_in_history=state["systematic_refusal_in_history"],
            )
        }

    @staticmethod
    def _apply_transition(state: TurnState) -> dict[str, AdherenceSession]:
        return {
            "session": state["session"].complete_classification(
                state["classification"],
                systematic_refusal_in_history=state["systematic_refusal_in_history"],
            )
        }
