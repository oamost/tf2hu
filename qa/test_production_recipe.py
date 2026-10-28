import inspect
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from run import production_recipe

ROOT = Path(__file__).resolve().parents[1]


class ProductionRecipeTests(unittest.TestCase):
    def test_tree_fingerprint_detects_same_size_dependency_replacement(self):
        with tempfile.TemporaryDirectory(dir=ROOT / "thirdparty/tmp") as directory:
            root = Path(directory)
            target = root / "dep.py"
            target.write_bytes(b"first")
            first = production_recipe.fingerprint_paths({"dep": target})
            target.write_bytes(b"other")
            second = production_recipe.fingerprint_paths({"dep": target})
            self.assertNotEqual(first, second)

    def test_missing_identity_is_explicit(self):
        with tempfile.TemporaryDirectory(dir=ROOT / "thirdparty/tmp") as directory:
            target = Path(directory) / "x"
            missing = production_recipe.fingerprint_paths({"dep": target})
            target.write_bytes(b"")
            self.assertNotEqual(missing, production_recipe.fingerprint_paths({"dep": target}))

    def test_package_tree_tracks_same_size_python_and_native_replacement(self):
        with tempfile.TemporaryDirectory(dir=ROOT / "thirdparty/tmp") as directory:
            package = Path(directory) / "package"
            package.mkdir()
            code = package / "code.py"
            native = package / "core.so"
            code.write_bytes(b"old")
            native.write_bytes(b"aaa")
            first = production_recipe.fingerprint_paths({"package": package})
            code.write_bytes(b"new")
            self.assertNotEqual(first, production_recipe.fingerprint_paths({"package": package}))
            code.write_bytes(b"old")
            native.write_bytes(b"bbb")
            self.assertNotEqual(first, production_recipe.fingerprint_paths({"package": package}))


class FakeLddResult:
    """Minimal stand-in for ``subprocess.CompletedProcess`` (CPU only, no ldd)."""

    def __init__(self, returncode, stdout="", stderr=""):
        self.returncode = returncode
        self.stdout = stdout
        self.stderr = stderr


def _fake_ldd(returncode=0, stdout="", stderr="", timeout=False):
    """Build a replacement for ``subprocess.run`` used by ``linked_libraries``.

    No real ``ldd`` is executed and no GPU or system library is touched: the
    fake only replaces the subprocess call recorded in ``run/production_recipe.py``.
    """

    def fake_run(cmd, *args, **kwargs):
        if timeout:
            raise subprocess.TimeoutExpired(cmd=cmd, timeout=kwargs.get("timeout"))
        return FakeLddResult(returncode=returncode, stdout=stdout, stderr=stderr)

    return fake_run


