"""Request one structured response from Bedrock Converse."""

import asyncio
import json
import logging
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from functools import lru_cache
from typing import Any

import boto3
from botocore.config import Config
from botocore.exceptions import ClientError, ConnectTimeoutError, ReadTimeoutError

from app.config import get_settings

logger = logging.getLogger(__name__)

_TIMEOUT_S = 20
_MODES = ("tool", "any", "json")
_model_modes: dict[str, str] = {}


@dataclass
class Usage:
    calls: int = 0
    input_tokens: int = 0
    output_tokens: int = 0


_usage: ContextVar[Usage | None] = ContextVar("bedrock_usage", default=None)


@contextmanager
def track_usage() -> Iterator[Usage]:
    """Collect Converse attempts and reported tokens for this run and its child tasks."""
    usage = Usage()
    token = _usage.set(usage)
    try:
        yield usage
    finally:
        _usage.reset(token)


@lru_cache(maxsize=1)
def _client() -> Any:
    session = boto3.Session(region_name=get_settings().AWS_REGION)
    return session.client(
        "bedrock-runtime",
        config=Config(
            connect_timeout=_TIMEOUT_S,
            read_timeout=_TIMEOUT_S,
            retries={"total_max_attempts": 1},  # Retries share the deadline below.
        ),
    )


def _converse(request: dict[str, Any]) -> list[dict[str, Any]]:
    client = _client()
    usage = _usage.get()
    if usage is not None:
        usage.calls += 1
    response = client.converse(**request)
    if usage is not None:
        counts = response.get("usage", {})
        usage.input_tokens += counts.get("inputTokens", 0)
        usage.output_tokens += counts.get("outputTokens", 0)
    return response["output"]["message"]["content"]


def _first_object(text: str) -> dict[str, Any]:
    """Decode a JSON object even when surrounded by Markdown or other prose."""
    decoder = json.JSONDecoder()
    for start, char in enumerate(text):
        if char == "{":
            try:
                value, _ = decoder.raw_decode(text, start)
                return value
            except json.JSONDecodeError:
                continue
    raise ValueError("Bedrock returned no JSON object")


def _request(
    model_id: str, system: str, messages: list[dict[str, Any]], tool_spec: dict[str, Any], mode: str
) -> dict[str, Any]:
    request: dict[str, Any] = {
        "modelId": model_id,
        "messages": messages,
        "inferenceConfig": {"temperature": 0, "maxTokens": 2048},
    }
    if mode == "json":
        schema = json.dumps(tool_spec["inputSchema"]["json"], ensure_ascii=False)
        system += (
            f"\nNo tools are available. Return the input to {tool_spec['name']} as a single "
            f"JSON object matching this schema, without commentary or Markdown.\n{schema}"
        )
    else:
        choice = {"tool": {"name": tool_spec["name"]}} if mode == "tool" else {"any": {}}
        request["toolConfig"] = {"tools": [{"toolSpec": tool_spec}], "toolChoice": choice}
    request["system"] = [{"text": system}]
    return request


def transient_check_error(exc: Exception) -> str | None:
    """Only expose known timeout and throttling codes, never provider messages."""
    if isinstance(exc, (TimeoutError, ConnectTimeoutError, ReadTimeoutError)):
        return type(exc).__name__
    if isinstance(exc, ClientError):
        code = exc.response.get("Error", {}).get("Code")
        if code in {"ThrottlingException", "ModelTimeoutException", "RequestTimeout"}:
            return code
    return None


async def _invoke(
    request: dict[str, Any], mode: str, retry_throttling: bool
) -> list[dict[str, Any]] | None:
    """Return None to advance to the next mode when tool use fails."""
    delays = iter((1, 2, 4) if retry_throttling else ())
    retried_tool_output = False
    while True:
        try:
            return await asyncio.to_thread(_converse, request)
        except ClientError as exc:
            error = exc.response["Error"]
            message = error.get("Message", "").casefold()
            if "explicit deny" in message or "service control policy" in message:
                raise
            if "toolConfig" in request:
                if error["Code"] == "ValidationException" and "tool" in message:
                    return None
                # Nova can emit malformed tool output even with a supported toolChoice.
                if (
                    error["Code"] == "ModelErrorException"
                    and "invalid sequence as part of tooluse" in message
                ):
                    if retried_tool_output:
                        return None
                    retried_tool_output = True
                    logger.warning(
                        "Bedrock model %s returned invalid ToolUse output on path %s. Retrying once.",
                        request["modelId"],
                        mode,
                    )
                    continue
            if error["Code"] != "ThrottlingException":
                raise
            delay = next(delays, None)
            if delay is None:
                raise
            await asyncio.sleep(delay)


async def converse_tool(
    model_id: str,
    system: str,
    messages: list[dict[str, Any]],
    tool_spec: dict[str, Any],
    *,
    retry_throttling: bool = True,
) -> dict[str, Any]:
    """Try named tool choice, any tool, then JSON under one overall deadline."""
    first = _MODES.index(_model_modes.get(model_id, "tool"))
    async with asyncio.timeout(_TIMEOUT_S):
        for mode in _MODES[first:]:
            if mode != _MODES[first]:
                logger.warning("Bedrock model %s falling back to Converse path %s", model_id, mode)
            request = _request(model_id, system, messages, tool_spec, mode)
            content = await _invoke(request, mode, retry_throttling)
            if content is None:
                continue
            if mode == "json":
                result = _first_object("".join(block.get("text", "") for block in content))
            else:
                for block in content:
                    tool = block.get("toolUse", {})
                    if tool.get("name") == tool_spec["name"] and isinstance(
                        tool.get("input"), dict
                    ):
                        result = tool["input"]
                        break
                else:
                    continue  # The model ignored the tool choice.
            level = logging.DEBUG if _model_modes.get(model_id) == mode else logging.INFO
            logger.log(level, "Bedrock model %s uses Converse path %s", model_id, mode)
            _model_modes[model_id] = mode
            return result
    raise ValueError("Bedrock returned no tool input")
