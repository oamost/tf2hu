"""Content fingerprints for the effective dubbing production runtime."""
import hashlib
import json
from pathlib import Path
import subprocess


def linked_libraries(executable: Path) -> dict[str, Path]:
    """Inspect ELF link targets without loading code or probing a GPU.

    The resolved soname and bytes both matter: a replacement under the same
    soname must not inherit the previous recipe identity.

    Failures raise ``ValueError``: missing executable, command error, timeout,
    or any soname that resolves to ``not found`` (never a partial mapping).
    Only a verified non-dynamic or statically linked file yields ``{}``.
    """
    if not executable.is_file():
        raise ValueError(
            f"cannot resolve linked libraries: {executable} is not a file"
        )
    try:
        result = subprocess.run(["ldd", str(executable)], capture_output=True,
                                text=True, check=False, timeout=15)
    except subprocess.TimeoutExpired:
        raise ValueError(
            f"ldd timed out after 15 seconds resolving linked libraries: {executable}"
        ) from None
    if "not a dynamic executable" in result.stdout or "statically linked" in result.stdout:
        return {}
    if result.returncode:
        message = f"ldd exited {result.returncode} resolving linked libraries: {executable}"
        detail = (result.stderr or result.stdout or "").strip()
        if detail:
            message = f"{message} ({detail})"
        raise ValueError(message)
    paths = {}
    missing = []
    for line in result.stdout.splitlines():
        tokens = line.strip().split()
        if "=>" in tokens:
            index = tokens.index("=>") + 1
            if index + 1 < len(tokens) and tokens[index] == "not" and tokens[index + 1] == "found":
                missing.append(tokens[0])
            elif index < len(tokens) and tokens[index].startswith("/"):
                paths[tokens[0]] = Path(tokens[index])
        elif tokens and tokens[0].startswith("/"):
            paths[Path(tokens[0]).name] = Path(tokens[0])
    if missing:
        raise ValueError(
            f"ldd could not resolve: {', '.join(sorted(set(missing)))} "
            f"(executable: {executable})"
        )
    return paths


def fingerprint_paths(paths: dict[str, Path | None]) -> str:
    """Hash file/directory content and explicit missing markers in stable order."""
    values = {}
    for name, path in sorted(paths.items()):
        if path is None:
            values[name] = None
            continue
        path = Path(path)
        if path.is_file():
            members = ((path, "."),)
        elif path.is_dir():
            members = ((item, item.relative_to(path).as_posix())
                       for item in sorted(path.rglob("*"))
                       if item.is_file() and (item.suffix in (".py", ".so", ".json",
                                                              ".dll", ".dylib")
                                              or ".so." in item.name))
        else:
            values[name] = None
            continue
        files = {}
        for member, relative in members:
            digest = hashlib.sha256()
            with member.open("rb") as stream:
                for block in iter(lambda: stream.read(1024 * 1024), b""):
                    digest.update(block)
            files[relative] = digest.hexdigest()
        values[name] = {"path": str(path.resolve()), "files": files}
    return hashlib.sha256(json.dumps(values, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
