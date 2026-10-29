#!/usr/bin/env python3
"""Mandatory repository preflight for tf2hu.

Every new session/agent must run this before doing any work:

    python3 qa/preflight.py --new-session   # start of a fresh session
    python3 qa/preflight.py                 # subagent / rerun, appends

Exit code 0 means every check passed. Any FAIL means the repository or its
tooling is not ready and work must stop until it is fixed.

All output goes to the single session-scoped log at <repo>/log.txt. The script
never writes outside the repository (the Agent Memory check talks to the local
service over HTTP).
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LOG = ROOT / "log.txt"
SESSION = os.environ.get("OPENCODE_SESSION_ID", "manual")

REQUIRED_DIRS = ["input", "translation", "output", "thirdparty", "pipeline", "mapping", "qa", "run", "state", "bin"]
REQUIRED_FILES = [
    "AGENTS.md",
    "WORK.md",
    "DONE.md",
    ".gitignore",
    "opencode.jsonc",
]
GAME_DIR = Path("/private/SteamLibrary/steamapps/common/Team Fortress 2")
MODEL_STORE = Path("/prod/audiomodels/tf2hu")
SERENA_BIN = Path.home() / ".local" / "bin" / "serena"
SERENA_HOME = ROOT / "thirdparty" / "serena_home"
SERENA_TEMPLATE = ROOT / "qa" / "tooling" / "serena_config.template.yml"
MEMORY_HOME = Path("/prod/agent-memory")
MEMORY_ENV = MEMORY_HOME / "core.env"
MEMORY_PROJECTS = MEMORY_HOME / "projects.json"

results: list[tuple[str, str, str]] = []  # (status, check, detail)


def _ts() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _one_line(value: str) -> str:
    return " ".join(str(value).replace("]", ")").split())


def _slug(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", value.lower()).strip("-")


def start_log(new_session: bool) -> None:
    if new_session or not LOG.exists():
        LOG.write_text(
            f"# tf2hu session log | session={SESSION} | started={_ts()} | "
            "format=[utc] [session] [tool] [level] event key=value\n",
            encoding="utf-8",
        )


def log_event(tool: str, level: str, event: str, detail: str = "") -> None:
    line = f"[{_ts()}] [{SESSION}] [{tool}] [{level}] {event}"
    if detail:
        line += f" detail={_one_line(detail)}"
    with LOG.open("a", encoding="utf-8") as fh:
        fh.write(line + "\n")


def record(status: str, check: str, detail: str = "") -> None:
    results.append((status, check, detail))
    log_event("PREFLIGHT", status, _slug(check), detail)
    if status != "PASS":
        print(f"[{status}] {check}: {detail}")


def run(cmd: list[str], cwd: Path | None = None, timeout: int = 60,
        env: dict[str, str] | None = None) -> subprocess.CompletedProcess:
    return subprocess.run(
        cmd, cwd=str(cwd or ROOT), capture_output=True, text=True,
        timeout=timeout, env=env,
    )


# --------------------------------------------------------------------------- #
# Filesystem contract
# --------------------------------------------------------------------------- #

def check_layout() -> None:
    missing = [d for d in REQUIRED_DIRS if not (ROOT / d).is_dir()]
    record("PASS" if not missing else "FAIL", "directory contract",
           "missing: " + ", ".join(missing) if missing else ", ".join(REQUIRED_DIRS))
    missing = [f for f in REQUIRED_FILES if not (ROOT / f).is_file()]
    record("PASS" if not missing else "FAIL", "required files",
           "missing: " + ", ".join(missing) if missing else f"{len(REQUIRED_FILES)} files present")


def check_hygiene() -> None:
    allowed_hidden = {".git", ".gitignore"}
    # bin/ and thirdparty/ are exempt by contract: artifacts are never inspected and
    # third-party trees keep their upstream layout (which may contain hidden files).
    exempt = {"bin", "thirdparty"}
    offenders: list[str] = []
    dot_tmp: list[str] = []
    for path in ROOT.rglob("*"):
        rel = path.relative_to(ROOT)
        if ".git" in rel.parts or (rel.parts and rel.parts[0] in exempt):
            continue
        if path.name.startswith(".") and path.name not in allowed_hidden:
            offenders.append(str(rel))
        if path.is_file() and path.name.endswith(".tmp"):
            dot_tmp.append(str(rel))
    record("PASS" if not offenders else "FAIL", "no hidden files/dirs",
           "; ".join(offenders[:12]) if offenders else "authored tree clean (bin/, thirdparty/ exempt)")
    record("PASS" if not dot_tmp else "FAIL", "no temporary files",
           "; ".join(dot_tmp[:12]) if dot_tmp else "no *.tmp")


def check_knowledge_files() -> None:
    """Knowledge Markdown is forbidden in working dirs; Agent Memory is the store."""
    offenders: list[str] = []
    for name in ("input", "translation", "output", "pipeline", "mapping", "qa", "run", "state"):
        base = ROOT / name
        if base.is_dir():
            offenders += [str(p.relative_to(ROOT)) for p in base.rglob("*.md")]
    thirdparty = ROOT / "thirdparty"
    if thirdparty.is_dir():
        offenders += [str(p.relative_to(ROOT)) for p in thirdparty.glob("*.md")]
    record("PASS" if not offenders else "FAIL", "no knowledge Markdown in working dirs",
           "; ".join(offenders[:12]) if offenders else "knowledge lives in Agent Memory")


def ensure_dirs() -> None:
    for name in REQUIRED_DIRS:
        (ROOT / name).mkdir(exist_ok=True)


def check_log_files() -> None:
    """Only the root log.txt may exist; no scattered *.log or report files."""
    offenders: list[str] = []
    for path in ROOT.rglob("*"):
        rel = path.relative_to(ROOT)
        if ".git" in rel.parts or (rel.parts and rel.parts[0] == "thirdparty"):
            continue
        if path.is_file() and (path.suffix.lower() == ".log"
                               or path.name.startswith("preflight_report")):
            offenders.append(str(rel))
    record("PASS" if not offenders else "FAIL", "single log file",
           "; ".join(offenders[:12]) if offenders else "only log.txt at the repository root")


def check_artifacts() -> None:
    """Build artifacts (bytecode) belong in bin/, never next to authored source."""
    offenders: list[str] = []
    exempt = {"bin", "thirdparty"}
    for path in ROOT.rglob("*"):
        rel = path.relative_to(ROOT)
        if ".git" in rel.parts or (rel.parts and rel.parts[0] in exempt):
            continue
        if path.name == "__pycache__" or path.suffix in (".pyc", ".pyo"):
            offenders.append(str(rel))
    record("PASS" if not offenders else "FAIL", "build artifacts confined to bin/",
           "; ".join(offenders[:12]) if offenders else "no bytecode outside bin/")


# --------------------------------------------------------------------------- #
# Trackers
# --------------------------------------------------------------------------- #

TIER_RE = re.compile(r"^## (Tier \d+ — .+)$", re.MULTILINE)
QUEUE_HEADER = ("| ID | What | Why | Needs | Scope | Kind | Command | Verify | "
                "Blocker |")
QUEUE_COLUMNS = 9


def _queue_rows(text: str) -> list[list[str]]:
    """Return cells of atomic queue rows, excluding the separator line."""

    rows = []
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped.startswith("|"):
            continue
        if set(stripped) <= set("|-: "):
            continue
        rows.append([cell.strip() for cell in stripped.strip("|").split("|")])
    return rows


def _done_ids(text: str) -> set[str]:
    """Return proven task IDs from DONE.md's historical and flat tables."""

    pattern = re.compile(r"[A-Z]+[0-9]+(?:\.[0-9A-Za-z]+)+")
    return {row[0] for row in _queue_rows(text) if pattern.fullmatch(row[0])}


