"""Offline-testable speech intelligibility checks using Whisper ASR."""

from __future__ import annotations

import argparse
import csv
import json
from pathlib import Path
import sys
from typing import Callable, Iterable

from qa.audio_qa import normalize_hu_for_asr, token_similarity


def speech_similarity(expected: str, transcript: str) -> float:
    """Return normalized text similarity using the shared audio-QA semantics."""
    return token_similarity(expected, transcript)


def transcribe(path, *, language: str, model_size: str = "small",
               compute_type: str = "int8", device: str = "cpu",
               download_root=None, model_factory=None) -> str:
    """Transcribe audio with faster-whisper, importing it only when needed."""
    factory = model_factory
    if factory is None:
        from faster_whisper import WhisperModel
        factory = WhisperModel
    options = {"device": device, "compute_type": compute_type}
    if download_root is not None:
        options["download_root"] = str(download_root)
    model = factory(model_size, **options)
    segments, _info = model.transcribe(str(path), language=language)
    return " ".join(segment.text.strip() for segment in segments if segment.text.strip())


def intelligibility_report(expected: str, audio_path, *, language: str,
                           min_similarity: float = 0.65, transcriber=None,
                           model_factory=None) -> dict:
    """Transcribe one audio item and return its intelligibility verdict."""
    path = Path(audio_path)
    normalized_expected = normalize_hu_for_asr(expected)
    problems = []
    try:
        if transcriber is None:
            transcript = transcribe(path, language=language, model_factory=model_factory)
        else:
            transcript = transcriber(path)
        normalized_transcript = normalize_hu_for_asr(transcript)
        similarity = speech_similarity(expected, transcript)
        if similarity < min_similarity:
            problems.append("similarity below minimum")
    except Exception as error:
        transcript = ""
        normalized_transcript = ""
        similarity = 0.0
        problems.append(f"transcription error: {error}")
    return {"path": str(path), "expected_normalized": normalized_expected,
            "transcript": transcript, "transcript_normalized": normalized_transcript,
            "similarity": round(similarity, 4), "min_similarity": min_similarity,
            "passed": not problems, "problems": problems}


def gate_batch(items: Iterable[tuple[str, str | Path]], *, language: str,
               min_similarity: float = 0.65, transcriber=None,
               model_factory=None) -> dict:
    """Evaluate every item and aggregate results, failing closed per item."""
    reports = [intelligibility_report(expected, path, language=language,
                                      min_similarity=min_similarity,
                                      transcriber=transcriber,
                                      model_factory=model_factory)
               for expected, path in items]
    passed = sum(report["passed"] for report in reports)
    failures = [report for report in reports if not report["passed"]]
    mean_similarity = (round(sum(report["similarity"] for report in reports) / len(reports), 4)
                       if reports else None)
    # Fail closed: a gate that checked nothing has proven nothing.
    return {"checked": len(reports), "passed": passed, "failed": len(failures),
            "failures": failures, "mean_similarity": mean_similarity,
            "min_similarity": min_similarity,
            "passed_all": bool(reports) and not failures,
            "reports": reports}


class _ArgumentParser(argparse.ArgumentParser):
    """Argument parser that lets the public main function return usage codes."""

    def error(self, message):
        raise ValueError(message)


def main(argv: list[str] | None = None, *, transcriber=None,
         model_factory=None) -> int:
    """Run the TSV-to-WAV gate; return 0 pass, 1 gate failure, or 2 usage error."""
    parser = _ArgumentParser(description="Check audio intelligibility against expected text")
    parser.add_argument("--expected-file", required=True)
    parser.add_argument("--audio-dir", required=True)
    parser.add_argument("--language", required=True)
    parser.add_argument("--limit", type=int)
    parser.add_argument("--json", action="store_true")
    try:
        args = parser.parse_args(argv)
        if args.limit is not None and args.limit < 0:
            raise ValueError("--limit must be non-negative")
        items = []
        with Path(args.expected_file).open(encoding="utf-8-sig", newline="") as handle:
            rows = csv.DictReader(handle, delimiter="\t")
            if not {"id", "hungarian"}.issubset(rows.fieldnames or []):
                raise ValueError("TSV must contain id and hungarian columns")
            if args.limit != 0:
                for row in rows:
                    items.append((row["hungarian"], Path(args.audio_dir) / f"{row['id']}.wav"))
                    if args.limit is not None and len(items) >= args.limit:
                        break
        result = gate_batch(items, language=args.language, transcriber=transcriber,
                            model_factory=model_factory)
    except (ValueError, OSError, csv.Error) as error:
        print(f"usage error: {error}", file=sys.stderr)
        return 2
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        print("PATH\tSIMILARITY\tRESULT\tPROBLEMS")
        for report in result["reports"]:
            verdict = "PASS" if report["passed"] else "FAIL"
            print(f"{report['path']}\t{report['similarity']:.4f}\t{verdict}\t"
                  f"{'; '.join(report['problems'])}")
        print(f"checked={result['checked']} passed={result['passed']} failed={result['failed']} "
              f"mean_similarity={result['mean_similarity']}")
    if not result["checked"]:
        print("usage error: no items were checked", file=sys.stderr)
    return 0 if result["passed_all"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