class LinkedLibraryResolutionTests(unittest.TestCase):
    """A01 RED contract for A02, ``run/production_recipe.py``.

    On success ``linked_libraries(executable: Path) -> dict[str, Path]`` maps
    each soname to its resolved path. On command failure (nonzero exit),
    timeout, or an unresolved ``=> not found`` soname it must raise a clear
    ``ValueError`` instead of returning a mapping that looks like a verified
    empty dependency set. A verified non-dynamic file (``not a dynamic
    executable`` / ``statically linked``) is legitimately ``{}`` and stays
    distinct from the failure cases above.
    """

    def _probe(self, directory):
        probe = Path(directory) / "probe"
        probe.write_bytes(b"\x7fELFsynthetic-not-real-bytes")
        return probe

    def test_command_failure_raises_clear_value_error(self):
        with tempfile.TemporaryDirectory(dir=ROOT / "thirdparty/tmp") as directory:
            probe = self._probe(directory)
            fake = _fake_ldd(returncode=1, stderr="ldd: probe: No such file or directory")
            with mock.patch.object(production_recipe.subprocess, "run", fake):
                with self.assertRaises(ValueError) as caught:
                    production_recipe.linked_libraries(probe)
        message = str(caught.exception)
        self.assertTrue(message, "ValueError must carry an actionable message")
        self.assertIn(probe.name, message)

    def test_timeout_raises_clear_value_error(self):
        with tempfile.TemporaryDirectory(dir=ROOT / "thirdparty/tmp") as directory:
            probe = self._probe(directory)
            fake = _fake_ldd(timeout=True)
            with mock.patch.object(production_recipe.subprocess, "run", fake):
                with self.assertRaises(ValueError) as caught:
                    production_recipe.linked_libraries(probe)
        message = str(caught.exception).lower()
        self.assertIn(probe.name.lower(), message)
        self.assertTrue(("timeout" in message) or ("timed out" in message), message)

    def test_unresolved_library_raises_clear_value_error(self):
        with tempfile.TemporaryDirectory(dir=ROOT / "thirdparty/tmp") as directory:
            probe = self._probe(directory)
            stdout = (
                "libok.so.1 => /lib/fake/libok.so.1 (0x00007f0000000000)\n"
                "\tlibmissing.so => not found\n"
            )
            fake = _fake_ldd(returncode=0, stdout=stdout)
            with mock.patch.object(production_recipe.subprocess, "run", fake):
                with self.assertRaises(ValueError) as caught:
                    production_recipe.linked_libraries(probe)
        self.assertIn("libmissing.so", str(caught.exception))

    def test_non_elf_classification_is_verified_empty_mapping(self):
        with tempfile.TemporaryDirectory(dir=ROOT / "thirdparty/tmp") as directory:
            probe = self._probe(directory)
            fake = _fake_ldd(returncode=0, stdout="not a dynamic executable\n")
            with mock.patch.object(production_recipe.subprocess, "run", fake):
                result = production_recipe.linked_libraries(probe)
        self.assertEqual(result, {})

    def test_statically_linked_is_verified_empty_mapping(self):
        with tempfile.TemporaryDirectory(dir=ROOT / "thirdparty/tmp") as directory:
            probe = self._probe(directory)
            fake = _fake_ldd(returncode=0, stdout="statically linked\n")
            with mock.patch.object(production_recipe.subprocess, "run", fake):
                result = production_recipe.linked_libraries(probe)
        self.assertEqual(result, {})

    def test_success_maps_sonames_to_resolved_paths(self):
        with tempfile.TemporaryDirectory(dir=ROOT / "thirdparty/tmp") as directory:
            probe = self._probe(directory)
            stdout = "libok.so.1 => /lib/fake/libok.so.1 (0x00007f0000000000)\n"
            fake = _fake_ldd(returncode=0, stdout=stdout)
            with mock.patch.object(production_recipe.subprocess, "run", fake):
                result = production_recipe.linked_libraries(probe)
        self.assertEqual(result, {"libok.so.1": Path("/lib/fake/libok.so.1")})


