import asyncio
import logging
from typing import Any
from unittest.mock import AsyncMock, Mock, call

import pytest
from botocore.exceptions import ClientError

from app import bedrock
from app.engine.ai_check import REPORT_DECISIONS

MESSAGES = [{"role": "user", "content": [{"text": "Private transcript"}]}]
SPEC = REPORT_DECISIONS
INVALID_TOOL_SEQUENCE = (
    "Model produced invalid sequence as part of ToolUse. "
    "Please refer to the model tool use troubleshooting guide."
)


def response(*blocks: dict[str, Any]) -> dict[str, Any]:
    return {"output": {"message": {"content": list(blocks)}}}


def error(code: str, message: str) -> ClientError:
    return ClientError({"Error": {"Code": code, "Message": message}}, "Converse")


async def invoke(model: str = "test-model") -> dict[str, Any]:
    return await bedrock.converse_tool(model, "Decide", MESSAGES, SPEC)


@pytest.fixture
def converse(monkeypatch: pytest.MonkeyPatch) -> Mock:
    client = Mock()
    client.converse.return_value = response(
        {"text": "Here is the result."},
        {"toolUse": {"name": "report_decisions", "input": {"decisions": []}}},
    )
    monkeypatch.setattr(bedrock, "_client", lambda: client)
    monkeypatch.setattr(bedrock, "_model_modes", {})
    return client.converse


async def test_named_tool_and_one_log_per_model(
    converse: Mock, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO, logger=bedrock.__name__)
    assert await invoke() == {"decisions": []}
    await invoke()
    await invoke("other-model")
    request = converse.call_args_list[0].kwargs
    assert request["modelId"] == "test-model"
    assert request["system"] == [{"text": "Decide"}]
    assert request["messages"] == MESSAGES
    assert request["toolConfig"] == {
        "tools": [{"toolSpec": SPEC}],
        "toolChoice": {"tool": {"name": SPEC["name"]}},
    }
    assert len(caplog.records) == 2
    assert "Private transcript" not in caplog.text


