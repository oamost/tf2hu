"""Swap clinic: every approved word swap is measured on Drama 3 (original word vs swapped word, several seeds) before it is used."""
import json

from run import v3_clinic as C


def _row(i, speaker, text, n_words=None):
    return {"id": i, "speaker": speaker, "path": f"sound/vo/{speaker}/{i}.mp3", "tts_text": text, "category": "speech", "rule": "tts", "original_duration_sec": "2.0"}


def test_pick_lines_prefers_short_lines_distinct_speakers_and_isolates_the_word():
    rows = [_row("H-1", "heavy", "[a] Hol a szanitéc és a többi nagyon hosszú mondat itt van még sok szóval"),
            _row("H-2", "heavy", "[a] Hol a szanitéc?"), _row("M-1", "medic", "[b] Szanitéc, gyere!"), _row("M-2", "medic", "Kém jön")]
    tests = C.pick_lines(rows, {"szanitéc": "doki"}, per_swap=2)
    assert [t["line_id"] for t in tests] == ["H-2", "M-1"]                 # shortest line per speaker first, two different speakers
    assert tests[0]["text_o"] == "[a] Hol a szanitéc?" and tests[0]["text_s"] == "[a] Hol a doki?" and tests[0]["target_o"] == "szanitéc" and tests[0]["target_s"] == "doki"


def test_word_hit_is_tolerant_to_accents_and_one_slip_but_not_to_other_words():
    assert C.word_hit("hol a doki van", "doki") and C.word_hit("hol a dokit", "doki")      # one extra letter
    assert C.word_hit("hol a szaniték", "szanitéc") is False                              # the real Drama 3 mistake
    assert C.word_hit("a jobb oldalra menj", "a jobb oldalra") and not C.word_hit("jobbra menj", "a jobb oldalra")


def test_decide_keeps_only_proven_improvements():
    assert C.decide(0.1, 0.8, 16) == "keep"
    assert C.decide(0.9, 0.95, 16) == "drop_original_ok"      # the original word is already said right: no need to swap
    assert C.decide(0.4, 0.45, 16) == "drop_no_gain"
    assert C.decide(0.5, 0.2, 16) == "drop_worse"
    assert C.decide(0.2, 0.9, 3) == "drop_too_few_takes"


def test_summarize_and_final_swap_table(tmp_path):
    tests = [{"word": "szanitéc", "swap": "doki", "line_id": f"H-{i}", "target_o": "szanitéc", "target_s": "doki"} for i in range(3)]
    scored = {}
    for n in range(3):
        for k in range(4):
            scored[f"CL-{n:04d}~o{k}"] = {"hyp": "hol a szaniték", "verdict": "bad"}
            scored[f"CL-{n:04d}~s{k}"] = {"hyp": "hol a doki", "verdict": "ok"}
    res = C.summarize(tests, scored, seeds=4)
    assert res[0]["p_orig"] == 0.0 and res[0]["p_swap"] == 1.0 and res[0]["n"] == 12 and res[0]["decision"] == "keep"
    out = tmp_path / "swaps_final.tsv"
    n = C.write_final_swaps([res[0], {"word": "kém", "swap": "spion", "decision": "drop_no_gain", "p_orig": 0.5, "p_swap": 0.5, "n": 16}], out)
    assert n == 1 and out.read_text(encoding="utf-8").splitlines() == ["word\tswap\tnote", "szanitéc\tdoki\tclinic: 0.00 -> 1.00 (n=12)"]


class _FakeTts:
    def __init__(self): self.calls = 0
    def plan_takes(self, rows, speaker, takes, raw_root, english, input_root=None, table=()):
        return [{"line_id": r["id"], "label": lab, "text": r[f], "path": f"/x/{r['id']}~{lab}.wav"} for r in rows for lab, f in takes]
    def synthesize(self, plans, *, staging_dir, **kw):
        self.calls += 1
        return {f"{p['line_id']}~{p['label']}": {"ok": True, "path": p["path"], "duration_s": 1.0, "error": ""} for p in plans}


def test_run_clinic_is_resumable_per_speaker(tmp_path):
    from run import v3_steps
    rows = {"H-1": _row("H-1", "heavy", "Hol a szanitéc?"), "M-1": _row("M-1", "medic", "Szanitéc, gyere!")}
    def run_cmd(cmd):
        takes = json.loads(open(cmd[cmd.index("--takes") + 1], encoding="utf-8").read())
        out = {t["take_id"]: {"hyp": t["text"].lower().replace("szanitéc", "szaniték"), "verdict": "ok"} for t in takes}
        open(cmd[cmd.index("--out") + 1], "w", encoding="utf-8").write(json.dumps(out))
        return 0
    tts = _FakeTts()
    ctx = v3_steps.Ctx(root=tmp_path / "v3", rows=rows, py={"rvc": "rvc", "iso": "i", "main": "m"}, tts_mod=tts, run_cmd=run_cmd)
    tests = C.pick_lines(list(rows.values()), {"szanitéc": "doki"})
    scored = C.run_clinic(ctx, tests, tmp_path / "wd")
    assert len(scored) == 16 and tts.calls == 2                      # 2 lines x (4 original + 4 swapped) takes, one engine call per speaker
    C.run_clinic(ctx, tests, tmp_path / "wd")
    assert tts.calls == 2                                           # finished speakers are not rendered again
    res = C.summarize(tests, scored)
    assert res[0]["p_orig"] == 0.0 and res[0]["p_swap"] == 1.0


def test_several_candidates_per_word_are_tested_and_the_best_kept(tmp_path):
    rows = [_row("H-1", "heavy", "Hol a szanitéc?")]
    tests = C.pick_lines(rows, {"szanitéc": ["doki", "doktor"]})
    assert [t["swap"] for t in tests] == ["doki", "doktor"]
    out = tmp_path / "f.tsv"
    n = C.write_final_swaps([{"word": "szanitéc", "swap": "doki", "decision": "keep", "p_orig": 0.0, "p_swap": 0.6, "n": 12},
                             {"word": "szanitéc", "swap": "doktor", "decision": "keep", "p_orig": 0.0, "p_swap": 0.9, "n": 12}], out)
    assert n == 1 and "szanitéc\tdoktor\t" in out.read_text(encoding="utf-8")