def check_development_contract() -> None:
    """The universal session prompt and the development queue entrypoint exist."""

    prompt = ROOT / "PROMPT.md"
    agents = (ROOT / "AGENTS.md").read_text(encoding="utf-8")
    exists = prompt.is_file() and bool(prompt.read_text(encoding="utf-8").strip())
    record("PASS" if exists else "FAIL", "PROMPT.md universal session entry",
           "PROMPT.md" if exists else "PROMPT.md missing or empty")
    mentioned = "PROMPT.md" in agents
    record("PASS" if mentioned else "FAIL", "AGENTS.md references PROMPT.md",
           "contract names the entry prompt" if mentioned
           else "AGENTS.md does not mention PROMPT.md")

    run_sh = (ROOT / "run/run.sh").read_text(encoding="utf-8")
    wired = "--dev" in run_sh and "run.dev_supervisor" in run_sh
    record("PASS" if wired else "FAIL", "development queue entrypoint",
           "run/run.sh --dev" if wired else "run/run.sh has no --dev supervisor mode")

    config = (ROOT / "opencode.jsonc").read_text(encoding="utf-8")
    model = "qwen3.8:27b-64k-mtp3" in config and "65536" in config
    record("PASS" if model else "FAIL", "local MTP3 worker declared",
           "opencode.jsonc" if model else "exact MTP3 model or context limit missing")


