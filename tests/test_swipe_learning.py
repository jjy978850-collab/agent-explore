"""Swipe preference learning tests (stdlib unittest, no network, no API keys).

Run: python3 -m unittest discover -s tests
"""
import copy
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from agent import config as cfg_mod, swipe_learning  # noqa: E402

# 留下的卡：VR 主题 + 带个人建议的短表达
KEEP_CARD = {
    "id": "keep1",
    "title": "VR 头显新品发布",
    "summary": "新头显上市，价格降了。",
    "recommendation": "建议你先看这条，适合你现在的项目。",
    "tags": ["VR", "头显"],
    "keyword": "VR",
    "url": "https://example.com/vr",
}
# 滑走的卡：财经主题 + 中性长表达
SKIP_CARD = {
    "id": "skip1",
    "title": "某公司季度财报分析",
    "summary": "本季度营收同比变化，利润率与现金流数据如下。" * 12,
    "recommendation": "",
    "tags": ["财经", "财报"],
    "keyword": "财经",
    "url": "https://example.com/finance",
}
# 后续候选：与留下同主题/同风格 vs 与滑走同主题/同风格
VR_NEXT = dict(KEEP_CARD, id="vr2", title="VR 游戏开发入门", url="https://example.com/vr2")
FIN_NEXT = dict(SKIP_CARD, id="fin2", title="另一份财报", url="https://example.com/fin2")


def set_config(**overrides):
    cfg = copy.deepcopy(cfg_mod._DEFAULTS)
    cfg.update(overrides)
    cfg_mod._config = cfg
    return cfg


class SignalExtractionTest(unittest.TestCase):
    def test_topics_from_tags_and_keyword_deduped(self):
        self.assertEqual(swipe_learning.extract_topics(KEEP_CARD), ["vr", "头显"])

    def test_styles_distinguish_personal_short_from_neutral_long(self):
        keep_styles = swipe_learning.extract_styles(KEEP_CARD)
        skip_styles = swipe_learning.extract_styles(SKIP_CARD)
        self.assertIn("voice:personal", keep_styles)
        self.assertIn("length:short", keep_styles)
        self.assertIn("voice:neutral", skip_styles)
        self.assertIn("length:long", skip_styles)

    def test_action_aliases_and_invalid(self):
        self.assertEqual(swipe_learning.normalize_action("like"), "keep")
        self.assertEqual(swipe_learning.normalize_action("dismiss"), "skip")
        self.assertIsNone(swipe_learning.normalize_action("meh"))


class LearningTest(unittest.TestCase):
    def setUp(self):
        set_config()
        self.tmp = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.tmp.name, "swipe_preferences.json")

    def tearDown(self):
        cfg_mod._config = None
        self.tmp.cleanup()

    def test_no_history_keeps_original_order_and_zero_scores(self):
        cards = [FIN_NEXT, VR_NEXT]
        ranked = swipe_learning.rank_cards(
            cards, profile=swipe_learning.load_profile(self.path)
        )
        self.assertEqual([c["id"] for c in ranked], ["fin2", "vr2"])
        self.assertTrue(all(c["preference_score"] == 0.0 for c in ranked))
        self.assertEqual(swipe_learning.preference_prompt(
            swipe_learning.load_profile(self.path)), "")

    def test_keep_and_skip_produce_inspectable_weights(self):
        swipe_learning.record_swipe(KEEP_CARD, "keep", path=self.path)
        profile = swipe_learning.record_swipe(SKIP_CARD, "skip", path=self.path)
        self.assertEqual(profile["counts"], {"keep": 1, "skip": 1})
        self.assertGreater(profile["topics"]["vr"]["weight"], 0)
        self.assertLess(profile["topics"]["财经"]["weight"], 0)
        self.assertGreater(profile["styles"]["voice:personal"]["weight"], 0)
        self.assertLess(profile["styles"]["voice:neutral"]["weight"], 0)
        # 落盘可核查：重新读出来一致
        self.assertEqual(swipe_learning.load_profile(self.path), profile)

    def test_ranking_prefers_kept_topic_and_style(self):
        swipe_learning.record_swipe(KEEP_CARD, "keep", path=self.path)
        swipe_learning.record_swipe(SKIP_CARD, "skip", path=self.path)
        profile = swipe_learning.load_profile(self.path)
        ranked = swipe_learning.rank_cards([FIN_NEXT, VR_NEXT], profile=profile)
        self.assertEqual(ranked[0]["id"], "vr2")
        self.assertGreater(ranked[0]["preference_score"], 0)
        self.assertLess(ranked[1]["preference_score"], 0)

    def test_repeated_signals_strengthen_weight(self):
        swipe_learning.record_swipe(KEEP_CARD, "keep", path=self.path)
        once = swipe_learning.load_profile(self.path)["topics"]["vr"]["weight"]
        swipe_learning.record_swipe(KEEP_CARD, "keep", path=self.path)
        twice = swipe_learning.load_profile(self.path)["topics"]["vr"]["weight"]
        self.assertGreater(twice, once)

    def test_disabled_and_zero_strength_restore_original_order(self):
        swipe_learning.record_swipe(KEEP_CARD, "keep", path=self.path)
        profile = swipe_learning.load_profile(self.path)
        for cfg in (
            set_config(swipe_learning={"enabled": False, "strength": 1.0}),
            set_config(swipe_learning={"enabled": True, "strength": 0}),
        ):
            ranked = swipe_learning.rank_cards([FIN_NEXT, VR_NEXT], profile=profile, cfg=cfg)
            self.assertEqual([c["id"] for c in ranked], ["fin2", "vr2"])

    def test_corrupt_profile_falls_back_to_empty(self):
        with open(self.path, "w", encoding="utf-8") as f:
            f.write("{broken json")
        profile = swipe_learning.load_profile(self.path)
        self.assertFalse(swipe_learning.has_history(profile))
        ranked = swipe_learning.rank_cards([FIN_NEXT, VR_NEXT], profile=profile)
        self.assertEqual([c["id"] for c in ranked], ["fin2", "vr2"])

    def test_invalid_action_rejected(self):
        with self.assertRaises(ValueError):
            swipe_learning.record_swipe(KEEP_CARD, "meh", path=self.path)

    def test_prompt_summary_only_states_observed_signals(self):
        swipe_learning.record_swipe(KEEP_CARD, "keep", path=self.path)
        swipe_learning.record_swipe(SKIP_CARD, "skip", path=self.path)
        prompt = swipe_learning.preference_prompt(
            swipe_learning.load_profile(self.path))
        self.assertIn("vr", prompt)
        self.assertIn("财经", prompt)
        self.assertIn("带个人建议的表达", prompt)


class ConfigTest(unittest.TestCase):
    def tearDown(self):
        cfg_mod._config = None

    def test_swipe_learning_defaults_valid(self):
        cfg_mod._validate(copy.deepcopy(cfg_mod._DEFAULTS))

    def test_bad_strength_rejected_with_key_name(self):
        cfg = copy.deepcopy(cfg_mod._DEFAULTS)
        cfg["swipe_learning"] = {"enabled": True, "strength": 9}
        with self.assertRaisesRegex(ValueError, "swipe_learning.strength"):
            cfg_mod._validate(cfg)


if __name__ == "__main__":
    unittest.main()
