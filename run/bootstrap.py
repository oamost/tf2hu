#!/usr/bin/env python3
"""Dependency checks, explicit downloads, and host discovery for tf2hu."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
import urllib.request
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from qa.preflight import MODEL_STORE, REQUIRED_DIRS, REQUIRED_FILES

ROOT = Path(__file__).resolve().parents[1]
THIRDPARTY_ROOT = ROOT / "thirdparty"
LARGE_ARTIFACT_BYTES = 500 * 1024 * 1024


@dataclass(frozen=True)
class DeclaredArtifact:
    name: str
    rel_path: str
    expected_bytes: int | None = None
    expected_sha256: str | None = None
    url: str | None = None


DECLARED_ARTIFACTS: tuple[DeclaredArtifact, ...] = (
    DeclaredArtifact("drama3_gguf", "thirdparty/drama3-gguf/drama-3-backbone-8bit-F32-routers-BF16-embed-head-experts-Q4_K_S.gguf", 25_634_020_064, "ea8b2e595026e6ec8570606d8633415ed3b016659f8415ba24de315e8ce60aeb", "https://huggingface.co/Jmica/Drama-3-GGUF/resolve/17a5b40c5dc2c2be986f5371a7e650108b828e29/drama-3-backbone-8bit-F32-routers-BF16-embed-head-experts-Q4_K_S.gguf"),
    DeclaredArtifact("audiocpp_cli", "thirdparty/audio.cpp-drama3/app/audiocpp_cli", expected_sha256="45e0887278e086948781739ae233730bdec803962158d0fddda3f93e023ade1b"),
    DeclaredArtifact("audiocpp_server", "thirdparty/audio.cpp-drama3/app/audiocpp_server", expected_sha256="462efdc526876af983e6621adab9a3392a508142b527d588d9acdd2cece996f2"),
    DeclaredArtifact("fish_drama3_spec", "thirdparty/audio.cpp-drama3/model_specs/fish_drama3.json", expected_sha256="3f902b50fb5a84fa8bb58522d510ad7de3a4030d4f92cfd7dd516a0663b1132f"),
    DeclaredArtifact("libcudart", "thirdparty/audio.cpp-bin/runtime/libcudart.so.12"),
    DeclaredArtifact("libcublas", "thirdparty/audio.cpp-bin/runtime/libcublas.so.12"),
    DeclaredArtifact("libcublasLt", "thirdparty/audio.cpp-bin/runtime/libcublasLt.so.12"),
    DeclaredArtifact("libcufft", "thirdparty/audio.cpp-bin/runtime/libcufft.so.11"),
    DeclaredArtifact("project_venv_python", "thirdparty/venv/bin/python"),
    DeclaredArtifact("rvc_venv_python", "thirdparty/rvc_env/bin/python"),
    DeclaredArtifact("rvc_infer_cli", "thirdparty/rvc/infer/cli.py"),
    DeclaredArtifact("rvc_train_script", "thirdparty/rvc/train/train.py"),
)


def _confined_path(artifact: DeclaredArtifact, root: str | Path) -> Path:
    root_path = Path(root).resolve()
    thirdparty = (root_path / "thirdparty").resolve()
    try:
        thirdparty.relative_to(root_path)
    except ValueError as exc:
        raise ValueError("thirdparty directory resolves outside repository root") from exc
    rel = Path(artifact.rel_path)
    if not artifact.rel_path.startswith("thirdparty/") or rel.is_absolute():
        raise ValueError(f"artifact {artifact.name} targets outside thirdparty/: {artifact.rel_path}")
    # Resolve all parent components for containment while treating the final
    # filesystem entry (which may be a venv symlink) as the artifact itself.
    parent = (root_path / rel).parent.resolve()
    try:
        parent.relative_to(thirdparty)
    except ValueError as exc:
        raise ValueError(f"artifact {artifact.name} targets outside thirdparty/: {artifact.rel_path}") from exc
    return parent / rel.name


def _sha256(path: Path, chunk_size: int = 1024 * 1024) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(chunk_size), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _matches(path: Path, artifact: DeclaredArtifact, *, check_large_hashes: bool = False) -> tuple[bool, list[str]]:
    problems: list[str] = []
    size = path.stat().st_size
    if artifact.expected_bytes is not None and size != artifact.expected_bytes:
        problems.append(f"size mismatch: expected {artifact.expected_bytes}, got {size}")
    if artifact.expected_sha256 and (size < LARGE_ARTIFACT_BYTES or check_large_hashes):
        actual = _sha256(path)
        if actual.lower() != artifact.expected_sha256.lower():
            problems.append(f"SHA-256 mismatch: expected {artifact.expected_sha256}, got {actual}")
    return not problems, problems


def check_shared_layout(*, root: str | Path = ROOT,
                        model_store: str | Path = MODEL_STORE,
                        create: bool = False) -> dict:
    """Shared layout check used by read-only preflight and mutating bootstrap."""
    root_path = Path(root).resolve()
    store_path = Path(model_store)
    if create:
        for name in REQUIRED_DIRS:
            (root_path / name).mkdir(parents=True, exist_ok=True)
        store_path.mkdir(parents=True, exist_ok=True)
    missing_dirs = [name for name in REQUIRED_DIRS if not (root_path / name).is_dir()]
    missing_files = [name for name in REQUIRED_FILES if not (root_path / name).is_file()]
    store_ok = store_path.is_dir() and os.access(store_path, os.W_OK)
    return {
        "ok": not missing_dirs and not missing_files and store_ok,
        "missing_dirs": missing_dirs,
        "missing_files": missing_files,
        "model_store_ok": store_ok,
    }


def verify_artifacts(artifacts: tuple[DeclaredArtifact, ...] = DECLARED_ARTIFACTS, *,
                     root: str | Path = ROOT, check_large_hashes: bool = False) -> dict:
    verified: list[str] = []
    missing: list[str] = []
    mismatched: list[dict] = []
    problems: list[str] = []
    for artifact in artifacts:
        target = _confined_path(artifact, root)
        if not target.is_file():
            missing.append(artifact.name)
            problems.append(f"missing artifact {artifact.name} ({artifact.rel_path})")
            continue
        matches, failures = _matches(target, artifact, check_large_hashes=check_large_hashes)
        if matches:
            verified.append(artifact.name)
        else:
            mismatched.append({"name": artifact.name, "rel_path": artifact.rel_path,
                               "problems": failures})
            problems.extend(f"{artifact.name}: {problem}" for problem in failures)
    return {"ok": not problems, "verified": verified, "missing": missing,
            "mismatched": mismatched, "problems": problems}


def download_artifact(artifact: DeclaredArtifact, *, root: str | Path = ROOT,
                      offline: bool = True, chunk_size: int = 1024 * 1024,
                      opener=None) -> Path:
    target = _confined_path(artifact, root)
    if target.is_file():
        matches, _ = _matches(target, artifact, check_large_hashes=True)
        if matches:
            return target
    if offline:
        raise RuntimeError(f"offline mode: refusing to download missing artifact {artifact.name} ({artifact.rel_path})")
    if not artifact.url:
        raise ValueError(f"artifact {artifact.name} has no download URL")
    target.parent.mkdir(parents=True, exist_ok=True)
    part_path = target.with_name(target.name + ".part")
    offset = part_path.stat().st_size if part_path.is_file() else 0
    headers = {"Range": f"bytes={offset}-"} if offset > 0 else {}
    request = urllib.request.Request(artifact.url, headers=headers)
    open_url = opener or urllib.request.urlopen
    response = open_url(request)
    try:
        status = response.getcode() if hasattr(response, "getcode") else getattr(response, "status", 200)
        append = offset > 0 and status == 206
        with part_path.open("ab" if append else "wb") as destination:
            while True:
                chunk = response.read(chunk_size)
                if not chunk:
                    break
                destination.write(chunk)
            destination.flush()
            os.fsync(destination.fileno())
    finally:
        close = getattr(response, "close", None)
        if close:
            close()
    matches, failures = _matches(part_path, artifact, check_large_hashes=True)
    if not matches:
        raise ValueError(f"download verification failed for {artifact.name}: {'; '.join(failures)}")
    os.replace(part_path, target)
    return target


def _default_vdf_paths() -> list[Path]:
    paths = [Path.home() / ".local/share/Steam/steamapps/libraryfolders.vdf",
             Path.home() / ".steam/steam/steamapps/libraryfolders.vdf",
             *Path("/").glob("*/SteamLibrary/steamapps/libraryfolders.vdf"),
             Path("/private/SteamLibrary/steamapps/libraryfolders.vdf"),
             Path("/private/SteamLibrary/libraryfolder.vdf")]
    return paths


def _library_paths(vdf_paths: list[str | Path]) -> list[Path]:
    libraries: list[Path] = []
    for vdf in vdf_paths:
        path = Path(vdf)
        if not path.is_file():
            continue
        text = path.read_text(encoding="utf-8", errors="replace")
        libraries.extend(Path(value.replace("\\\\", "\\")) for value in
                         re.findall(r'"path"\s*"((?:\\.|[^"\\])*)"', text))
        libraries.append(path.parent.parent)
    return libraries


def _valid_game(path: Path) -> tuple[Path, Path] | None:
    resolved = path.resolve()
    vo = resolved / "tf/tf2_sound_vo_english_dir.vpk"
    misc = resolved / "tf/tf2_misc_dir.vpk"
    try:
        if not vo.is_file() or not misc.is_file():
            return None
        for archive in (vo, misc):
            with archive.open("rb") as source:
                source.read(1)
    except OSError:
        return None
    return resolved, vo.resolve()


def discover_game_installation(*, vdf_paths: list[str | Path] | None = None,
                               candidate_roots: list[str | Path] | None = None) -> dict:
    if vdf_paths is None:
        vdf_paths = _default_vdf_paths()
    libraries = _library_paths(vdf_paths)
    candidates: list[Path] = []
    for library in libraries:
        candidates.extend((library / "steamapps/common/Team Fortress 2",
                           library / "common/Team Fortress 2"))
    if candidate_roots is not None:
        candidates.extend(Path(candidate) for candidate in candidate_roots)
    valid: dict[str, tuple[Path, Path]] = {}
    for candidate in candidates:
        found = _valid_game(candidate)
        if found:
            valid[str(found[0])] = found
    if not valid:
        raise FileNotFoundError("no valid Team Fortress 2 installation found")
    if len(valid) > 1:
        raise RuntimeError("ambiguous Team Fortress 2 installations found: " + ", ".join(sorted(valid)))
    resolved, vo_vpk = next(iter(valid.values()))
    return {"game_root": str(resolved), "vo_vpk": str(vo_vpk),
            "vpk_count": len(list((resolved / "tf").glob("*.vpk")))}


def get_qwen_mode(*, state_dir: str | Path = ROOT / "state") -> dict:
    path = Path(state_dir) / "qwen_mode.json"
    if not path.is_file():
        return {"enabled": False, "reason": "prohibited by default per AGENTS.md §12"}
    record = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(record, dict) or not isinstance(record.get("enabled"), bool):
        raise ValueError(f"invalid Qwen mode state: {path}")
    return record


def _log_qwen(enabled: bool, reason: str) -> None:
    timestamp = datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")
    line = f"[{timestamp}] [{os.environ.get('OPENCODE_SESSION_ID', 'manual')}] [QWEN] [INFO] event=mode-change enabled={str(enabled).lower()} reason={' '.join(reason.split())}\n"
    with (ROOT / "log.txt").open("a", encoding="utf-8") as log:
        log.write(line)


def set_qwen_mode(enabled: bool, *, reason: str = "", state_dir: str | Path = ROOT / "state") -> dict:
    if not isinstance(enabled, bool):
        raise TypeError("enabled must be a bool")
    state = Path(state_dir)
    state.mkdir(parents=True, exist_ok=True)
    record = {"enabled": enabled, "reason": reason,
              "updated_utc": datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")}
    staging = state / "qwen_mode.json.staging"
    target = state / "qwen_mode.json"
    staging.write_text(json.dumps(record, sort_keys=True) + "\n", encoding="utf-8")
    os.replace(staging, target)
    _log_qwen(enabled, reason)
    return record


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="check declared dependencies (default)")
    parser.add_argument("--download", action="store_true", help="download missing declared artifacts")
    parser.add_argument("--discover-game", action="store_true", help="discover and validate TF2")
    parser.add_argument("--qwen", choices=("on", "off", "status"), help="inspect or set Qwen authorization")
    parser.add_argument("--json", action="store_true", help="emit JSON")
    args = parser.parse_args(argv)
    result: dict = {}
    try:
        if args.qwen:
            if args.qwen == "status":
                result["qwen_mode"] = get_qwen_mode()
            else:
                result["qwen_mode"] = set_qwen_mode(args.qwen == "on", reason="authorized via bootstrap CLI" if args.qwen == "on" else "disabled via bootstrap CLI")
        else:
            if args.download:
                outcomes = []
                for artifact in DECLARED_ARTIFACTS:
                    try:
                        path = download_artifact(artifact, offline=False)
                        outcomes.append({"name": artifact.name, "path": str(path), "ok": True})
                    except Exception as exc:  # surfaced per artifact to support resumable retries
                        outcomes.append({"name": artifact.name, "ok": False, "error": str(exc)})
                result["downloads"] = outcomes
                result["ok"] = all(item["ok"] for item in outcomes)
            else:
                result.update(verify_artifacts())
            if args.discover_game:
                result["game"] = discover_game_installation()
        if args.json:
            print(json.dumps(result, sort_keys=True))
        else:
            print(json.dumps(result, indent=2, sort_keys=True))
        return 0 if result.get("ok", True) else 1
    except (OSError, RuntimeError, ValueError) as exc:
        result = {"ok": False, "error": str(exc)}
        print(json.dumps(result, sort_keys=True) if args.json else str(exc), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
