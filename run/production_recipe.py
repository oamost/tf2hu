"""Content fingerprints for the effective dubbing production runtime."""
import hashlib
import json
import re
from collections.abc import Mapping
from pathlib import Path
import subprocess


def linked_libraries(
    executable: Path, *, env: Mapping[str, str] | None = None
) -> dict[str, Path]:
    """Inspect ELF link targets without loading code or probing a GPU.

    The resolved soname and bytes both matter: a replacement under the same
    soname must not inherit the previous recipe identity.

    ``env`` is an optional explicit loader environment handed to ``ldd``
    verbatim (never merged into ``os.environ``). Each distinct
    ``LD_LIBRARY_PATH`` therefore resolves to its own selected path, and a
    resolved path containing spaces stays complete. A nonempty explicit
    ``LD_PRELOAD`` override fails closed: a missing preloaded dependency
    (``=> not found``) is detected on stdout or stderr even at a zero exit,
    and preloaded dependencies that cannot be proven are rejected rather than
    silently dropped from the mapping.

    Failures raise ``ValueError``: missing executable, command error, timeout,
    any ``=> not found`` soname (never a partial mapping), or an unproven
    ``LD_PRELOAD`` override. Only a verified non-dynamic or statically linked
    file yields ``{}``.
    """
    if not executable.is_file():
        raise ValueError(
            f"cannot resolve linked libraries: {executable} is not a file"
        )
    try:
        result = subprocess.run(
            ["ldd", str(executable)],
            capture_output=True,
            text=True,
            check=False,
            timeout=15,
            env=env,
        )
    except subprocess.TimeoutExpired:
        raise ValueError(
            f"ldd timed out after 15 seconds resolving linked libraries: {executable}"
        ) from None
    if "not a dynamic executable" in result.stdout or "statically linked" in result.stdout:
        return {}
    if result.returncode:
        message = (
            f"ldd exited {result.returncode} resolving linked libraries: "
            f"{executable}"
        )
        detail = (result.stderr or result.stdout or "").strip()
        if detail:
            message = f"{message} ({detail})"
        raise ValueError(message)
    address_suffix = re.compile(r"\s*\(0x[0-9a-fA-F]+\)\s*$")
    paths = {}
    for line in result.stdout.splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        if "=>" not in stripped:
            resolved = address_suffix.sub("", stripped).strip()
            if resolved.startswith("/"):
                paths[Path(resolved).name] = Path(resolved)
            continue
        pieces = stripped.split("=>", 1)
        soname, rest = pieces[0].strip(), pieces[1].strip()
        if not soname or rest == "not found":
            continue
        resolved = address_suffix.sub("", rest).strip()
        if resolved.startswith("/"):
            paths[soname] = Path(resolved)
    missing = []
    for line in (result.stdout or "").splitlines() + (result.stderr or "").splitlines():
        stripped = line.strip()
        if "=>" not in stripped:
            continue
        pieces = stripped.split("=>", 1)
        soname, rest = pieces[0].strip(), pieces[1].strip()
        if rest == "not found" and soname:
            missing.append(soname)
    preloaded = (
        str(env.get("LD_PRELOAD", "")).strip() if env is not None else ""
    )
    if missing:
        names = ", ".join(sorted(set(missing)))
        if preloaded:
            raise ValueError(
                f"ldd could not resolve LD_PRELOAD dependencies: {names} "
                f"(LD_PRELOAD={env['LD_PRELOAD']!r}, executable: {executable})"
            )
        raise ValueError(
            f"ldd could not resolve: {names} (executable: {executable})"
        )
    if preloaded:
        raise ValueError(
            "cannot verify LD_PRELOAD dependencies: an explicit nonempty "
            f"LD_PRELOAD override ({env['LD_PRELOAD']!r}) may not yield a "
            f"partial mapping (executable: {executable})"
        )
    return paths


def _sha256_file(path: Path) -> str:
    """SHA-256 of a file's actual bytes in stable 1 MiB blocks."""
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


