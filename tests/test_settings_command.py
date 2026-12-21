import sys
import types
import unittest

from tests.package_loader import load_limitcode_package
from tests.sublime_stub import install_sublime_stub


install_sublime_stub()

sublime_plugin = types.ModuleType("sublime_plugin")
sublime_plugin.WindowCommand = type("WindowCommand", (), {})
sublime_plugin.TextCommand = type("TextCommand", (), {})
sys.modules["sublime_plugin"] = sublime_plugin

load_limitcode_package()
from Limitcode.lib.commands import (
    LimitcodeDecreaseChatFontSizeCommand,
    LimitcodeIncreaseChatFontSizeCommand,
    LimitcodeOpenKeyBindingsCommand,
    LimitcodeOpenSettingsCommand,
    LimitcodeResetChatFontSizeCommand,
)


class SettingsCommandTest(unittest.TestCase):
    class ViewSettings:
        def __init__(self, values=None):
            self.values = values or {}

        def get(self, key, default=None):
            return self.values.get(key, default)

        def set(self, key, value):
            self.values[key] = value

        def erase(self, key):
            self.values.pop(key, None)

    class ChatView:
        def __init__(self, values=None):
            self._settings = SettingsCommandTest.ViewSettings(values)

        def settings(self):
            return self._settings

    def command_with_chat_view(self, command_class, values=None):
        command = command_class()
        command.view = self.ChatView(values)
        return command

    def test_config_opens_user_override_through_edit_settings(self):
        class Window:
            def __init__(self):
                self.calls = []

            def run_command(self, name, args=None):
                self.calls.append((name, args))

        window = Window()
        command = LimitcodeOpenSettingsCommand()
        command.window = window

        command.run()

        self.assertEqual(window.calls, [(
            "edit_settings",
            {
                "base_file": "${packages}/Limitcode/Limitcode.sublime-settings",
                "default": "{\n}\n",
            },
        )])

    def test_key_bindings_open_user_override_through_edit_settings(self):
        class Window:
            def __init__(self):
                self.calls = []

            def run_command(self, name, args=None):
                self.calls.append((name, args))

        window = Window()
        command = LimitcodeOpenKeyBindingsCommand()
        command.window = window

        command.run()

        self.assertEqual(window.calls, [(
            "edit_settings",
            {
                "base_file": "${packages}/Limitcode/Default.sublime-keymap",
                "default": "[\n]\n",
            },
        )])

    def test_chat_font_commands_only_change_chat_view_font_size(self):
        settings_store = {"chat_font_size": "auto"}
        install_sublime_stub(settings_store)

        increase = self.command_with_chat_view(
            LimitcodeIncreaseChatFontSizeCommand,
            {"limitcode_chat_view": True, "font_size": 13},
        )
        increase.run(None)

        self.assertEqual(settings_store["chat_font_size"], 14)
        self.assertEqual(increase.view.settings().get("font_size"), 14)

        decrease = self.command_with_chat_view(
            LimitcodeDecreaseChatFontSizeCommand,
            {"limitcode_chat_view": True, "font_size": 14},
        )
        decrease.run(None)
        self.assertEqual(settings_store["chat_font_size"], 13)
        self.assertEqual(decrease.view.settings().get("font_size"), 13)

        reset = self.command_with_chat_view(
            LimitcodeResetChatFontSizeCommand,
            {"limitcode_chat_view": True, "font_size": 13},
        )
        reset.run(None)
        self.assertEqual(settings_store["chat_font_size"], "auto")
        self.assertIsNone(reset.view.settings().get("font_size"))

    def test_chat_font_commands_are_disabled_outside_chat_view(self):
        command = self.command_with_chat_view(
            LimitcodeIncreaseChatFontSizeCommand,
            {"limitcode_chat_view": False, "font_size": 13},
        )

        self.assertFalse(command.is_enabled())


