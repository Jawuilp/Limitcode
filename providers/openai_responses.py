"""OpenAI Responses API provider.

This provider deliberately lives outside ``openai_compatible``. Other
providers continue to use Chat Completions unchanged.
"""

import json
from typing import Any, Dict, List, Optional

from .openai_compatible import OpenAICompatibleProvider
from ..lib.agent_types import StreamResponse, ToolCall


class OpenAIResponsesProvider(OpenAICompatibleProvider):
    """OpenAI-compatible Responses API provider using ``/v1/responses``."""

    PROVIDER_NAME = "openai-responses"
    FALLBACK_BASE_URLS = {
        "xai": ["api.grok.com"],
    }

    def __init__(
        self,
        api_key: str,
        model: str,
        base_url: Optional[str] = None,
        extra_config: Optional[Dict[str, Any]] = None,
    ):
        config = dict(extra_config or {})
        provider_name = config.get("provider_name") or "openai"
        config["provider_name"] = provider_name
        self._has_custom_base_url = bool(base_url)
        super().__init__(api_key, model, base_url, config)
        self.provider_id = f"{provider_name}-responses"
        self.provider_name = f"{provider_name}-responses"

    def _get_candidate_base_urls(self) -> List[str]:
        """Return primary base URL plus host fallbacks (unless user set a custom URL)."""
        urls = [self.base_url]
        if not self._has_custom_base_url:
            for fallback in self.FALLBACK_BASE_URLS.get(self._provider_name, []):
                if fallback not in urls:
                    urls.append(fallback)
        return urls

    def _get_path(self) -> str:
        return "/v1/responses"

    def _build_api_path(self, base_url: Optional[str] = None) -> tuple:
        host, port, base_path = self._parse_url(base_url or self.base_url)
        prefix = base_path.rstrip("/")
        if not prefix or prefix == "/":
            prefix = "/v1"
        elif not prefix.endswith("/v1"):
            prefix += "/v1"
        return host, port, f"{prefix}/responses"

    def _list_models_fallback(self) -> List[str]:
        """Fetch models from /v1/models, falling back to alternate host if configured."""
        candidates = self._get_candidate_base_urls()
        if len(candidates) <= 1:
            return super()._list_models_fallback()

        original_base_url = self.base_url
        try:
            for candidate in candidates:
                self.base_url = candidate
                models = super()._list_models_fallback()
                if models:
                    return models
            return []
        finally:
            self.base_url = original_base_url

    def _get_headers(self) -> Dict[str, str]:
        headers = super()._get_headers()
        headers["Accept"] = "text/event-stream"
        return headers

    @staticmethod
    def _format_tools(tools: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """Convert Chat Completions or bare tools to Responses tools."""
        formatted = []
        for tool in tools:
            if tool.get("type") == "function" and "function" not in tool:
                formatted.append(dict(tool))
                continue

            function = tool.get("function", tool)
            item = {
                "type": "function",
                "name": function.get("name", ""),
                "description": function.get("description", ""),
                "parameters": function.get("parameters") or {
                    "type": "object",
                    "properties": {},
                    "required": [],
                },
            }
            if "strict" in function:
                item["strict"] = function["strict"]
            formatted.append(item)
        return formatted

    @staticmethod
    def _format_content(content: Any, role: str) -> List[Dict[str, Any]]:
        if not isinstance(content, list):
            return [{
                "type": "output_text" if role == "assistant" else "input_text",
                "text": str(content or ""),
            }]

        formatted = []
        for part in content:
            if not isinstance(part, dict):
                continue
            part_type = part.get("type")
            if part_type in ("text", "input_text", "output_text"):
                formatted.append({
                    "type": "output_text" if role == "assistant" else "input_text",
                    "text": part.get("text", ""),
                })
                continue
            if part_type in ("image", "image_url", "input_image"):
                if part_type == "image" and part.get("data"):
                    mime = part.get("mime_type", "image/png")
                    formatted.append({
                        "type": "input_image",
                        "image_url": f"data:{mime};base64,{part['data']}",
                    })
                elif part_type == "image_url":
                    image_url = part.get("image_url")
                    formatted.append({
                        "type": "input_image",
                        "image_url": image_url.get("url", "")
                        if isinstance(image_url, dict) else image_url,
                    })
                else:
                    image = dict(part)
                    image["type"] = "input_image"
                    formatted.append(image)
        return formatted

    @classmethod
    def _format_input(cls, messages: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """Convert internal history into Responses input items."""
        available_output_ids = {
            message.get("tool_call_id")
            for message in messages
            if message.get("role") == "tool" and message.get("tool_call_id")
        }
        available_output_ids.update(
            message.get("call_id")
            for message in messages
            if message.get("type") == "function_call_output" and message.get("call_id")
        )
        available_call_ids = set()
        for message in messages:
            if message.get("role") != "assistant":
                continue
            for tool_call in message.get("tool_calls") or []:
                if tool_call.get("id"):
                    available_call_ids.add(tool_call["id"])
            for part in message.get("content") or []:
                if isinstance(part, dict) and part.get("type") == "function_call":
                    if part.get("call_id"):
                        available_call_ids.add(part["call_id"])

        formatted = []
        for message in messages:
            if message.get("type") == "function_call_output":
                formatted.append(message)
                continue

            role = message.get("role", "user")
            if role == "tool":
                call_id = message.get("tool_call_id")
                if call_id in available_call_ids:
                    output = message.get("content", "")
                    formatted.append({
                        "type": "function_call_output",
                        "call_id": call_id,
                        "output": output if isinstance(output, str) else json.dumps(output),
                    })
                continue

            if role == "assistant":
                content_parts = []
                function_calls = []
                content = message.get("content")
                if isinstance(content, str) and content:
                    content_parts.append({"type": "output_text", "text": content})
                elif isinstance(content, list):
                    for part in content:
                        if not isinstance(part, dict):
                            continue
                        if part.get("type") == "function_call":
                            function_calls.append(part)
                        elif part.get("type") in ("text", "output_text"):
                            content_parts.append({
                                "type": "output_text",
                                "text": part.get("text", ""),
                            })

                for tool_call in message.get("tool_calls") or []:
                    function = tool_call.get("function", {})
                    function_calls.append({
                        "type": "function_call",
                        "call_id": tool_call.get("id", ""),
                        "name": function.get("name", ""),
                        "arguments": function.get("arguments", "{}"),
                    })

                if content_parts:
                    formatted.append({
                        "role": "assistant",
                        "content": content_parts,
                    })
                for function_call in function_calls:
                    call_id = function_call.get("call_id")
                    if call_id in available_output_ids:
                        formatted.append({
                            "type": "function_call",
                            "call_id": call_id,
                            "name": function_call.get("name", ""),
                            "arguments": function_call.get("arguments", "{}"),
                        })
                continue

            content = message.get("content")
            formatted.append({
                "role": role,
                "content": cls._format_content(content, role),
            })

        return formatted

    def _process_sse_stream(
        self,
        response,
        response_obj: StreamResponse,
        on_text_chunk,
        on_thought_chunk=None,
        on_cancel=None,
    ) -> None:
        current_text = []
        current_reasoning = []
        current_tool_calls = []
        tool_buffers = {}

        for line in response:
            if on_cancel and on_cancel():
                break
            line = line.decode("utf-8") if isinstance(line, bytes) else line
            line = line.strip()
            if not line or not line.startswith("data: "):
                continue

            data = line[6:].strip()
            if data == "[DONE]":
                break
            try:
                event = json.loads(data)
            except json.JSONDecodeError:
                continue

            event_type = event.get("type", "")
            if event_type in ("response.completed", "response.done"):
                response_data = event.get("response", {})
                response_obj.usage = response_data.get("usage") or response_obj.usage
                response_obj.finish_reason = response_data.get("status") or response_obj.finish_reason
                continue
            if event_type == "response.failed":
                error = event.get("response", {}).get("error", {})
                raise Exception(error.get("message", str(error)))
            if event_type == "error":
                raise Exception(event.get("message", str(event)))

            if event_type == "response.output_text.delta":
                text = event.get("delta", "")
                if text:
                    current_text.append(text)
                    if on_text_chunk:
                        on_text_chunk(text)
                continue
            if event_type == "response.output_text.done" and not current_text:
                text = event.get("text", "")
                if text:
                    current_text.append(text)
                    if on_text_chunk:
                        on_text_chunk(text)
                continue
            if event_type in (
                "response.reasoning_summary_text.delta",
                "response.reasoning_text.delta",
            ):
                text = event.get("delta", "")
                if text:
                    current_reasoning.append(text)
                    if on_thought_chunk:
                        on_thought_chunk(text)
                continue

            if event_type == "response.output_item.added":
                item = event.get("item", {})
                if item.get("type") == "function_call":
                    item_id = item.get("id") or item.get("call_id", "")
                    tool_buffers[item_id] = {
                        "id": item.get("call_id", item_id),
                        "name": item.get("name", ""),
                        "arguments": item.get("arguments", ""),
                    }
                continue

            if event_type == "response.function_call_arguments.delta":
                item_id = event.get("item_id", "")
                if item_id in tool_buffers:
                    tool_buffers[item_id]["arguments"] += event.get("delta", "")
                continue

            if event_type == "response.function_call_arguments.done":
                item_id = event.get("item_id", "")
                if item_id in tool_buffers:
                    tool_buffers[item_id]["arguments"] = event.get(
                        "arguments", tool_buffers[item_id]["arguments"]
                    )
                continue

            if event_type == "response.output_item.done":
                item = event.get("item", {})
                if item.get("type") != "function_call":
                    continue
                item_id = item.get("id") or item.get("call_id", "")
                buffer = tool_buffers.pop(item_id, {})
                raw_arguments = buffer.get("arguments") or item.get("arguments", "")
                try:
                    arguments = json.loads(raw_arguments) if raw_arguments else {}
                except json.JSONDecodeError:
                    arguments = {}
                current_tool_calls.append(ToolCall(
                    id=buffer.get("id") or item.get("call_id", item_id),
                    name=buffer.get("name") or item.get("name", ""),
                    arguments=arguments,
                ))

        response_obj.content = "".join(current_text)
        response_obj.reasoning_content = "".join(current_reasoning)
        response_obj.tool_calls = current_tool_calls
        response_obj.has_tool_calls = bool(current_tool_calls)

    def create_message_with_tools(
        self,
        system_prompt: str,
        messages: List[Dict[str, Any]],
        tools: List[Dict[str, Any]],
        max_tokens: int = 4096,
        temperature: float = 0.7,
        on_text_chunk: Optional[callable] = None,
        on_cancel: Optional[callable] = None,
        on_thought_chunk: Optional[callable] = None,
    ) -> StreamResponse:
        payload = {
            "model": self.model,
            "instructions": system_prompt,
            "input": self._format_input(messages),
            "max_output_tokens": max_tokens,
            "stream": True,
            "store": False,
        }
        effort = self.get_reasoning_effort()
        if effort:
            payload["reasoning"] = {"effort": effort}
        if tools:
            payload["tools"] = self._format_tools(tools)
            payload["tool_choice"] = "auto"
            payload["parallel_tool_calls"] = True

        candidates = self._get_candidate_base_urls()
        body = json.dumps(payload)
        headers = self._get_headers()
        response = None
        last_error = None
        for idx, candidate_url in enumerate(candidates):
            host, port, api_path = self._build_api_path(candidate_url)
            has_next = idx < len(candidates) - 1
            try:
                response = self._make_https_request(
                    host,
                    port,
                    "POST",
                    api_path,
                    headers,
                    body,
                    timeout=60,
                )
            except Exception as exc:
                last_error = exc
                if has_next and not (on_cancel and on_cancel()):
                    continue
                raise

            if has_next and response.status in (404, 410):
                response.close()
                self._clear_active_request(response=response)
                response = None
                continue
            break

        if response is None and last_error is not None:
            raise last_error

        from ..lib.logger import log_info, log_error
        log_info(f"[{self.provider_id.upper()}] Sent payload", {
            "model": self.model,
            "input_items": len(payload["input"]),
            "tools_count": len(tools),
            "reasoning": bool(payload.get("reasoning")),
        })
        self._raise_for_http_error(response, log_error, include_location=True)

        result = StreamResponse()
        try:
            self._process_sse_stream(
                response,
                result,
                on_text_chunk,
                on_thought_chunk,
                on_cancel,
            )
        finally:
            response.close()
            self._clear_active_request(response=response)
        return result

    def create_message(
        self,
        system_prompt: str,
        messages: List[Dict[str, str]],
        max_tokens: int = 4096,
        temperature: float = 0.7,
    ):
        response = self.create_message_with_tools(
            system_prompt=system_prompt,
            messages=messages,
            tools=[],
            max_tokens=max_tokens,
            temperature=temperature,
        )
        if response.content:
            yield response.content

    def format_assistant_message(
        self,
        content: str,
        tool_calls: List[ToolCall],
    ) -> Dict[str, Any]:
        parts = []
        if content:
            parts.append({"type": "output_text", "text": content})
        for tool_call in tool_calls:
            parts.append({
                "type": "function_call",
                "call_id": tool_call.id,
                "name": tool_call.name,
                "arguments": json.dumps(tool_call.arguments),
            })
        return {"role": "assistant", "content": parts}

    def format_tool_result(self, tool_call_id: str, result: Dict[str, Any]) -> Dict[str, Any]:
        return {
            "type": "function_call_output",
            "call_id": tool_call_id,
            "output": result if isinstance(result, str) else json.dumps(result),
        }
