"""Content fingerprints for the effective dubbing production runtime."""
import hashlib
import json
from pathlib import Path
import subprocess


def linked_libraries(executable: Path) -> dict[str, Path]:
    """Inspect ELF link targets without loading code or probing a GPU.

    The resolved soname and bytes both matter: a replacement under the same
    soname must not inherit the previous recipe identity.
    """
    if not executable.is_file():
        return {}
    try:
        result = subprocess.run(["ldd", str(executable)], capture_output=True,
                                text=True, check=False, timeout=15)
    except (OSError, subprocess.TimeoutExpired):
        return {}
    if result.returncode:
        return {}
    paths = {}
    for line in result.stdout.splitlines():
        tokens = line.strip().split()
        if "=>" in tokens:
            index = tokens.index("=>") + 1
            if index < len(tokens) and tokens[index].startswith("/"):
                paths[tokens[0]] = Path(tokens[index])
        elif tokens and tokens[0].startswith("/"):
            paths[Path(tokens[0]).name] = Path(tokens[0])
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