async def test_invalid_tool_sequence_retries_the_same_request_once(
    converse: Mock, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(asyncio, "sleep", AsyncMock())
    converse.side_effect = [
        error("ModelErrorException", INVALID_TOOL_SEQUENCE),
        converse.return_value,
    ]
    with bedrock.track_usage() as usage:
        assert await invoke() == {"decisions": []}
    first, retry = converse.call_args_list
    assert first.kwargs["toolConfig"]["toolChoice"] == {"tool": {"name": SPEC["name"]}}
    assert first == retry
    assert usage.calls == 2


async def test_repeated_invalid_tool_sequence_falls_back_after_prior_success(
    converse: Mock, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.setattr(asyncio, "sleep", AsyncMock())
    caplog.set_level(logging.DEBUG, logger=bedrock.__name__)
    assert await invoke() == {"decisions": []}
    converse.reset_mock()

    text = response({"text": 'Private response\n{"decisions":[]}'})
    converse.side_effect = [
        *[error("ModelErrorException", INVALID_TOOL_SEQUENCE) for _ in range(4)],
        text,
        text,
    ]
    with bedrock.track_usage() as usage:
        assert await invoke() == {"decisions": []}
    named, retry_named, any_tool, retry_any, plain = converse.call_args_list
    assert usage.calls == 5
    assert named.kwargs["toolConfig"]["toolChoice"] == {"tool": {"name": SPEC["name"]}}
    assert named == retry_named
    assert any_tool.kwargs["toolConfig"]["toolChoice"] == {"any": {}}
    assert any_tool == retry_any
    assert "toolConfig" not in plain.kwargs
    assert "JSON" in plain.kwargs["system"][0]["text"]

    # The next call should reuse the new path without another INFO entry.
    converse.reset_mock()
    assert await invoke() == {"decisions": []}
    assert converse.call_args_list == [plain]
    info = [r.getMessage() for r in caplog.records if r.levelno == logging.INFO]
    assert len(info) == 2
    assert "test-model" in info[0] and "tool" in info[0].lower()
    assert "test-model" in info[1] and "json" in info[1].lower()
    assert "Private transcript" not in caplog.text
    assert "Private response" not in caplog.text


async def test_model_remembers_any_choice(converse: Mock) -> None:
    converse.side_effect = [
        error("ValidationException", "Unsupported toolChoice"),
        converse.return_value,
        converse.return_value,
    ]
    assert await invoke() == await invoke() == {"decisions": []}
    choices = [c.kwargs["toolConfig"]["toolChoice"] for c in converse.call_args_list]
    assert choices == [{"tool": {"name": SPEC["name"]}}, {"any": {}}, {"any": {}}]


async def test_json_fallback_parses_only_first_object(converse: Mock) -> None:
    converse.side_effect = [
        error("ValidationException", "Tool choice is unsupported"),
        error("ValidationException", "Model does not support tools"),
        response(
            {"text": 'Result\n```json\n{"decisions":[{"wake":true,"quote":"}!"}]}'},
            {"text": '\n```\n{"wake": true}'},
        ),
    ]
    assert await invoke() == {"decisions": [{"wake": True, "quote": "}!"}]}
    for attempt in converse.call_args_list:
        assert attempt.kwargs["inferenceConfig"] == {"temperature": 0, "maxTokens": 2048}
    request = converse.call_args.kwargs
    assert "toolConfig" not in request
    assert "JSON" in request["system"][0]["text"]
    assert '"wake"' in request["system"][0]["text"]


async def test_wrong_tool_and_invalid_text_are_not_decisions(converse: Mock) -> None:
    converse.side_effect = [
        response({"toolUse": {"name": "other", "input": {"wake": True}}}),
        response({"text": "No tool call"}),
        response({"text": "Invalid {JSON}"}),
    ]
    with pytest.raises(ValueError, match="no JSON object"):
        await invoke()


@pytest.mark.parametrize("exhausted", [True, False])
async def test_throttle_backoff(
    converse: Mock, monkeypatch: pytest.MonkeyPatch, exhausted: bool
) -> None:
    sleep = AsyncMock()
    monkeypatch.setattr(asyncio, "sleep", sleep)
    throttle = error("ThrottlingException", "Busy")
    converse.side_effect = [throttle] * 3 + [throttle if exhausted else converse.return_value]
    if exhausted:
        with pytest.raises(ClientError, match="ThrottlingException"):
            await invoke()
    else:
        assert await invoke() == {"decisions": []}
    assert sleep.await_args_list == [call(1), call(2), call(4)]
    assert converse.call_count == 4


@pytest.mark.parametrize(
    "code, message",
    [
        ("AccessDeniedException", "Access denied"),
        ("ValidationException", "Tool rejected by explicit deny in a service control policy"),
        ("ValidationException", "Invalid model ID"),
        ("ServiceUnavailableException", "Unavailable"),
        ("ModelErrorException", "ToolUse failed because the model is unavailable"),
        ("ModelErrorException", "Model produced invalid sequence as part of text generation."),
    ],
)
async def test_unrelated_errors_do_not_trigger_fallback(
    converse: Mock, code: str, message: str
) -> None:
    converse.side_effect = error(code, message)
    with pytest.raises(ClientError, match=code):
        await invoke()
    converse.assert_called_once()


async def test_deadline_covers_backoff(converse: Mock, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(bedrock, "_TIMEOUT_S", 0.1)
    converse.side_effect = error("ThrottlingException", "Busy")
    with pytest.raises(TimeoutError):
        await invoke()
    converse.assert_called_once()


async def test_usage_counts_attempts_and_tokens_across_fallback(
    converse: Mock, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(asyncio, "sleep", AsyncMock())
    converse.side_effect = [
        error("ThrottlingException", "Busy"),
        {
            **response({"text": "No tool call"}),
            "usage": {"inputTokens": 100, "outputTokens": 7, "totalTokens": 107},
        },
        {
            **converse.return_value,
            "usage": {"inputTokens": 110, "outputTokens": 11, "totalTokens": 121},
        },
    ]
    with bedrock.track_usage() as usage:
        assert await invoke() == {"decisions": []}
    assert usage == bedrock.Usage(calls=3, input_tokens=210, output_tokens=18)


async def test_missing_usage_counts_only_calls(converse: Mock) -> None:
    with bedrock.track_usage() as usage:
        await invoke()
    await invoke()
    assert usage == bedrock.Usage(calls=1)


async def test_usage_isolated_between_runs_and_restored_after_error(converse: Mock) -> None:
    converse.return_value["usage"] = {"inputTokens": 17, "outputTokens": 3}

    async def run(count: int) -> bedrock.Usage:
        with bedrock.track_usage() as usage:
            for _ in range(count):
                await asyncio.create_task(invoke())
        return usage

    with bedrock.track_usage() as outer:
        first, second = await asyncio.gather(run(1), run(2))
        converse.side_effect = [error("AccessDeniedException", "Denied"), converse.return_value]
        with pytest.raises(ClientError), bedrock.track_usage() as failed:
            await invoke()
        await invoke()
    assert first == bedrock.Usage(calls=1, input_tokens=17, output_tokens=3)
    assert second == bedrock.Usage(calls=2, input_tokens=34, output_tokens=6)
    assert failed == bedrock.Usage(calls=1)
    assert outer == first
