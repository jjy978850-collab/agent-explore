"""Core unit tests (stdlib unittest, no network, no API keys).

Run: python3 -m unittest discover -s tests
"""
import copy
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from agent import card_maker, config as cfg_mod  # noqa: E402
from agent.store import load_json, save_json  # noqa: E402


def set_config(**overrides):
    cfg = copy.deepcopy(cfg_mod._DEFAULTS)
    cfg.update(overrides)
    cfg_mod._config = cfg
    return cfg


class ClusterEventsTest(unittest.TestCase):
    def tearDown(self):
        cfg_mod._config = None

    def test_same_event_merges(self):
        set_config(event_cluster_threshold=0.35)
        results = [
            {"title": "OpenAI 发布新一代大模型 GPT-6", "content": "OpenAI 今日发布 GPT-6，推理能力大幅提升", "url": "https://a.example/1"},
            {"title": "GPT-6 发布：OpenAI 新一代大模型亮相", "content": "OpenAI 发布新一代大模型 GPT-6，推理能力提升明显", "url": "https://b.example/2"},
        ]
        self.assertEqual(len(card_maker._cluster_events(results)), 1)

    def test_different_events_stay_separate(self):
        set_config(event_cluster_threshold=0.35)
        results = [
            {"title": "OpenAI 发布新一代大模型", "content": "大模型推理能力提升", "url": "https://a.example/1"},
            {"title": "英伟达发布新款显卡", "content": "游戏性能提升，售价公布", "url": "https://b.example/2"},
            {"title": "苹果发布新款手机", "content": "屏幕升级，电池续航增加", "url": "https://c.example/3"},
        ]
        self.assertEqual(len(card_maker._cluster_events(results)), 3)

    def test_threshold_is_configurable(self):
        results = [
            {"title": "大模型发布新版本", "content": "性能提升", "url": "https://a.example/1"},
            {"title": "大模型发布新功能", "content": "性能优化", "url": "https://b.example/2"},
        ]
        set_config(event_cluster_threshold=0.0)
        self.assertEqual(len(card_maker._cluster_events(results)), 1)
        set_config(event_cluster_threshold=0.99)
        self.assertEqual(len(card_maker._cluster_events(results)), 2)


class ConfigValidationTest(unittest.TestCase):
    def valid(self):
        return copy.deepcopy(cfg_mod._DEFAULTS)

    def test_defaults_are_valid(self):
        cfg_mod._validate(self.valid())

    def test_bad_port_rejected_with_key_name(self):
        cfg = self.valid()
        cfg["server_port"] = "eighty-eighty"
        with self.assertRaisesRegex(ValueError, "server_port"):
            cfg_mod._validate(cfg)

    def test_out_of_range_threshold_rejected(self):
        cfg = self.valid()
        cfg["event_cluster_threshold"] = 2.5
        with self.assertRaisesRegex(ValueError, "event_cluster_threshold"):
            cfg_mod._validate(cfg)

    def test_preference_files_must_be_string_list(self):
        cfg = self.valid()
        cfg["preference_files"] = "user_preferences.md"
        with self.assertRaisesRegex(ValueError, "preference_files"):
            cfg_mod._validate(cfg)


class StoreTest(unittest.TestCase):
    def test_roundtrip_and_missing_file(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "sub", "cards.json")
            self.assertEqual(load_json(path, []), [])
            save_json(path, [{"title": "中文标题"}])
            self.assertEqual(load_json(path, []), [{"title": "中文标题"}])

    def test_corrupt_file_returns_default(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "bad.json")
            with open(path, "w", encoding="utf-8") as f:
                f.write("{not json")
            self.assertEqual(load_json(path, []), [])


if __name__ == "__main__":
    unittest.main()
