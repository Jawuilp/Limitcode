import json
import sys
import types
import unittest

from tests.package_loader import load_limitcode_package
from tests.sublime_stub import install_sublime_stub

install_sublime_stub()

sublime_plugin = types.ModuleType("sublime_plugin")
sublime_plugin.WindowCommand = type("WindowCommand", (), {})
sublime_plugin.TextCommand = type("TextCommand", (), {})
sublime_plugin.ViewEventListener = type("ViewEventListener", (), {})
sys.modules["sublime_plugin"] = sublime_plugin

load_limitcode_package()
import sublime
from Limitcode.lib.limitcode import get_provider, is_provider_configured
from Limitcode.providers.openai_compatible import OpenAICompatibleProvider
from Limitcode.providers.provider_registry import ProviderRegistry


class ProviderConfigTest(unittest.TestCase):
    def setUp(self):
        sublime._settings_store.clear()
        ProviderRegistry._providers.clear()
        ProviderRegistry.initialize()
        OpenAICompatibleProvider._MODEL_CAPABILITIES.clear()

    def _capture_tool_payload(self, provider, temperature):
        captured_payloads = []

        class EmptyResponse:
            status = 200

            def read(self):
                return b""

            def close(self):
                pass

            def __iter__(self):
                return iter(())

        def mock_make_https_request(host, port, method, path, headers, body=None, **kwargs):
            if body:
                captured_payloads.append(json.loads(body))
            return EmptyResponse()

        provider._make_https_request = mock_make_https_request
        provider.create_message_with_tools(
            system_prompt="system",
            messages=[{"role": "user", "content": "hello"}],
            tools=[],
            max_tokens=8192,
            temperature=temperature,
        )
        return captured_payloads[-1]

    def test_auto_temperature_is_omitted_across_providers(self):
        cases = [
            ("openai", "gpt-4o"),
            ("anthropic", "claude-sonnet-4-6"),
            ("gemini", "gemini-2.5-flash"),
        ]

        for provider_name, model in cases:
            provider = ProviderRegistry.create(
                provider_name,
                api_key="test",
                model=model,
                extra_config={"provider_name": provider_name},
            )
            payload = self._capture_tool_payload(provider, None)
            generation = payload.get("generationConfig", payload)
            self.assertNotIn("temperature", generation, provider_name)
            self.assertEqual(
                generation.get(
                    "maxOutputTokens",
                    payload.get("max_output_tokens", payload.get("max_tokens")),
                ),
                8192,
                provider_name,
            )

    def test_manual_temperature_is_sent_across_providers(self):
        cases = [
            ("deepseek", "deepseek-chat"),
            ("anthropic", "claude-sonnet-4-6"),
            ("gemini", "gemini-2.5-flash"),
        ]

        for provider_name, model in cases:
            provider = ProviderRegistry.create(
                provider_name,
                api_key="test",
                model=model,
                extra_config={"provider_name": provider_name},
            )
            payload = self._capture_tool_payload(provider, 0.25)
            generation = payload.get("generationConfig", payload)
            self.assertEqual(generation.get("temperature"), 0.25, provider_name)

    def test_openai_reasoning_models_use_max_completion_tokens(self):
        provider = ProviderRegistry.create(
            "openai",
            api_key="test",
            model="gpt-5.5",
            extra_config={"provider_name": "openai"},
        )
        payload = {"model": "gpt-5.5", "max_tokens": 8192, "temperature": 0.7}

        provider._apply_provider_payload_options(payload)

        self.assertEqual(payload["max_completion_tokens"], 8192)
        self.assertNotIn("max_tokens", payload)
        self.assertNotIn("temperature", payload)

    def test_gpt_5_6_tools_disable_reasoning_on_chat_completions(self):
        sublime._settings_store["reasoning_effort"] = "high"
        provider = ProviderRegistry.create(
            "openai",
            api_key="test",
            model="gpt-5.6-luna",
            extra_config={"provider_name": "openai"},
        )
        payload = {
            "model": "gpt-5.6-luna",
            "max_tokens": 8192,
            "tools": [{"type": "function", "function": {"name": "read_file"}}],
        }

        provider._apply_provider_payload_options(payload)

        self.assertEqual(payload["reasoning_effort"], "none")
        self.assertEqual(payload["max_completion_tokens"], 8192)
        self.assertNotIn("max_tokens", payload)

    def test_openai_models_are_fetched_from_live_endpoint(self):
        provider = ProviderRegistry.create(
            "openai",
            api_key="test",
            model="gpt-4o",
            extra_config={"provider_name": "openai"},
        )
        calls = []

        class Response:
            status = 200

            def read(self):
                return json.dumps({"data": [{"id": "gpt-live-model"}]}).encode()

            def close(self):
                pass

            def getheader(self, name):
                return None

        def request(host, port, method, path, headers, body=None, **kwargs):
            calls.append((host, port, method, path))
            return Response()

        provider._make_https_request = request

        self.assertEqual(provider._list_models_fallback(), ["gpt-live-model"])
        self.assertEqual(calls[0][2:], ("GET", "/v1/models"))

    def test_deepseek_models_use_their_live_endpoint(self):
        provider = ProviderRegistry.create(
            "deepseek",
            api_key="test",
            model="deepseek-chat",
            extra_config={"provider_name": "deepseek"},
        )
        calls = []

        class Response:
            status = 200

            def read(self):
                return json.dumps({"data": [{"id": "deepseek-live-model"}]}).encode()

            def close(self):
                pass

            def getheader(self, name):
                return None

        def request(host, port, method, path, headers, body=None, **kwargs):
            calls.append((host, port, method, path))
            return Response()

        provider._make_https_request = request

        self.assertEqual(provider._list_models_fallback(), ["deepseek-live-model"])
        self.assertEqual(calls[0][2:], ("GET", "/models"))

    def test_openrouter_and_moonshot_are_registered(self):
        self.assertIn("openrouter", ProviderRegistry._providers)
        self.assertIn("moonshot", ProviderRegistry._providers)
        self.assertIn("openrouter", ProviderRegistry.get_compatible_providers())
        self.assertIn("moonshot", ProviderRegistry.get_compatible_providers())

    def test_openrouter_models_use_their_live_endpoint(self):
        provider = ProviderRegistry.create(
            "openrouter",
            api_key="test",
            model="anthropic/claude-sonnet-4-5",
            extra_config={"provider_name": "openrouter"},
        )
        calls = []

        class Response:
            status = 200

            def read(self):
                return json.dumps({"data": [{"id": "openrouter-live-model"}]}).encode()

            def close(self):
                pass

            def getheader(self, name):
                return None

        def request(host, port, method, path, headers, body=None, **kwargs):
            calls.append((host, port, method, path))
            return Response()

        provider._make_https_request = request

        self.assertEqual(provider._list_models_fallback(), ["openrouter-live-model"])
        self.assertEqual(calls[0][2:], ("GET", "/api/v1/models"))
        self.assertEqual(calls[0][0], "openrouter.ai")

    def test_http_errors_keep_provider_details_for_display(self):
        provider = ProviderRegistry.create(
            "openrouter",
            api_key="test",
            model="test-model",
            extra_config={"provider_name": "openrouter"},
        )

        class Response:
            status = 400

            def read(self):
                return b'{"error":"full provider detail"}'

            def close(self):
                pass

            def getheader(self, name, default=None):
                return "application/json"

        with self.assertRaisesRegex(Exception, "full provider detail"):
            provider._raise_for_http_error(Response(), lambda *_args, **_kwargs: None)

    def test_model_metadata_controls_native_tool_support(self):
        provider = ProviderRegistry.create(
            "openrouter",
            api_key="test",
            model="qwen/qwen2.5-coder-32b-instruct",
            extra_config={"provider_name": "openrouter"},
        )
        OpenAICompatibleProvider._MODEL_CAPABILITIES[
            ("openrouter", "qwen/qwen2.5-coder-32b-instruct")
        ] = {"temperature", "response_format"}

        self.assertFalse(provider.supports_tools())
        self.assertEqual(provider.get_tool_calling_mode(), "text")

        OpenAICompatibleProvider._MODEL_CAPABILITIES[
            ("openrouter", "qwen/qwen2.5-coder-32b-instruct")
        ] = {"temperature", "tools"}
        self.assertTrue(provider.supports_tools())
        self.assertEqual(provider.get_tool_calling_mode(), "native")

    def test_local_openai_compatible_model_metadata_controls_tool_support(self):
        for provider_name in ("ollama", "lm-studio", "llamafile"):
            provider = ProviderRegistry.create(
                provider_name,
                api_key="",
                model="local-model",
                extra_config={"provider_name": provider_name},
            )
            OpenAICompatibleProvider._MODEL_CAPABILITIES[
                (provider_name, "local-model")
            ] = {"temperature"}
            self.assertFalse(provider.supports_tools(), provider_name)
            self.assertEqual(provider.get_tool_calling_mode(), "text", provider_name)

            OpenAICompatibleProvider._MODEL_CAPABILITIES[
                (provider_name, "local-model")
            ] = {"temperature", "tools"}
            self.assertTrue(provider.supports_tools(), provider_name)
            self.assertEqual(provider.get_tool_calling_mode(), "native", provider_name)

    def test_text_messages_retain_string_content_for_openrouter(self):
        provider = ProviderRegistry.create(
            "openrouter",
            api_key="test",
            model="qwen/qwen2.5-coder-32b-instruct",
            extra_config={"provider_name": "openrouter"},
        )
        formatted = provider._format_messages([
            {"role": "system", "content": "system"},
            {"role": "user", "content": "hello"},
        ])

        self.assertEqual(formatted[0]["content"], "system")
        self.assertEqual(formatted[1]["content"], "hello")

    def test_text_only_parts_are_flattened_to_string(self):
        provider = ProviderRegistry.create(
            "openrouter",
            api_key="test",
            model="openai/gpt-4o",
            extra_config={"provider_name": "openrouter"},
        )
        formatted = provider._format_messages([
            {"role": "system", "content": "system"},
            {"role": "user", "content": [{"type": "text", "text": "hello"}]},
        ])

        self.assertEqual(formatted[0]["content"], "system")
        self.assertEqual(formatted[1]["content"], "hello")

    def test_openrouter_transport_preserves_normalized_messages(self):
        provider = ProviderRegistry.create(
            "openrouter",
            api_key="test",
            model="openai/gpt-4o",
            extra_config={"provider_name": "openrouter"},
        )
        normalized = provider._normalize_openrouter_messages([
            {"role": "system", "content": "system"},
            {"role": "user", "content": "hello"},
        ])
        self.assertEqual(normalized[0]["content"], "system")
        self.assertEqual(normalized[1]["content"], "hello")

    def test_openrouter_loads_capabilities_for_selected_model_when_not_cached(self):
        provider = ProviderRegistry.create(
            "openrouter",
            api_key="test",
            model="qwen/qwen2.5-coder-32b-instruct",
            extra_config={"provider_name": "openrouter"},
        )
        calls = []

        class Response:
            status = 200

            def read(self):
                return json.dumps({
                    "data": [{
                        "id": "qwen/qwen2.5-coder-32b-instruct",
                        "supported_parameters": ["temperature", "response_format"],
                    }]
                }).encode()

            def close(self):
                pass

        def request(host, port, method, path, headers, body=None, **kwargs):
            calls.append((method, path))
            return Response()

        provider._make_https_request = request

        self.assertFalse(provider.supports_tools())
        self.assertEqual(calls[0][1], "/api/v1/models")

    def test_moonshot_models_use_their_live_endpoint(self):
        provider = ProviderRegistry.create(
            "moonshot",
            api_key="test",
            model="kimi-k2.6",
            extra_config={"provider_name": "moonshot"},
        )
        calls = []

        class Response:
            status = 200

            def read(self):
                return json.dumps({"data": [{"id": "moonshot-live-model"}]}).encode()

            def close(self):
                pass

            def getheader(self, name):
                return None

        def request(host, port, method, path, headers, body=None, **kwargs):
            calls.append((host, port, method, path))
            return Response()

        provider._make_https_request = request

        self.assertEqual(provider._list_models_fallback(), ["moonshot-live-model"])
        self.assertEqual(calls[0][2:], ("GET", "/v1/models"))
        self.assertEqual(calls[0][0], "api.moonshot.ai")



    def test_openai_compatible_formats_image_messages(self):
        provider = ProviderRegistry.create(
            "openai",
            api_key="test",
            model="gpt-4o",
            extra_config={"provider_name": "openai"}
        )
        
        raw_messages = [
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": "What is this?"},
                    {"type": "image", "mime_type": "image/png", "data": "base64data", "path": "test.png"}
                ]
            }
        ]
        
        formatted = provider._format_messages(raw_messages)
        content = formatted[0]["content"]
        
        self.assertEqual(len(content), 2)
        self.assertEqual(content[0]["type"], "text")
        self.assertEqual(content[1]["type"], "image_url")
        self.assertEqual(content[1]["image_url"]["url"], "data:image/png;base64,base64data")

    def test_gemini_provider_reports_image_support_for_gemini_and_gemma(self):
        gemini = ProviderRegistry.create(
            "gemini",
            api_key="test",
            model="gemini-2.5-flash",
            extra_config={"provider_name": "gemini"}
        )
        gemma = ProviderRegistry.create(
            "gemini",
            api_key="test",
            model="gemma-4-26b-a4b-it",
            extra_config={"provider_name": "gemini"}
        )

        self.assertTrue(gemini.supports_images())
        self.assertTrue(gemma.supports_images())



    def test_anthropic_prompt_caching_payload(self):
        from Limitcode.providers.anthropic import AnthropicProvider
        import json
        from unittest.mock import Mock

        provider = ProviderRegistry.create(
            "anthropic",
            api_key="test-key",
            model="claude-sonnet-4-6",
            extra_config={"provider_name": "anthropic"}
        )

        self.assertIsInstance(provider, AnthropicProvider)

        # Mock _make_https_request to capture the body/payload sent
        captured_payloads = []

        def mock_make_https_request(host, port, method, path, headers, body=None):
            if body:
                captured_payloads.append(json.loads(body))
            # Return a mock response that can be iterated or read
            mock_resp = Mock()
            mock_resp.status = 200
            mock_resp.read.return_value = b'{"data": []}'
            mock_resp.readline.return_value = b''
            mock_resp.close = lambda: None
            mock_resp.__iter__ = lambda self: iter([])
            return mock_resp

        provider._make_https_request = mock_make_https_request

        # Test create_message
        list(provider.create_message(
            system_prompt="system test",
            messages=[{"role": "user", "content": "hello"}],
            max_tokens=100,
            temperature=0.5
        ))

        self.assertEqual(len(captured_payloads), 1)
        self.assertEqual(captured_payloads[0]["cache_control"], {"type": "ephemeral"})
        self.assertEqual(captured_payloads[0]["model"], "claude-sonnet-4-6")

        # Test create_message_with_tools
        captured_payloads.clear()
        provider.create_message_with_tools(
            system_prompt="system test with tools",
            messages=[{"role": "user", "content": "hello"}],
            tools=[{
                "type": "function",
                "function": {
                    "name": "test_tool",
                    "description": "test desc",
                    "parameters": {"type": "object", "properties": {}}
                }
            }],
            max_tokens=100,
            temperature=0.5
        )

        self.assertEqual(len(captured_payloads), 1)
        self.assertEqual(captured_payloads[0]["cache_control"], {"type": "ephemeral"})
        self.assertEqual(captured_payloads[0]["tools"][0]["name"], "test_tool")

    def test_anthropic_preserves_native_tool_schemas(self):
        from Limitcode.tools.tool_schemas import get_tools_for_provider
        from Limitcode.providers.anthropic import AnthropicProvider
        from unittest.mock import Mock

        provider = ProviderRegistry.create(
            "anthropic",
            api_key="test-key",
            model="claude-sonnet-4-6",
            extra_config={"provider_name": "anthropic"}
        )

        captured_payloads = []

        def mock_make_https_request(host, port, method, path, headers, body=None):
            if body:
                captured_payloads.append(json.loads(body))
            mock_resp = Mock()
            mock_resp.status = 200
            mock_resp.read.return_value = b'{"data": []}'
            mock_resp.readline.return_value = b''
            mock_resp.close = lambda: None
            mock_resp.__iter__ = lambda self: iter([])
            return mock_resp

        provider._make_https_request = mock_make_https_request

        # Native tools generated for Anthropic provider
        tools = get_tools_for_provider("anthropic")
        self.assertTrue(len(tools) >= 3)
        self.assertNotIn("type", tools[0])

        provider.create_message_with_tools(
            system_prompt="system test with native tools",
            messages=[{"role": "user", "content": "hello"}],
            tools=tools,
            max_tokens=100,
            temperature=0.5
        )

        self.assertEqual(len(captured_payloads), 1)
        sent_tools = captured_payloads[0].get("tools", [])
        self.assertEqual(len(sent_tools), len(tools))
        sent_names = [t["name"] for t in sent_tools]
        self.assertIn("read_file", sent_names)
        self.assertIn("write_to_file", sent_names)
        self.assertIn("edit_file", sent_names)
        for t in sent_tools:
            self.assertIn("input_schema", t)

    def _make_anthropic_with_error_response(self, status, body):
        from unittest.mock import Mock

        provider = ProviderRegistry.create(
            "anthropic",
            api_key="bad-key",
            model="claude-sonnet-4-6",
            extra_config={"provider_name": "anthropic"},
        )
        mock_resp = Mock()
        mock_resp.status = status
        mock_resp.read.return_value = body
        mock_resp.close = lambda: None
        provider._make_https_request = lambda *a, **k: mock_resp
        return provider

    def _openai_stream(self, lines):
        class Stream:
            status = 200

            def read(self):
                return b""

            def close(self):
                pass

            def __iter__(self):
                return iter(lines)

        provider = ProviderRegistry.create(
            "deepseek",
            api_key="test",
            model="deepseek-chat",
            extra_config={"provider_name": "deepseek"},
        )
        provider._make_https_request = lambda *a, **k: Stream()
        return provider

    def _chunk(self, text="", finish=None):
        choice = {"delta": {"content": text}}
        if finish:
            choice["finish_reason"] = finish
        return b"data: " + json.dumps({"choices": [choice]}).encode() + b"\n"

    def _run_stream(self, provider):
        seen = []
        result = provider.create_message_with_tools(
            system_prompt="s",
            messages=[{"role": "user", "content": "hi"}],
            tools=[],
            on_text_chunk=seen.append,
        )
        return result, seen

    def test_stream_cut_off_without_finish_raises_connection_error(self):
        provider = self._openai_stream([self._chunk("partial ans")])

        with self.assertRaises(ConnectionError):
            self._run_stream(provider)

    def test_stream_with_finish_reason_or_done_is_complete(self):
        for tail in ([self._chunk("end", finish="stop")], [self._chunk("end"), b"data: [DONE]\n"]):
            provider = self._openai_stream([self._chunk("a ")] + tail)

            result, seen = self._run_stream(provider)

            self.assertEqual(result.content, "a end")
            self.assertEqual(seen, ["a ", "end"])

    def test_stream_cancelled_midway_is_not_an_error(self):
        provider = self._openai_stream([self._chunk("a "), self._chunk("b")])

        result = provider.create_message_with_tools(
            system_prompt="s",
            messages=[{"role": "user", "content": "hi"}],
            tools=[],
            on_cancel=lambda: True,
        )

        self.assertEqual(result.content, "")

    def test_anthropic_auth_error_raises_credits_error(self):
        from Limitcode.providers.base import CreditsError

        provider = self._make_anthropic_with_error_response(
            401,
            b'{"type":"error","error":{"type":"authentication_error","message":"invalid x-api-key"}}',
        )
        with self.assertRaises(CreditsError) as ctx:
            provider.create_message_with_tools(
                system_prompt="s",
                messages=[{"role": "user", "content": "hi"}],
                tools=[],
            )
        self.assertIn("invalid x-api-key", str(ctx.exception))

    def test_anthropic_rate_limit_raises_rate_limit_error(self):
        from Limitcode.providers.base import RateLimitError

        provider = self._make_anthropic_with_error_response(
            429,
            b'{"type":"error","error":{"type":"rate_limit_error","message":"slow down"}}',
        )
        with self.assertRaises(RateLimitError):
            provider.create_message_with_tools(
                system_prompt="s",
                messages=[{"role": "user", "content": "hi"}],
                tools=[],
            )

    def test_anthropic_simple_stream_surfaces_auth_error(self):
        from Limitcode.providers.base import CreditsError

        provider = self._make_anthropic_with_error_response(
            403,
            b'{"type":"error","error":{"type":"permission_error","message":"forbidden"}}',
        )
        with self.assertRaises(CreditsError):
            list(provider.create_message(
                system_prompt="s",
                messages=[{"role": "user", "content": "hi"}],
            ))


