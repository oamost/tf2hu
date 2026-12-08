"""Delivery-intensity tags ([shouting] / [emphasis] / none) follow the English original's waveform, not the exclamation mark."""
from run import tag_intensity as T


def test_class_thresholds():
    assert T.delivery_class(0.5) == "loud" and T.delivery_class(0.0) == "mid" and T.delivery_class(-0.4) == "soft"
    assert T.delivery_class(T.LOUD_FROM) == "loud" and T.delivery_class(T.MID_FROM) == "mid"


def test_loud_original_keeps_or_gets_shouting():
    assert T.retag("[angry][shouting] Takarodj!", 0.6) == "[angry][shouting] Takarodj!"
    assert T.retag("[angry] Takarodj!", 0.6) == "[angry][shouting] Takarodj!"          # unmistakably loud + exclamation: the tag is added
    assert T.retag("[angry] Takarodj!", 0.35) == "[angry] Takarodj!"                     # merely loud: no NEW shout (the aim is fewer screams)
    assert T.retag("[proud] Jó munka.", 0.6) == "[proud] Jó munka."                      # loud but no exclamation: nothing is added


def test_mid_original_downgrades_shouting_to_emphasis():
    assert T.retag("[angry][shouting] Toljátok!", 0.1) == "[angry][emphasis] Toljátok!"
    assert T.retag("[angry][emphasis][shouting] Toljátok!", 0.1) == "[angry][emphasis] Toljátok!"   # no duplicate emphasis


def test_soft_original_loses_loudness_tags_but_keeps_the_emotion():
    assert T.retag("[mocking][shouting] Gyere ide, édesem!", -0.5) == "[mocking] Gyere ide, édesem!"
    assert T.retag("[mocking][emphasis] Gyere ide!", -0.5) == "[mocking][emphasis] Gyere ide!"      # emphasis alone is not a loudness error


def test_quiet_delivery_tags_are_never_touched_and_every_sentence_group_is_handled():
    assert T.retag("[sarcastic][calm] Csak ennyi?", 0.9) == "[sarcastic][calm] Csak ennyi?"
    assert T.retag("[angry][shouting] Nem! [angry][shouting] Soha!", -0.5) == "[angry] Nem! [angry] Soha!"


def test_screaming_only_for_the_very_loudest_originals():
    assert T.retag("[scared][screaming] Segítség!", 0.9) == "[scared][screaming] Segítség!"
    assert T.retag("[scared][screaming] Segítség!", 0.4) == "[scared][shouting] Segítség!"
    assert T.retag("[scared][screaming] Segítség!", 0.1) == "[scared][emphasis] Segítség!"


def test_score_uses_the_waveform_features_and_per_speaker_cap():
    stats = {"l": (-13.0, 2.0), "a": (0.85, 0.1), "m": (2.3, 1.0), "rg": (19.0, 8.0)}
    loud = T.score({"l": -11.0, "a": 1.0, "m": 3.0, "rg": 27.0}, stats)
    soft = T.score({"l": -17.0, "a": 0.6, "m": 1.0, "rg": 10.0}, stats)
    assert loud > T.LOUD_FROM > T.MID_FROM > soft
    # a speaker whose whole corpus is loud may shout in at most MAX_SHOUT_SHARE of the lines: the threshold rises to that percentile
    scores = [i / 100 for i in range(100)]
    thr = T.speaker_threshold(scores)
    assert sum(1 for s in scores if s >= thr) / len(scores) <= T.MAX_SHOUT_SHARE + 0.02
    assert T.speaker_threshold([-1.0, -0.5, -0.2]) == T.LOUD_FROM                         # a quiet speaker keeps the global threshold


def test_mastering_target_is_the_original_loudness():
    from run import preview_master
    assert preview_master.BOOST_DB == 0.0          # owner 2026-12-08 (was +3 dB)


def test_a_group_never_ends_up_without_a_tag_and_never_has_more_than_three():
    assert T.retag("[shouting] Ja!", 0.1) == "[emphasis] Ja!"                           # mid: the lone shout becomes emphasis
    assert T.retag("[shouting] Ja!", -0.5) == "[confident] Ja!"                          # soft: a neutral attitude tag, never an empty group
    assert T.retag("[angry][mocking][emphasis][shouting] Hé!", 0.6) == "[angry][mocking][shouting] Hé!"   # 4th tag: emphasis makes way for the shout
    assert T.retag("[angry][mocking][shouting] Hé!", 0.1) == "[angry][mocking][emphasis] Hé!"
    assert T.retag("[angry][mocking][sarcastic] Hé!", 0.6) == "[angry][mocking][sarcastic] Hé!"          # nothing to add (no shout there, loud but 3 tags already)


def test_soften_replaces_exclamation_only_when_the_original_is_not_loud_and_has_none():
    assert T.soften("[proud] Szép munka, pajtás!", "soft", False) == "[proud] Szép munka, pajtás."
    assert T.soften("[proud] Szép munka! [proud] Haver!", "mid", False) == "[proud] Szép munka. [proud] Haver."
    assert T.soften("[angry] Mi van?!", "soft", False) == "[angry] Mi van?"
    assert T.soften("[proud] Szép munka!", "soft", True) == "[proud] Szép munka!"      # the English text itself exclaims
    assert T.soften("[proud] Szép munka!", "loud", False) == "[proud] Szép munka!"      # a loud original keeps its "!"
    assert T.soften("[excited] Ha-ha-ha!", "soft", False) == "[excited] Ha-ha-ha."


def test_source_text_prefers_the_official_english_over_the_whisper_transcript():
    assert T.source_text("official line!", "whisper line") == "official line!"
    assert T.source_text("[Textless]", "whisper line!") == "whisper line!"
    assert T.source_text("", "") == ""


def test_merged_group_is_deduplicated_and_capped_at_three_tags():
    assert T.fix_groups("[angry][shouting][doubtful][shouting] Hé!") == "[angry][doubtful][shouting] Hé!"
    assert T.fix_groups("[disdainful][sarcastic][shouting][doubtful][shouting] Hé!") == "[disdainful][sarcastic][shouting] Hé!"
    assert T.fix_groups("[calm][curious] Hé! [angry][emphasis] Na!") == "[calm][curious] Hé! [angry][emphasis] Na!"     # fine groups stay