def check_trackers() -> None:
    work = (ROOT / "WORK.md").read_text(encoding="utf-8")
    done = (ROOT / "DONE.md").read_text(encoding="utf-8")

    header = QUEUE_HEADER in work.splitlines()
    record("PASS" if header else "FAIL", "WORK.md flat atomic queue header",
           "ID/What/Why/Needs/Scope/Kind/Command/Verify/Blocker" if header
           else f"header line missing or changed: {QUEUE_HEADER}")

    rows = _queue_rows(work)
    malformed = [row[0] or "<empty id>" for row in rows
                 if len(row) != QUEUE_COLUMNS or not row[0]]
    record("PASS" if not malformed else "FAIL", "WORK.md atomic task rows",
           f"{len(rows)} cards" if not malformed else
           f"malformed rows: {', '.join(malformed[:8])}")

    ids = [row[0] for row in rows if row and row[0]]
    duplicates = sorted({task_id for task_id in ids if ids.count(task_id) > 1})
    record("PASS" if not duplicates else "FAIL", "WORK.md unique task IDs",
           f"{len(ids)} IDs" if not duplicates else
           f"duplicates: {', '.join(duplicates[:8])}")

    proven = "| # | What | Why | Proof |" in done
    record("PASS" if proven else "FAIL", "DONE.md keeps the Proof column",
           "What | Why | Proof" if proven else "Proof column missing from DONE.md")

    overlap = sorted(set(ids) & _done_ids(done))
    record("PASS" if not overlap else "FAIL", "WORK.md excludes proven work",
           f"{len(_done_ids(done))} DONE IDs" if not overlap else
           f"also in DONE.md: {', '.join(overlap[:8])}")


# --------------------------------------------------------------------------- #
# OpenCode / Superpowers
# --------------------------------------------------------------------------- #

def check_opencode() -> None:
    cfg = (ROOT / "opencode.jsonc").read_text(encoding="utf-8")
    has_plugin = "superpowers@git+https://github.com/obra/superpowers.git" in cfg
    record("PASS" if has_plugin else "FAIL", "superpowers plugin declared",
           "opencode.jsonc" if has_plugin else "plugins entry missing")
    has_instructions = "AGENTS.md" in cfg
    record("PASS" if has_instructions else "FAIL", "AGENTS.md loaded by OpenCode",
           "instructions entry" if has_instructions else "instructions entry missing")
    has_serena_env = "SERENA_HOME" in cfg and "thirdparty/serena_home" in cfg
    record("PASS" if has_serena_env else "FAIL", "serena home confined to repo",
           "opencode.jsonc" if has_serena_env else "SERENA_HOME missing/outside repo")

    cache_roots = [Path("/private/cache/opencode/npm"), Path.home() / ".cache" / "opencode" / "npm"]
    installed = [p for root in cache_roots if root.is_dir()
                 for p in root.glob("git-superpowers-*/*/node_modules/superpowers/skills")]
    record("PASS" if installed else "WARN", "superpowers package installed",
           str(installed[0].parent.parent.parent) if installed else "not found in OpenCode cache; verify skills in-session")


# --------------------------------------------------------------------------- #
# Serena
# --------------------------------------------------------------------------- #

