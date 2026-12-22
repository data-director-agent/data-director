"""The OpenTelemetry GenAI conventions' names, derived from the owned attributes in one module
(`dd_sdk.tracing`; docs/specs/transport.md)."""

from __future__ import annotations

from typing import Any

from dd_sdk.tracing import (
    ATTR_AGENT_ID,
    ATTR_INPUT_TOKENS,
    ATTR_MODEL_ID,
    ATTR_OUTPUT_TOKENS,
    ATTR_TOOL_NAME,
    CHAT,
    DELEGATE,
    EXECUTE_TOOL,
    GEN_AI_AGENT_ID,
    GEN_AI_INPUT_TOKENS,
    GEN_AI_OPERATION,
    GEN_AI_OUTPUT_TOKENS,
    GEN_AI_REQUEST_MODEL,
    GEN_AI_RESPONSE_MODEL,
    GEN_AI_TOOL_NAME,
    INVOKE_AGENT,
    OWNED_ATTRIBUTES,
    chat_span,
    delegate_span,
    execute_tool_span,
    gen_ai_attributes,
    invoke_agent_span,
    make_tracing,
    record_response_model,
    record_tokens,
    records_from_spans,
)


def _attributes() -> dict[str, dict[str, Any]]:
    tracing = make_tracing()
    tracer = tracing.tracer
    with invoke_agent_span(tracer, "fake.agent", "retrieval", "0" * 64):
        with chat_span(tracer, "a-model") as chat:
            record_tokens(chat, 12, None)
            record_response_model(chat, "a-model-2026")
        with execute_tool_span(tracer, "spdx.get_licence"):
            pass
        with delegate_span(tracer, "fake.child"):
            pass
    return {s.name: dict(s.attributes or {}) for s in tracing.memory.get_finished_spans()}


def test_the_conventions_names_are_written_beside_the_owned_attributes() -> None:
    spans = _attributes()
    assert spans[INVOKE_AGENT][GEN_AI_OPERATION] == INVOKE_AGENT
    assert spans[INVOKE_AGENT][GEN_AI_AGENT_ID] == spans[INVOKE_AGENT][ATTR_AGENT_ID]
    chat = spans[CHAT]
    assert chat[GEN_AI_OPERATION] == CHAT
    assert chat[GEN_AI_REQUEST_MODEL] == "a-model"
    assert chat[GEN_AI_RESPONSE_MODEL] == chat[ATTR_MODEL_ID]
    assert chat[GEN_AI_INPUT_TOKENS] == chat[ATTR_INPUT_TOKENS]
    assert ATTR_OUTPUT_TOKENS not in chat and GEN_AI_OUTPUT_TOKENS not in chat
    assert spans[EXECUTE_TOOL][GEN_AI_TOOL_NAME] == spans[EXECUTE_TOOL][ATTR_TOOL_NAME]


def test_gen_ai_system_is_not_written_and_an_operation_the_conventions_lack_gets_none() -> None:
    spans = _attributes()
    assert all("gen_ai.system" not in attributes for attributes in spans.values())
    assert not any(k.startswith("gen_ai.") for k in spans[DELEGATE])
    assert gen_ai_attributes(DELEGATE, {ATTR_AGENT_ID: "fake.child"}) == {}


def test_the_linter_reads_the_owned_attributes_alone() -> None:
    tracing = make_tracing()
    with chat_span(tracing.tracer, "a-model"):
        pass
    (record,) = records_from_spans(list(tracing.memory.get_finished_spans()))
    assert set(record.attributes) <= OWNED_ATTRIBUTES