class LinkedLibraryLoaderEnvironmentTests(unittest.TestCase):
    """A03 RED contract for A04, ``run/production_recipe.py``.

    Frozen interface: ``linked_libraries(executable, *, env=None)`` with a
    keyword-only ``env: Mapping[str, str] | None``. The explicit environment
    must reach the subprocess call; distinct ``LD_LIBRARY_PATH`` environments
    must each keep their own selected absolute path; resolved paths containing
    spaces must stay complete; and an ``LD_PRELOAD`` whose loaded dependencies
    cannot be proven must fail closed with ``ValueError`` even on a zero
    subprocess exit. No real ``ldd`` runs: ``subprocess.run`` is mocked and
    the executable is a synthetic file.
    """

    def _probe(self, directory):
        probe = Path(directory) / "probe"
        probe.write_bytes(b"\x7fELFsynthetic-not-real-bytes")
        return probe

    def test_interface_exposes_keyword_only_env_parameter(self):
        parameters = inspect.signature(production_recipe.linked_libraries).parameters
        self.assertIn("env", parameters)
        self.assertEqual(parameters["env"].kind, inspect.Parameter.KEYWORD_ONLY,
                         "env must be keyword-only so the legacy positional call stays valid")
        self.assertIsNone(parameters["env"].default)

    def test_explicit_ld_library_path_environments_resolve_distinct_paths(self):
        cases = (
            ("/opt/stack one", Path("/opt/stack one/libvec.so.1")),
            ("/opt/stack two", Path("/opt/stack two/libvec.so.1")),
        )
        for base, expected in cases:
            with tempfile.TemporaryDirectory(dir=ROOT / "thirdparty/tmp") as directory:
                probe = self._probe(directory)

                def fake_run(cmd, *args, **kwargs):
                    passed = kwargs.get("env")
                    self.assertIsNotNone(passed, "the explicit env must reach subprocess.run")
                    line = f"libvec.so.1 => {passed['LD_LIBRARY_PATH']}/libvec.so.1 (0x7f00)\n"
                    return FakeLddResult(returncode=0, stdout=line)

                with mock.patch.object(production_recipe.subprocess, "run", fake_run):
                    result = production_recipe.linked_libraries(
                        probe, env={"LD_LIBRARY_PATH": base}
                    )
            self.assertEqual(result, {"libvec.so.1": expected})

    def test_resolved_path_containing_spaces_is_complete(self):
        with tempfile.TemporaryDirectory(dir=ROOT / "thirdparty/tmp") as directory:
            probe = self._probe(directory)

            def fake_run(cmd, *args, **kwargs):
                self.assertIsNotNone(kwargs.get("env"), "the explicit env must reach subprocess.run")
                line = "libspaced.so.2 => /opt/runtime libs/libspaced.so.2 (0x7f01)\n"
                return FakeLddResult(returncode=0, stdout=line)

            with mock.patch.object(production_recipe.subprocess, "run", fake_run):
                result = production_recipe.linked_libraries(
                    probe, env={"LD_LIBRARY_PATH": "/opt/runtime libs"}
                )
        expected = Path("/opt/runtime libs/libspaced.so.2")
        self.assertEqual(result.get("libspaced.so.2"), expected,
                         "resolved path with spaces must be a complete Path, never truncated")

    def test_unresolved_ld_preload_dependency_raises_despite_zero_exit(self):
        with tempfile.TemporaryDirectory(dir=ROOT / "thirdparty/tmp") as directory:
            probe = self._probe(directory)
            stdout = (
                "libhook.so => /opt/loaders/libhook.so (0x7f02)\n"
                "\tlibhookdep.so => not found\n"
            )

            def fake_run(cmd, *args, **kwargs):
                self.assertIsNotNone(kwargs.get("env"), "the explicit env must reach subprocess.run")
                return FakeLddResult(returncode=0, stdout=stdout)

            with mock.patch.object(production_recipe.subprocess, "run", fake_run):
                with self.assertRaises(ValueError) as caught:
                    production_recipe.linked_libraries(
                        probe, env={"LD_PRELOAD": "libhook.so"}
                    )
        message = str(caught.exception)
        self.assertTrue(message, "ValueError must carry an actionable message")
        low = message.lower()
        self.assertTrue(("preload" in low) or ("libhook" in low), message)

    def test_unproven_ld_preload_dependencies_fail_closed(self):
        with tempfile.TemporaryDirectory(dir=ROOT / "thirdparty/tmp") as directory:
            probe = self._probe(directory)
            stdout = "libhook.so => /opt/loaders/libhook.so (0x7f03)\n"

            def fake_run(cmd, *args, **kwargs):
                self.assertIsNotNone(kwargs.get("env"), "the explicit env must reach subprocess.run")
                return FakeLddResult(returncode=0, stdout=stdout)

            with mock.patch.object(production_recipe.subprocess, "run", fake_run):
                with self.assertRaises(ValueError) as caught:
                    production_recipe.linked_libraries(
                        probe, env={"LD_PRELOAD": "/opt/loaders/libhook.so"}
                    )
        message = str(caught.exception)
        self.assertTrue(message, "ValueError must carry an actionable message")
        self.assertIn("preload", message.lower(), message)


if __name__ == "__main__":
    unittest.main()