class ModelFetchAndApiKeyFlowTest(unittest.TestCase):
    def setUp(self):
        import Limitcode.lib.commands as commands_mod
        self.commands_mod = commands_mod
        with commands_mod._CACHE_LOCK:
            commands_mod._CACHED_MODELS.clear()
            commands_mod._CACHED_MODELS_TIMESTAMPS.clear()
            commands_mod._FETCH_IN_FLIGHT.clear()
            commands_mod._FETCH_FAILED.clear()
            commands_mod._FETCH_WAITERS.clear()

        class QuickPanelItem:
            def __init__(self, trigger, details=""):
                self.trigger = trigger
                self.details = details

        import sublime
        sublime.QuickPanelItem = QuickPanelItem

    def test_setup_api_key_triggers_immediate_model_fetch(self):
        settings_store = {"api_keys": {}}
        install_sublime_stub(settings_store)

        fetched = []
        orig_bg = self.commands_mod._run_in_background
        orig_fetch = self.commands_mod._fetch_and_cache_provider
        self.commands_mod._run_in_background = lambda fn: fn()
        self.commands_mod._fetch_and_cache_provider = lambda pid, on_complete=None: fetched.append(pid)

        class Window:
            def __init__(self):
                self.quick_panel = None
                self.input_panel = None

            def show_quick_panel(self, items, on_done):
                self.quick_panel = (items, on_done)

            def show_input_panel(self, caption, initial, on_done, on_change, on_cancel):
                self.input_panel = (caption, initial, on_done)

        try:
            import Limitcode.providers.provider_registry as reg_mod
            reg_mod.ProviderRegistry.initialize()

            window = Window()
            cmd = self.commands_mod.LimitcodeSetupApiKeyCommand()
            cmd.window = window
            cmd.run()

            providers, on_select = window.quick_panel
            or_idx = providers.index("openrouter")
            on_select(or_idx)

            _, _, on_key_entered = window.input_panel
            on_key_entered("  sk-or-test-123  ")

            self.assertEqual(settings_store["api_keys"]["openrouter"], "sk-or-test-123")
            self.assertEqual(fetched, ["openrouter"])
        finally:
            self.commands_mod._run_in_background = orig_bg
            self.commands_mod._fetch_and_cache_provider = orig_fetch

    def test_change_model_shows_fetching_placeholder_then_reopens_with_live_models(self):
        settings_store = {
            "api_keys": {"openrouter": "sk-or-test-123"},
            "default_provider": "openrouter",
            "default_model": "",
        }
        install_sublime_stub(settings_store)

        pending_tasks = []
        orig_bg = self.commands_mod._run_in_background
        orig_fetch = self.commands_mod._fetch_and_cache_provider
        self.commands_mod._run_in_background = lambda fn: pending_tasks.append(fn)

        def fake_fetch(pid, on_complete=None):
            self.commands_mod._set_cached_models(pid, ["openrouter/live-model-1", "openrouter/live-model-2"])
            if on_complete:
                on_complete()

        self.commands_mod._fetch_and_cache_provider = fake_fetch

        class Window:
            def __init__(self):
                self.panels = []

            def show_quick_panel(self, items, on_done):
                self.panels.append((items, on_done))

        try:
            window = Window()
            cmd = self.commands_mod.LimitcodeChangeModelCommand()
            cmd.window = window
            cmd.run()

            # 1st panel: shows "Fetching models..." placeholder, NO hardcoded fallback
            self.assertEqual(len(window.panels), 1)
            first_triggers = [i.trigger for i in window.panels[0][0]]
            self.assertTrue(any("Fetching models for OpenRouter" in t for t in first_triggers))
            self.assertFalse(any("anthropic/claude-sonnet-4-5" in t for t in first_triggers))

            # Complete background fetch -> panel auto-reopens with real models
            self.assertEqual(len(pending_tasks), 1)
            pending_tasks[0]()

            self.assertEqual(len(window.panels), 2)
            second_triggers = [i.trigger for i in window.panels[1][0]]
            self.assertTrue(any("openrouter/live-model-1" in t for t in second_triggers))
            self.assertFalse(any("Fetching models" in t for t in second_triggers))
        finally:
            self.commands_mod._run_in_background = orig_bg
            self.commands_mod._fetch_and_cache_provider = orig_fetch

    def test_change_model_falls_back_only_after_fetch_fails(self):
        settings_store = {
            "api_keys": {"openrouter": "sk-or-test-123"},
            "default_provider": "openrouter",
            "default_model": "",
        }
        install_sublime_stub(settings_store)

        pending_tasks = []
        orig_bg = self.commands_mod._run_in_background
        orig_fetch = self.commands_mod._fetch_and_cache_provider
        self.commands_mod._run_in_background = lambda fn: pending_tasks.append(fn)

        def fake_failed_fetch(pid, on_complete=None):
            with self.commands_mod._CACHE_LOCK:
                self.commands_mod._FETCH_FAILED.add(pid)
            if on_complete:
                on_complete()

        self.commands_mod._fetch_and_cache_provider = fake_failed_fetch

        class Window:
            def __init__(self):
                self.panels = []

            def show_quick_panel(self, items, on_done):
                self.panels.append((items, on_done))

        try:
            window = Window()
            cmd = self.commands_mod.LimitcodeChangeModelCommand()
            cmd.window = window
            cmd.run()

            # 1st panel shows Fetching placeholder
            self.assertEqual(len(window.panels), 1)
            # Trigger failed fetch -> reopens once with fallback models (and does NOT loop)
            pending_tasks[0]()

            self.assertEqual(len(window.panels), 2)
            second_triggers = [i.trigger for i in window.panels[1][0]]
            self.assertTrue(any("anthropic/claude-sonnet-4-5" in t for t in second_triggers))
        finally:
            self.commands_mod._run_in_background = orig_bg
            self.commands_mod._fetch_and_cache_provider = orig_fetch


if __name__ == "__main__":
    unittest.main()
