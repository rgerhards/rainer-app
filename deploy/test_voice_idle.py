"""Unit tests for the voice pilot's lazy, idle model lifecycle."""
import importlib.util
from pathlib import Path
import sys
import types
import unittest
from unittest.mock import MagicMock, patch


def load_voice_module():
    """Load the pilot without importing its optional ML runtime packages."""
    path = Path(__file__).with_name("voice_pilot.py")
    name = "_voice_pilot_idle_test"
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    fake_modules = {
        "av": MagicMock(),
        "numpy": MagicMock(),
        "faster_whisper": types.SimpleNamespace(WhisperModel=MagicMock()),
        "llama_cpp": types.SimpleNamespace(Llama=MagicMock()),
    }
    with patch.dict(sys.modules, fake_modules):
        spec.loader.exec_module(module)
    return module


voice_pilot = load_voice_module()
IdleModel = voice_pilot.IdleModel


class IdleModelTests(unittest.TestCase):
    def setUp(self):
        self.clock = 100.0
        self.monotonic = patch.object(voice_pilot.time, "monotonic", side_effect=lambda: self.clock)
        self.monotonic.start()
        self.addCleanup(self.monotonic.stop)

    def test_is_lazy_and_reuses_loaded_instance(self):
        instance = MagicMock()
        factory = MagicMock(return_value=instance)
        model = IdleModel(factory)

        factory.assert_not_called()
        self.assertIs(model.get(), instance)
        self.assertIs(model.get(), instance)
        factory.assert_called_once_with()

    def test_touch_prevents_expiry_until_ten_minutes_after_touch(self):
        instance, replacement = MagicMock(), MagicMock()
        factory = MagicMock(side_effect=[instance, replacement])
        model = IdleModel(factory)
        self.assertIs(model.get(), instance)

        self.clock = 699.0
        model.touch()
        self.clock = 1298.999
        model.expire()
        instance.close.assert_not_called()

        self.clock = 1299.0
        model.expire()
        instance.close.assert_called_once_with()
        self.assertIs(model.get(), replacement)
        factory.assert_has_calls([unittest.mock.call(), unittest.mock.call()])

    def test_models_expire_independently_and_expired_model_reloads(self):
        first_a, second_a, first_b, second_b = (MagicMock() for _ in range(4))
        factory_a = MagicMock(side_effect=[first_a, second_a])
        factory_b = MagicMock(side_effect=[first_b, second_b])
        model_a = IdleModel(factory_a)
        model_b = IdleModel(factory_b)
        self.assertIs(model_a.get(), first_a)
        self.assertIs(model_b.get(), first_b)

        self.clock = 500.0
        model_a.touch()
        self.clock = 700.0
        model_a.expire()
        model_b.expire()

        first_a.close.assert_not_called()
        first_b.close.assert_called_once_with()
        self.assertIs(model_a.get(), first_a)
        self.assertIs(model_b.get(), second_b)
        factory_a.assert_called_once_with()
        self.assertEqual(factory_b.call_count, 2)

    def test_expiring_instance_without_close_still_allows_reload(self):
        first = object()
        second = object()
        factory = MagicMock(side_effect=[first, second])
        model = IdleModel(factory)
        self.assertIs(model.get(), first)

        self.clock = 700.0
        model.expire()
        self.assertIs(model.get(), second)
        self.assertEqual(factory.call_count, 2)

    def test_keep_loaded_prevents_service_actions_from_expiring_models(self):
        whisper_instance, qwen_instance = MagicMock(), MagicMock()
        whisper_factory = MagicMock(return_value=whisper_instance)
        qwen_factory = MagicMock(return_value=qwen_instance)
        whisper = IdleModel(whisper_factory)
        qwen = IdleModel(qwen_factory)
        whisper.get()
        qwen.get()

        self.clock = 701.0
        with (patch.object(voice_pilot, "KEEP_LOADED", True),
              patch.object(voice_pilot, "whisper", whisper),
              patch.object(voice_pilot, "model", qwen)):
            voice_pilot.Server.service_actions(None)

        self.assertIs(whisper.get(), whisper_instance)
        self.assertIs(qwen.get(), qwen_instance)
        whisper_instance.close.assert_not_called()
        qwen_instance.close.assert_not_called()
        whisper_factory.assert_called_once_with()
        qwen_factory.assert_called_once_with()


if __name__ == "__main__":
    unittest.main()