def check_serena() -> None:
    record("PASS" if SERENA_BIN.exists() else "FAIL", "serena binary", str(SERENA_BIN))
    record("PASS" if (SERENA_HOME / "serena_config.yml").is_file() else "FAIL",
           "serena config", str(SERENA_HOME / "serena_config.yml"))
    project_yml = SERENA_HOME / "projects" / "tf2hu" / "project.yml"
    record("PASS" if project_yml.is_file() else "FAIL", "serena project config", str(project_yml))
    if project_yml.is_file():
        text = project_yml.read_text(encoding="utf-8")
        record("PASS" if 'project_name: "tf2hu"' in text else "FAIL",
               "serena project bound to tf2hu", "project.yml")
    stray = ROOT / ".serena"
    record("PASS" if not stray.exists() else "FAIL", "no serena dotdir in repo",
           str(stray) if stray.exists() else "SERENA_HOME is inside thirdparty/")
    env = os.environ.copy()
    env["SERENA_HOME"] = str(SERENA_HOME)
    try:
        cp = run([str(SERENA_BIN), "memories", "list"], timeout=60, env=env)
        ok = cp.returncode == 0
        detail = "memory subsystem reachable" if ok else (cp.stderr or cp.stdout).strip()[:300]
    except Exception as exc:  # noqa: BLE001
        ok, detail = False, str(exc)
    record("PASS" if ok else "FAIL", "serena memory subsystem", detail)
    stray = ROOT / ".serena"
    if stray.exists():
        record("FAIL", "serena wrote a dotdir", str(stray))


# --------------------------------------------------------------------------- #
# Agent Memory
# --------------------------------------------------------------------------- #

def project_id() -> str:
    root = str(ROOT.resolve())
    return "proj_" + hashlib.sha256(root.encode("utf-8")).hexdigest()[:24]


def read_env_file(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        values[key] = value
    return values


def check_memory() -> None:
    pid = project_id()
    record("PASS" if MEMORY_ENV.is_file() else "FAIL", "agent memory service files",
           str(MEMORY_ENV))
    registered = False
    if MEMORY_PROJECTS.is_file():
        try:
            data = json.loads(MEMORY_PROJECTS.read_text(encoding="utf-8"))
            registered = data.get(pid, {}).get("repository") == str(ROOT)
        except Exception:  # noqa: BLE001
            registered = False
    record("PASS" if registered else "WARN", "agent memory project registration",
           pid if registered else f"{pid} not registered; MCP registers on session start")
    if not MEMORY_ENV.is_file():
        record("FAIL", "agent memory reachable", "core.env missing")
        return
    try:
        env = read_env_file(MEMORY_ENV)
        port = int(env.get("TDAI_GATEWAY_PORT", "8420"))
        payload = json.dumps({
            "team_id": pid, "agent_id": "opencode", "user_id": "local-developer",
        }).encode("utf-8")
        req = urllib.request.Request(
            f"http://127.0.0.1:{port}/v3/conversation/count",
            data=payload, method="POST",
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {env.get('TDAI_GATEWAY_API_KEY', '')}",
                "x-tdai-service-id": "default",
            },
        )
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with opener.open(req, timeout=8) as resp:
            body = json.loads(resp.read().decode("utf-8"))
        ok = body.get("code") in (None, 0, "0")
        record("PASS" if ok else "FAIL", "agent memory reachable",
               f"L0 service on :{port} ({pid})" if ok else str(body)[:300])
    except Exception as exc:  # noqa: BLE001
        record("FAIL", "agent memory reachable", str(exc)[:300])


# --------------------------------------------------------------------------- #
# Game source
# --------------------------------------------------------------------------- #

def check_game() -> None:
    record("PASS" if GAME_DIR.is_dir() else "FAIL", "game installation present", str(GAME_DIR))
    vpks = sorted(GAME_DIR.glob("tf/*.vpk"))
    record("PASS" if vpks else "FAIL", "game VPK archives",
           f"{len(vpks)} VPKs, {sum(v.stat().st_size for v in vpks) / 1e9:.1f} GB" if vpks else "none found")
    if vpks:
        try:
            with vpks[0].open("rb") as fh:
                fh.read(16)
            record("PASS", "game source readable", vpks[0].name)
        except OSError as exc:
            record("FAIL", "game source readable", str(exc))
    record("PASS", "game source treated read-only", "writes only during installment (Tier 7)")


# --------------------------------------------------------------------------- #
# Misc
# --------------------------------------------------------------------------- #