class ReasoningEffortTest(unittest.TestCase):
    """The reasoning_effort setting maps to each provider's own API knob
    and is never sent to models that would reject it."""

    def setUp(self):
        sublime._settings_store.clear()
        ProviderRegistry._providers.clear()
        ProviderRegistry.initialize()

    def _capture_payload(self, provider):
        from unittest.mock import Mock
        captured = []

        def fake_request(host, port, method, path, headers, body=None, timeout=120):
            if body:
                captured.append(json.loads(body))
            resp = Mock()
            resp.status = 200
            resp.read.return_value = b"{}"
            resp.readline.return_value = b""
            resp.close = lambda: None
            resp.__iter__ = lambda self: iter([])
            return resp

        provider._make_https_request = fake_request
        return captured

    def test_anthropic_effort_applied_on_supported_model(self):
        sublime._settings_store["reasoning_effort"] = "high"
        provider = ProviderRegistry.create(
            "anthropic", api_key="k", model="claude-sonnet-4-6",
            extra_config={"provider_name": "anthropic"})
        captured = self._capture_payload(provider)

        provider.create_message_with_tools(
            system_prompt="s", messages=[{"role": "user", "content": "hi"}], tools=[])

        self.assertEqual(captured[0]["output_config"], {"effort": "high"})

    def test_anthropic_effort_skipped_when_off_or_unsupported_model(self):
        provider = ProviderRegistry.create(
            "anthropic", api_key="k", model="claude-sonnet-4-6",
            extra_config={"provider_name": "anthropic"})
        captured = self._capture_payload(provider)
        provider.create_message_with_tools(
            system_prompt="s", messages=[{"role": "user", "content": "hi"}], tools=[])
        self.assertNotIn("output_config", captured[0])

        sublime._settings_store["reasoning_effort"] = "high"
        provider = ProviderRegistry.create(
            "anthropic", api_key="k", model="claude-haiku-4-5",
            extra_config={"provider_name": "anthropic"})
        captured = self._capture_payload(provider)
        provider.create_message_with_tools(
            system_prompt="s", messages=[{"role": "user", "content": "hi"}], tools=[])
        self.assertNotIn("output_config", captured[0],
                         "haiku does not accept the effort parameter")

    def test_openai_effort_only_for_reasoning_models(self):
        sublime._settings_store["reasoning_effort"] = "low"

        reasoning = ProviderRegistry.create(
            "openai", api_key="k", model="gpt-5.2",
            extra_config={"provider_name": "openai"})
        payload = {"model": "gpt-5.2", "temperature": 0.7}
        reasoning._apply_provider_payload_options(payload)
        self.assertEqual(payload["reasoning_effort"], "low")

        classic = ProviderRegistry.create(
            "openai", api_key="k", model="gpt-4o",
            extra_config={"provider_name": "openai"})
        payload = {"model": "gpt-4o", "temperature": 0.7}
        classic._apply_provider_payload_options(payload)
        self.assertNotIn("reasoning_effort", payload)

        other = ProviderRegistry.create(
            "deepseek", api_key="k", model="deepseek-chat",
            extra_config={"provider_name": "deepseek"})
        payload = {"model": "gpt-5.2", "temperature": 0.7}
        other._apply_provider_payload_options(payload)
        self.assertNotIn("reasoning_effort", payload,
                         "only the openai provider gets reasoning_effort")

    def test_deepseek_v4_models_get_thinking_and_user_effort(self):
        effort_cases = {
            "off": None,
            "low": "high",
            "medium": "high",
            "high": "high",
        }

        for effort, expected in effort_cases.items():
            sublime._settings_store["reasoning_effort"] = effort
            for model in ("deepseek-v4-flash", "deepseek-v4-pro", "deepseek-reasoner"):
                provider = ProviderRegistry.create(
                    "deepseek", api_key="k", model=model,
                    extra_config={"provider_name": "deepseek"})
                payload = {"model": model, "temperature": 0.7, "top_p": 0.9}
                provider._apply_provider_payload_options(payload)
                self.assertEqual(payload.get("thinking"), {"type": "enabled"}, model)
                self.assertEqual(payload.get("reasoning_effort"), expected, (effort, model))
                self.assertNotIn("temperature", payload)
                self.assertNotIn("top_p", payload)

        # Non-thinking legacy model stays untouched
        provider = ProviderRegistry.create(
            "deepseek", api_key="k", model="deepseek-chat",
            extra_config={"provider_name": "deepseek"})
        payload = {"model": "deepseek-chat", "temperature": 0.7}
        provider._apply_provider_payload_options(payload)
        self.assertNotIn("thinking", payload)

    def test_gemini_effort_sets_thinking_budget_on_supported_models(self):
        sublime._settings_store["reasoning_effort"] = "high"
        provider = ProviderRegistry.create(
            "gemini", api_key="k", model="gemini-2.5-pro",
            extra_config={"provider_name": "gemini"})

        payload = {"generationConfig": {"maxOutputTokens": 100}}
        provider._apply_reasoning_effort(payload)
        self.assertEqual(
            payload["generationConfig"]["thinkingConfig"], {"thinkingBudget": 24576})

        old = ProviderRegistry.create(
            "gemini", api_key="k", model="gemini-1.5-pro",
            extra_config={"provider_name": "gemini"})
        payload = {"generationConfig": {"maxOutputTokens": 100}}
        old._apply_reasoning_effort(payload)
        self.assertNotIn("thinkingConfig", payload["generationConfig"])



    def test_invalid_setting_values_mean_off(self):
        from Limitcode.providers.base import BaseProvider
        for value in ("off", "", None, "ultra", 42):
            sublime._settings_store["reasoning_effort"] = value
            provider = ProviderRegistry.create(
                "anthropic", api_key="k", model="claude-sonnet-4-6",
                extra_config={"provider_name": "anthropic"})
            self.assertIsNone(provider.get_reasoning_effort(), repr(value))


    def test_llamafile_provider_setup_and_url_normalization(self):
        # 1. Default configuration without API key
        sublime._settings_store.clear()
        sublime._settings_store["default_provider"] = "llamafile"
        sublime._settings_store["default_model"] = "Mistral-7B-Instruct-v0.3.IQ3_XS.gguf"
        self.assertTrue(is_provider_configured("llamafile"))

        provider = get_provider("llamafile")
        self.assertEqual(provider.base_url, "http://127.0.0.1:8080")
        host, port, api_path = provider._build_api_path()
        self.assertEqual((host, port, api_path), ("127.0.0.1", 8080, "/v1/chat/completions"))

        # 2. Base URL with /v1 does not duplicate path
        provider_v1 = ProviderRegistry.create(
            "llamafile",
            api_key="",
            model="Mistral-7B",
            base_url="http://127.0.0.1:8080/v1",
            extra_config={"provider_name": "llamafile"}
        )
        host, port, api_path = provider_v1._build_api_path()
        self.assertEqual((host, port, api_path), ("127.0.0.1", 8080, "/v1/chat/completions"))

        # 3. Base URL with /v1 for openai does not duplicate path
        provider_openai_v1 = ProviderRegistry.create(
            "openai",
            api_key="test-key",
            model="gpt-6.2-sol",
            base_url="http://127.0.0.1:8080/v1",
            extra_config={"provider_name": "openai"}
        )
        host, port, api_path = provider_openai_v1._build_api_path()
        self.assertEqual((host, port, api_path), ("127.0.0.1", 8080, "/v1/responses"))

    def test_openai_responses_provider_payload_and_stream(self):
        sublime._settings_store.clear()
        sublime._settings_store["reasoning_effort"] = "medium"
        provider = ProviderRegistry.create(
            "openai",
            api_key="test-key",
            model="gpt-6.2-sol",
            extra_config={"provider_name": "openai"},
        )
        captured = {}
        sse_lines = [
            b'data: {"type":"response.output_text.delta","delta":"Hello "}\n',
            b'data: {"type":"response.output_text.delta","delta":"world"}\n',
            b'data: {"type":"response.output_item.added","item":{"type":"function_call","id":"fc_1","call_id":"call_1","name":"read_file","arguments":""}}\n',
            b'data: {"type":"response.function_call_arguments.delta","item_id":"fc_1","delta":"{\\"path\\":\\"a.py\\"}"}\n',
            b'data: {"type":"response.output_item.done","item":{"type":"function_call","id":"fc_1","call_id":"call_1","name":"read_file","arguments":"{\\"path\\":\\"a.py\\"}"}}\n',
            b'data: {"type":"response.completed","response":{"status":"completed","usage":{"input_tokens":10,"output_tokens":5}}}\n',
        ]

        class Stream:
            status = 200
            def read(self): return b""
            def close(self): pass
            def __iter__(self): return iter(sse_lines)

        def mock_request(host, port, method, path, headers, body=None, **kwargs):
            captured["host"] = host
            captured["path"] = path
            captured["payload"] = json.loads(body)
            return Stream()

        provider._make_https_request = mock_request
        chunks = []
        result = provider.create_message_with_tools(
            system_prompt="You are helpful.",
            messages=[{"role": "user", "content": "Read a.py"}],
            tools=[{"type": "function", "function": {"name": "read_file", "description": "Read", "parameters": {"type": "object"}}}],
            max_tokens=4096,
            on_text_chunk=chunks.append,
        )

        self.assertEqual(captured["host"], "api.openai.com")
        self.assertEqual(captured["path"], "/v1/responses")
        self.assertEqual(captured["payload"]["max_output_tokens"], 4096)
        self.assertNotIn("max_tokens", captured["payload"])
        self.assertEqual(captured["payload"]["reasoning"], {"effort": "medium"})
        self.assertEqual(result.content, "Hello world")
        self.assertEqual(chunks, ["Hello ", "world"])
        self.assertTrue(result.has_tool_calls)
        self.assertEqual(result.tool_calls[0].name, "read_file")
        self.assertEqual(result.tool_calls[0].arguments, {"path": "a.py"})

    def test_xai_provider_registration_and_endpoints(self):
        self.assertIn("xai", ProviderRegistry.get_provider_names())
        provider = ProviderRegistry.create(
            "xai",
            api_key="xai-test-key",
            model="grok-4.7",
            extra_config={"provider_name": "xai"},
        )
        host, port, api_path = provider._build_api_path()
        self.assertEqual((host, port, api_path), ("api.x.ai", 443, "/v1/responses"))

        calls = []

        class Response:
            status = 200
            def read(self):
                return json.dumps({"data": [{"id": "grok-4.7"}, {"id": "grok-3"}]}).encode()
            def close(self):
                pass
            def getheader(self, name):
                return None

        def mock_request(host, port, method, path, headers, body=None, **kwargs):
            calls.append((host, port, method, path, headers.get("Authorization")))
            return Response()

        provider._make_https_request = mock_request
        models = provider.list_models()
        self.assertEqual(models, ["grok-3", "grok-4.7"])
        self.assertEqual(calls[0], ("api.x.ai", 443, "GET", "/v1/models", "Bearer xai-test-key"))

    def test_xai_falls_back_to_api_grok_com_when_primary_host_fails(self):
        provider = ProviderRegistry.create(
            "xai",
            api_key="xai-test-key",
            model="grok-4.7",
            extra_config={"provider_name": "xai"},
        )
        hosts_tried = []

        class Stream:
            status = 200
            def read(self): return b""
            def close(self): pass
            def __iter__(self):
                return iter([
                    b'data: {"type":"response.output_text.delta","delta":"ok from grok"}\n',
                    b'data: {"type":"response.completed","response":{"status":"completed"}}\n',
                ])

        def mock_request(host, port, method, path, headers, body=None, **kwargs):
            hosts_tried.append((host, method, path))
            if host == "api.x.ai":
                raise ConnectionError("api.x.ai unreachable")
            return Stream()

        provider._make_https_request = mock_request
        result = provider.create_message_with_tools(
            system_prompt="sys",
            messages=[{"role": "user", "content": "hi"}],
            tools=[],
        )
        self.assertEqual(result.content, "ok from grok")
        self.assertEqual(
            hosts_tried,
            [
                ("api.x.ai", "POST", "/v1/responses"),
                ("api.grok.com", "POST", "/v1/responses"),
            ],
        )

    def test_xai_custom_base_url_does_not_fallback(self):
        provider = ProviderRegistry.create(
            "xai",
            api_key="xai-test-key",
            model="grok-4.7",
            base_url="https://proxy.example.com/v1",
            extra_config={"provider_name": "xai"},
        )
        hosts_tried = []

        def mock_request(host, port, method, path, headers, body=None, **kwargs):
            hosts_tried.append(host)
            raise ConnectionError("proxy down")

        provider._make_https_request = mock_request
        with self.assertRaises(ConnectionError):
            provider.create_message_with_tools(
                system_prompt="sys",
                messages=[{"role": "user", "content": "hi"}],
                tools=[],
            )
        self.assertEqual(hosts_tried, ["proxy.example.com"])


if __name__ == "__main__":
    unittest.main()
