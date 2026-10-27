"""Read-only, hash-bound diagnostic selection from the 2026-10-27 owner review.

This is evidence for stage isolation, not a production verdict, model sign-off or
permission to synthesize. Do not replace frozen owner flags with inferred labels.
"""

import argparse
from collections import Counter
import csv
import hashlib
import json
from pathlib import Path


OWNER_REVIEW = Path(__file__).with_name("owner_feedback_2026-10-27.tsv")
OWNER_REVIEW_SHA256 = "ddd62d3c24b9a02b220abbd0420793f7b1861df01f912ac3ce88bc3afe726fbb"
REVIEWED_PAGE_SHA256 = "330f1e5fec1fe13c08e58c6c5517740d5669dabec45883b7a86af3222a9a19e5"
EXPECTED_COLUMNS = (
    "id", "speaker", "kind", "verdict", "preference", "note",
    "model_sha256", "audio_sha256", "english_audio_sha256", "page_sha256",
)
# The owner did not export these two cards. Never manufacture their verdicts or hashes.
UNJUDGED = ("medic:MEDIC-0110", "pyro:PYRO-0251")
CONFLICTS = {"spy:SPY-0571": "verdict bad contradicts note 'perfect'; owner clarification needed"}

# Deliberately bounded stage-isolation set. Labels describe the question to test,
# not an inferred cause or a new owner judgment. One positive control for each
# of Administrator and masked Pyro is retained alongside their rejected variants.
STAGE_ANCHORS = (
    ("administrator:ADMIN-0357", "base identity / pronunciation control"),
    ("administrator:ADMIN-0201", "MvM routing / identity"),
    ("pyro:PYRO-0157", "mask positive control"),
    ("pyro:PYRO-0096", "robot negative contrast"),
    ("blutarch:BLUTA-0104", "echo / unwanted sound / level"),
    ("scout:SCOUT-1721", "English output / target reference overlap"),
    ("engineer:ENGIN-0217", "English output / artifact routing"),
    ("bombinomicon:BOMBI-0012", "Hungarian vowel and repeated words"),
    ("mann_brothers:MB-0007", "multi-speaker turn identity"),
    ("wheatley:WHEAT-0127", "source music contamination"),
    ("wheatley:WHEAT-0128", "source foley contamination"),
    ("scout:SCOUT-1539", "breath / performance"),
)


def frozen_selection(path: Path = OWNER_REVIEW) -> dict:
    """Validate immutable source and preserve all owner-provided fields verbatim.

    No staging audio is read; historical stage parameters not in the feedback
    remain *unknown*. The returned document can be rendered or recorded by an
    existing supported runner without creating a second decision ledger.
    """
    raw = Path(path).read_bytes()
    if hashlib.sha256(raw).hexdigest() != OWNER_REVIEW_SHA256:
        raise ValueError("frozen owner feedback SHA-256 mismatch; refuse to rebind evidence")
    with Path(path).open(encoding="utf-8", newline="") as stream:
        reader = csv.DictReader(stream, delimiter="\t", strict=True)
        if tuple(reader.fieldnames or ()) != EXPECTED_COLUMNS:
            raise ValueError("frozen owner feedback columns have changed")
        rows = list(reader)
    indexed = {}
    for row in rows:
        identifier = row["id"]
        if identifier in indexed or identifier != f'{row["speaker"]}:{identifier.partition(":")[2]}':
            raise ValueError(f"duplicate or malformed owner feedback ID: {identifier}")
        if row["verdict"] not in ("ok", "bad"):
            raise ValueError(f"unsupported owner verdict for {identifier}")
        for key in ("model_sha256", "audio_sha256", "english_audio_sha256", "page_sha256"):
            digest = row.get(key, "")
            if len(digest) != 64 or any(char not in "0123456789abcdef" for char in digest):
                raise ValueError(f"invalid {key} for {identifier}")
        if row["page_sha256"] != REVIEWED_PAGE_SHA256:
            raise ValueError(f"different reviewed audition page for {identifier}")
        indexed[identifier] = row
    counts = Counter(row["verdict"] for row in rows)
    if len(rows) != 176 or counts != {"ok": 34, "bad": 142}:
        raise ValueError("unexpected 2026-10-27 owner review coverage")
    if set(UNJUDGED) & indexed.keys():
        raise ValueError("an unjudged ID has been silently assigned a historical verdict")
    if indexed["spy:SPY-0571"]["verdict"] != "bad" or indexed["spy:SPY-0571"]["note"].strip() != "perfect":
        raise ValueError("owner's SPY-0571 conflict has changed")
    anchors = []
    for identifier, question in STAGE_ANCHORS:
        if identifier not in indexed:
            raise ValueError(f"diagnostic anchor absent from frozen review: {identifier}")
        anchors.append({"id": identifier, "question": question, "verdict": indexed[identifier]["verdict"],
                        "audio_sha256": indexed[identifier]["audio_sha256"],
                        "english_audio_sha256": indexed[identifier]["english_audio_sha256"],
                        "model_sha256": indexed[identifier]["model_sha256"]})
    if len(anchors) > 12 or len({anchor["id"] for anchor in anchors}) != len(anchors):
        raise ValueError("diagnostic stage set must be at most twelve distinct items")
    # Include all 34 positives, even when their notes identify imperfections.
    return {
        "schema": "tf2hu-owner-diagnostic-v1",
        "feedback_sha256": OWNER_REVIEW_SHA256,
        "reviewed_page_sha256": REVIEWED_PAGE_SHA256,
        "judgments": rows,
        "positive_controls": [row["id"] for row in rows if row["verdict"] == "ok"],
        "unjudged": [{"id": identifier, "verdict": None, "audio_sha256": None,
                      "model_sha256": None, "note": None} for identifier in UNJUDGED],
        "conflicts": [{"id": identifier, "reason": reason, "owner_verdict": indexed[identifier]["verdict"],
                       "owner_note": indexed[identifier]["note"]} for identifier, reason in CONFLICTS.items()],
        "stage_anchors": anchors,
        "counts": {"judged": len(rows), "ok": counts["ok"], "bad": counts["bad"],
                   "unjudged": len(UNJUDGED), "selected": len(rows) + len(UNJUDGED)},
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--json", action="store_true", help="print complete frozen evidence as JSON")
    args = parser.parse_args(argv)
    try:
        document = frozen_selection()
    except (ValueError, OSError, csv.Error) as error:
        parser.exit(1, f"frozen diagnostics unavailable: {error}\n")
    if args.json:
        print(json.dumps(document, ensure_ascii=False, indent=2))
    else:
        counts = document["counts"]
        print(f'Frozen owner feedback: {counts["ok"]} ok, {counts["bad"]} bad, '
              f'{counts["unjudged"]} unjudged; {len(document["stage_anchors"])} diagnostic anchors')
        print("Production remains BLOCKED; no new approvals or audio have been produced.")
        for anchor in document["stage_anchors"]:
            print(f'{anchor["id"]} [{anchor["verdict"]}] {anchor["question"]}')
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