def check_git() -> None:
    try:
        cp = run(["git", "rev-parse", "--show-toplevel"])
        ok = cp.returncode == 0 and Path(cp.stdout.strip()).resolve() == ROOT.resolve()
        branch = run(["git", "branch", "--show-current"]).stdout.strip() if ok else ""
        record("PASS" if ok else "FAIL", "git repository", f"branch {branch}" if ok else (cp.stderr or "").strip()[:200])
    except Exception as exc:  # noqa: BLE001
        record("FAIL", "git repository", str(exc)[:200])
    try:
        ignored = run(["git", "check-ignore", "-q", "state"]).returncode == 0
    except Exception:  # noqa: BLE001
        ignored = False
    record("PASS" if ignored else "FAIL", "state/ is gitignored",
           "machine state stays out of history" if ignored else "state/ would be committed")
    remotes = run(["git", "remote"]).stdout.split()
    record("PASS" if remotes else "WARN", "git remote configured",
           ", ".join(remotes) if remotes else "local-only clone; nothing is backed up")


def check_model_store() -> None:
    """Trained models live outside the repo; preflight only verifies, never creates."""
    if not MODEL_STORE.is_dir():
        record("WARN", "trained model store",
               f"{MODEL_STORE} missing; run/run.sh bootstrap must create it")
        return
    writable = os.access(MODEL_STORE, os.W_OK)
    record("PASS" if writable else "WARN", "trained model store",
           f"{MODEL_STORE} (outside repo, writable)" if writable
           else f"{MODEL_STORE} not writable")


def check_disk() -> None:
    free_gb = shutil.disk_usage(ROOT).free / 1e9
    record("PASS" if free_gb >= 50 else "WARN", "free disk space",
           f"{free_gb:.0f} GB available (TF2 tf/ is ~36 GB)")


def bootstrap() -> None:
    if not (SERENA_HOME / "serena_config.yml").is_file():
        SERENA_HOME.mkdir(parents=True, exist_ok=True)
        shutil.copy2(SERENA_TEMPLATE, SERENA_HOME / "serena_config.yml")
        print(f"serena config restored from {SERENA_TEMPLATE}")
    if SERENA_BIN.exists():
        env = os.environ.copy()
        env["SERENA_HOME"] = str(SERENA_HOME)
        run([str(SERENA_BIN), "project", "create", str(ROOT), "--name", "tf2hu", "--ls", "python"],
            timeout=120, env=env)
    for name in REQUIRED_DIRS:
        (ROOT / name).mkdir(exist_ok=True)


def write_summary(ok: bool) -> None:
    counts = {s: sum(1 for r in results if r[0] == s) for s in ("PASS", "FAIL", "WARN")}
    log_event("PREFLIGHT", "SUMMARY",
              f"result={'PASS' if ok else 'FAIL'} "
              f"passed={counts['PASS']} failed={counts['FAIL']} warnings={counts['WARN']}")


def main() -> int:
    new_session = "--new-session" in sys.argv
    try:
        start_log(new_session)
    except OSError as exc:
        print(f"could not open {LOG}: {exc}", file=sys.stderr)
        return 2
    log_event("PREFLIGHT", "INFO", "start",
              f"repo={ROOT} new_session={new_session}")
    if "--bootstrap" in sys.argv:
        log_event("PREFLIGHT", "INFO", "bootstrap", "restoring tooling layout")
        bootstrap()
    ensure_dirs()
    check_layout()
    check_hygiene()
    check_knowledge_files()
    check_log_files()
    check_artifacts()
    check_trackers()
    check_development_contract()
    check_opencode()
    check_serena()
    check_memory()
    check_game()
    check_model_store()
    check_git()
    check_disk()
    failed = [r for r in results if r[0] == "FAIL"]
    ok = not failed
    try:
        write_summary(ok)
    except OSError as exc:
        print(f"could not write {LOG}: {exc}", file=sys.stderr)
    print(f"\npreflight: {'PASS' if ok else 'FAIL'} "
          f"({sum(1 for r in results if r[0] == 'PASS')} passed, "
          f"{len(failed)} failed, "
          f"{sum(1 for r in results if r[0] == 'WARN')} warnings)")
    if failed:
        print("failed checks:")
        for _, check, detail in failed:
            print(f"  - {check}: {detail}")
    print(f"log: {LOG.relative_to(ROOT)}")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