class PlanningSnapshot:
    """Caller-owned measurements for ONE immutable planning scope.

    Never retain this across execution, publication, final QA or a new plan.
    Paths are deduplicated by resolved spelling, not metadata: the first read
    always hashes actual bytes. ``values`` holds selection-keyed inventories and
    identities, not a process-lifetime cache. Callers must key all effective
    settings (including loader environments) when reusing derived values.
    """

    def __init__(self):
        self._digests: dict[Path, str] = {}
        self.values: dict[tuple, object] = {}

    def sha256(self, path: Path, *, measure=None) -> str:
        path = Path(path).resolve()
        if path not in self._digests:
            self._digests[path] = (measure or _sha256_file)(path)
        return self._digests[path]

    def record_sha256(self, path: Path, digest: str) -> None:
        """Share a live byte measurement returned by an external validator."""
        self._digests.setdefault(Path(path).resolve(), digest)

    def memoize(self, key: tuple, measure):
        if key not in self.values:
            self.values[key] = measure()
        return self.values[key]


def _selected_directory_files(root: Path, *, snapshot: PlanningSnapshot | None = None) -> dict[str, str]:
    """Bind every regular-file member of a selected directory, deterministically.

    Traversal is sorted per directory and keyed by relative POSIX path, so the
    result never depends on filesystem enumeration order. Members are bound
    regardless of suffix. A symlink must resolve inside the selected tree and
    binds its target's bytes; a symlink escaping the tree, one creating an
    ancestor/cycle (or re-entering an already walked directory, which would
    duplicate bytes under a second path), or one that does not resolve to a
    regular file or directory is rejected with ``ValueError``.
    """
    tree_root = root.resolve()
    files: dict[str, str] = {}
    walked: set[Path] = {tree_root}

    def fail(relative: str, reason: str) -> ValueError:
        return ValueError(
            f"selected tree {root}: member {relative!r} {reason}"
        )

    def walk(directory: Path, prefix: str) -> None:
        for entry in sorted(directory.iterdir(), key=lambda item: item.name):
            relative = f"{prefix}/{entry.name}" if prefix else entry.name
            if entry.is_symlink():
                target = entry.resolve()
                try:
                    target.relative_to(tree_root)
                except ValueError:
                    raise fail(
                        relative,
                        f"escapes the selected tree (target: {target})",
                    ) from None
                if entry.is_file():
                    files[relative] = snapshot.sha256(entry) if snapshot is not None else _sha256_file(entry)
                elif entry.is_dir():
                    if target in walked:
                        raise fail(
                            relative,
                            "creates a cycle or revisits an already walked "
                            f"directory (target: {target})",
                        ) from None
                    walked.add(target)
                    walk(target, relative)
                else:
                    raise fail(
                        relative,
                        "does not resolve to a regular file or directory "
                        f"(target: {target})",
                    ) from None
            elif entry.is_dir():
                walked.add(entry.resolve())
                walk(entry, relative)
            elif entry.is_file():
                files[relative] = snapshot.sha256(entry) if snapshot is not None else _sha256_file(entry)
            # Non-regular entries (sockets, FIFOs, devices) carry no bytes.

    walk(tree_root, "")
    return dict(sorted(files.items()))


def fingerprint_paths(
    paths: dict[str, Path | None],
    *,
    required: frozenset[str] = frozenset(),
    snapshot: PlanningSnapshot | None = None,
) -> str:
    """Hash selected assets and explicit missing markers in stable order.

    An explicitly selected file binds its exact bytes and a selected directory
    binds the bytes of every regular-file member, regardless of suffix, so a
    same-size replacement of any selected file changes the identity. ``None``
    (or a nonexistent path) records an explicit absence marker whose identity
    is distinct from the present asset. A name in ``required`` whose asset is
    missing raises ``ValueError`` naming that entry; a present required asset
    fingerprints identically to a non-required one.
    An optional caller-owned ``snapshot`` shares byte reads within one plan;
    omitted snapshots always measure fresh. Validation is never memoized here.
    """
    values = {}
    for name, path in sorted(paths.items()):
        if path is not None:
            path = Path(path)
        if path is not None and path.is_file():
            values[name] = {
                "path": str(path.resolve()),
                "files": {".": snapshot.sha256(path) if snapshot is not None else _sha256_file(path)},
            }
            continue
        if path is not None and path.is_dir():
            values[name] = {
                "path": str(path.resolve()),
                "files": _selected_directory_files(path, snapshot=snapshot),
            }
            continue
        if name in required:
            detail = "(explicit None marker)" if path is None else f"(path: {path})"
            raise ValueError(f"required asset {name!r} is missing {detail}")
        values[name] = None
    return hashlib.sha256(json.dumps(values, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
