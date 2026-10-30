import hashlib
import importlib
import inspect
import json
import os
import subprocess
import sys
import tempfile
import unittest
import wave
from pathlib import Path
from unittest import mock

from pipeline.synthesis_request import Reference, Sampling
from pipeline.voice_synth import (SpeakerVoiceProfile, SynthLineSpec,
                                  build_speaker_requests, profile_fingerprint,
                                  synthesize_speaker_batch)

ROOT = Path(__file__).resolve().parent.parent


def _write_test_wav(path, *, seconds=0.5, sample_rate=44100, level=7000,
                    channels=1):
    """Write a small PCM WAV the final-artifact checks can actually decode."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    frames = max(1, int(seconds * sample_rate))
    samples = bytearray()
    for index in range(frames * channels):
        value = int(level) if index % 2 == 0 else -int(level)
        samples.extend(value.to_bytes(2, "little", signed=True))
    with wave.open(str(path), "wb") as handle:
        handle.setnchannels(channels)
        handle.setsampwidth(2)
        handle.setframerate(sample_rate)
        handle.writeframes(bytes(samples))


def _mock_rvc_model(directory, *, model_bytes=b"model", dataset_hash="dataset"):
    """Create the model identity files current voice_synth conversion expects."""
    directory = Path(directory)
    (directory / "infer").mkdir(parents=True, exist_ok=True)
    (directory / "model.pth").write_bytes(model_bytes)
    (directory / "added_IVF.index").touch()
    (directory / "provenance.txt").write_text(json.dumps({
        "model_hash": hashlib.sha256(model_bytes).hexdigest(),
        "dataset_hash": dataset_hash}), encoding="utf-8")
    return directory


def _mock_final_checks(target, *, grade, gate_passed=True, verifier=None,
                       problems=None):
    """Build complete, hash-bound final evidence for a fully mocked encoder.

    The grade measurements are measured from the real staged bytes; only the
    caller-level encoder/validator boundary is mocked in legacy runner tests.
    """
    from run.generate_dub import FINAL_CHECKS_VERSION
    target = Path(target)
    digest = hashlib.sha256(target.read_bytes()).hexdigest()
    gate_passed = bool(gate_passed)
    problems = list(problems or ([] if gate_passed else ["final gate failure"]))
    grade_passed = bool(grade.get("passed"))
    passed = bool(grade_passed and gate_passed)
    if passed:
        verdict = "pass" if grade.get("verdict") == "pass" else "review"
    else:
        verdict = "fail"
    return {
        "version": FINAL_CHECKS_VERSION,
        "sha256": digest,
        "passed": passed,
        "verdict": verdict,
        "problems": list(grade.get("problems") or []) + problems,
        "grade": grade,
        "validator": {
            "passed": gate_passed, "problems": problems,
            "gate": {"path": str(target),
                     "similarity": 1.0 if gate_passed else 0.2,
                     "passed": gate_passed, "problems": problems},
            "verifier": verifier},
        "output_path": str(target),
    }


def _mock_encode_target(target, *, seconds=0.5, gate_passed=True, verifier=None,
                        problems=None):
    """Write a decodable final WAV and return complete publication evidence."""
    from run.generate_dub import _grade_final_candidate
    target = Path(target)
    _write_test_wav(target, seconds=seconds)
    grade = _grade_final_candidate(
        target, target_seconds=None,
        expected_container=target.suffix.lower().lstrip("."),
        sample_rate=44100, runner=subprocess.run)
    data = target.read_bytes()
    return {"output_path": str(target), "bytes": len(data),
            "sha256": hashlib.sha256(data).hexdigest(),
            "final_checks": _mock_final_checks(
                target, grade=grade, gate_passed=gate_passed,
                verifier=verifier, problems=problems)}


def _valid_model(store, speaker, data=None):
    """Write a model bundle whose own record proves a current gate PASS."""
    data = data or f"{speaker} production weights".encode()
    directory = Path(store) / speaker
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "model.pth").write_bytes(data)
    digest = hashlib.sha256(data).hexdigest()
    from qa.rvc_roundtrip import CRITERIA_VERSION
    (directory / "provenance.txt").write_text(json.dumps({
        "model_hash": digest,
        "validation": {"passed": True, "model_hash": digest,
                       "gate": {"status": "PASS",
                                "criteria_version": CRITERIA_VERSION}}}), encoding="utf-8")
    return digest


def _production_row(*, speaker, line_id, line_hash, model_sha256, recipe_hash,
                    voice_donor="", audio_sha256="", verdict="accept",
                    scope="recipe", date="2026-10-28"):
    return {
        "version": "1", "date": date, "scope": scope, "speaker": speaker,
        "line_id": line_id, "line_hash": line_hash, "model_sha256": model_sha256,
        "voice_donor": voice_donor, "recipe_hash": recipe_hash,
        "audio_sha256": audio_sha256, "page_sha256": "a" * 64,
        "verdict": verdict, "note": "focused caller fixture"}


def _append_production(path, row):
    import csv
    from qa.signoff import PRODUCTION_COLUMNS
    path = Path(path)
    text = path.read_text(encoding="utf-8") if path.exists() else ""
    with path.open("a", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=PRODUCTION_COLUMNS,
                                delimiter="\t", lineterminator="\n")
        if not text:
            writer.writeheader()
        writer.writerow(row)
    return row


class _SyntheticRuntimeTests(unittest.TestCase):
    """Keep planner tests independent of installed multi-GB/GPU runtimes.

    The fake executable inventory has no ELF dependencies. Only its ldd boundary
    is substituted; the planner still hashes all selected files and libraries.
    Unknown executables retain the real fail-closed dependency resolver.
    """

    def setUp(self):
        super().setUp()
        from pipeline import drama3_adapter
        from run import generate_dub, production_recipe

        temporary = tempfile.TemporaryDirectory(dir=ROOT / "thirdparty/tmp")
        self.addCleanup(temporary.cleanup)
        self.runtime_root = Path(temporary.name)
        self.synthetic_executables = set()
        self.runtime_inventories = {}
        self._runtime_fixture(self.runtime_root)
        environment = mock.patch.dict(os.environ, {
            "PATH": str(self.runtime_root) + os.pathsep + os.environ.get("PATH", "")})
        environment.start()
        self.addCleanup(environment.stop)
        self.drama_model = self.runtime_root / "drama.gguf"
        self.drama_model.write_bytes(b"synthetic GGUF")
        patches = (
            mock.patch.object(drama3_adapter, "DEFAULT_MODEL_PATH", self.drama_model),
            mock.patch.object(drama3_adapter, "EXPECTED_MODEL_BYTES", 14),
            mock.patch.object(drama3_adapter, "EXPECTED_MODEL_SHA256",
                              hashlib.sha256(b"synthetic GGUF").hexdigest()),
        )
        for patch in patches:
            patch.start()
            self.addCleanup(patch.stop)

        real_links = production_recipe.linked_libraries
        real_fingerprint = generate_dub._external_tool_fingerprint
        self.real_fingerprint = real_fingerprint

        def links(executable, **kwargs):
            if Path(executable) not in self.synthetic_executables:
                return real_links(executable, **kwargs)
            if not Path(executable).is_file():
                raise ValueError(f"synthetic executable is missing: {executable}")
            return {}

        def fingerprint(**kwargs):
            root = kwargs.pop("root", self.runtime_root)
            kwargs.setdefault("ffmpeg", str(root / "ffmpeg"))
            kwargs.setdefault("cli_path", root / "thirdparty/audio.cpp-drama3/app/audiocpp_cli")
            kwargs.setdefault("spec_path", root / "thirdparty/audio.cpp-drama3/model_specs/fish_drama3.json")
            kwargs.setdefault("runtime_dir", root / "thirdparty/audio.cpp-bin/runtime")
            kwargs.setdefault("host_python", root / "thirdparty/venv/bin/python")
            kwargs.setdefault("rvc_python", root / "thirdparty/rvc_env/bin/python")
            kwargs.setdefault("rvc_root", root / "thirdparty/rvc")
            path = os.environ.get("PATH", "")
            if path.split(os.pathsep)[0] != str(root):
                path = str(root) + os.pathsep + path
            with mock.patch.dict(os.environ, {"PATH": path}):
                return real_fingerprint(**kwargs)

        def inventory(executable, *, packages, **kwargs):
            # Model the query boundary: unrequested packages must not sneak into
            # fingerprints merely because the fixture knows where they live.
            return {name: path for name, path in self.runtime_inventories[Path(executable)].items()
                    if not name.startswith("package/")
                    or name.split("/", 1)[1].split(".", 1)[0] in packages}

        for patch in (
            mock.patch.object(production_recipe, "linked_libraries", side_effect=links),
            mock.patch.object(generate_dub, "_external_tool_fingerprint",
                              side_effect=fingerprint),
            mock.patch.object(generate_dub, "_python_runtime_inventory", create=True,
                              side_effect=inventory),
        ):
            patch.start()
            self.addCleanup(patch.stop)

    def _runtime_fixture(self, root):
        for relative in ("thirdparty/audio.cpp-drama3/app/audiocpp_cli",
                         "thirdparty/rvc_env/bin/python",
                         "thirdparty/venv/bin/python", "ffmpeg", "ffprobe"):
            path = root / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b"synthetic executable")
            path.chmod(0o755)
            self.synthetic_executables.add(path)
        for name in ("fish_drama3.json",):
            path = root / "thirdparty/audio.cpp-drama3/model_specs" / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b"spec")
        from pipeline.drama3_adapter import REQUIRED_RUNTIME_LIBS
        for name in REQUIRED_RUNTIME_LIBS:
            path = root / "thirdparty/audio.cpp-bin/runtime" / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b"lib")
        for name in ("config.json", "preprocessor_config.json", "pytorch_model.bin"):
            path = root / "thirdparty/rvc/assets/hubert_base" / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b"asset")
        path = root / "thirdparty/rvc/assets/rmvpe/rmvpe.pt"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"asset")
        (root / "thirdparty/rvc/infer").mkdir(parents=True, exist_ok=True)
        (root / "thirdparty/rvc/infer/cli.py").write_bytes(b"cli")
        for name in ("infer/audio.py", "infer/hubert.py", "infer/rmvpe.py",
                     "infer/vc/pipeline.py", "infer/vc/modules.py", "infer/vc/utils.py",
                     "infer/module/models.py", "infer/module/modules.py", "infer/module/commons.py",
                     "infer/module/attentions.py", "infer/module/transforms.py", "configs/config.py",
                     "tools/file_io.py", "tools/cuda_graph.py", "tools/progress.py", "i18n/i18n.py",
                     "configs/v1/32k.json", "configs/v1/40k.json", "configs/v1/48k.json",
                     "configs/v2/32k.json", "configs/v2/48k.json", "i18n/locale/en_US.json"):
            path = root / "thirdparty/rvc" / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b"code")
        for environment in ("venv", "rvc_env"):
            site = root / f"thirdparty/{environment}/lib/python9/site-packages"
            inventory = {}
            for package in (("numpy",) if environment == "venv" else
                            ("torch", "torchaudio", "nvidia", "numpy", "scipy", "librosa",
                             "faiss", "soundfile", "av", "transformers", "parselmouth",
                             "past", "future")):
                path = site / package
                path.mkdir(parents=True, exist_ok=True)
                (path / "core.py").write_bytes(b"code")
                inventory[f"package/{package}"] = path
            if environment == "rvc_env":
                path = site / "typing_extensions.py"
                path.write_bytes(b"code")
                inventory["package/typing_extensions"] = path
            for package in ("numpy.libs", "av.libs"):
                path = site / package
                path.mkdir(parents=True, exist_ok=True)
                inventory[f"package/{package}"] = path
            stdlib = root / f"thirdparty/{environment}/stdlib.py"
            stdlib.write_bytes(b"stdlib")
            inventory["stdlib/code.py"] = stdlib
            self.runtime_inventories[root / f"thirdparty/{environment}/bin/python"] = inventory


class RuntimeDependencyIdentityTests(_SyntheticRuntimeTests):
    def fingerprint(self, **kwargs):
        from run.generate_dub import _external_tool_fingerprint
        return _external_tool_fingerprint(**kwargs)

    def test_pure_drama_does_not_import_the_rvc_adapter(self):
        import builtins
        original = builtins.__import__
        def without_rvc(name, globals=None, locals=None, fromlist=(), level=0):
            if name == "pipeline.rvc_convert" or (name == "pipeline" and "rvc_convert" in fromlist):
                raise ImportError("RVC adapter unavailable to pure Drama")
            return original(name, globals, locals, fromlist, level)
        with mock.patch("builtins.__import__", side_effect=without_rvc):
            self.assertEqual(len(self.fingerprint(with_rvc=False)), 64)

    def test_required_rvc_transitive_package_bytes_are_bound_only_for_rvc(self):
        inventory = self.runtime_inventories[self.runtime_root / "thirdparty/rvc_env/bin/python"]
        for package in ("typing_extensions", "past", "future"):
            with self.subTest(package=package):
                path = inventory[f"package/{package}"]
                if path.is_dir():
                    path = path / "core.py"
                before = self.fingerprint()
                pure = self.fingerprint(with_rvc=False)
                original = path.read_bytes()
                path.write_bytes(b"x" * len(original))
                self.assertNotEqual(before, self.fingerprint())
                self.assertEqual(pure, self.fingerprint(with_rvc=False))
                path.write_bytes(original)

    def test_required_rvc_transitive_package_absence_fails_explicitly(self):
        inventory = self.runtime_inventories[self.runtime_root / "thirdparty/rvc_env/bin/python"]
        for package in ("typing_extensions", "past", "future"):
            with self.subTest(package=package):
                original = inventory[f"package/{package}"]
                inventory[f"package/{package}"] = None
                pure = self.fingerprint(with_rvc=False)
                with self.assertRaisesRegex(ValueError, f"required.*{package}"):
                    self.fingerprint()
                self.assertEqual(pure, self.fingerprint(with_rvc=False))
                inventory[f"package/{package}"] = original

    def test_hubert_indices_bind_nonstandard_referenced_shard_bytes(self):
        hubert = self.runtime_root / "thirdparty/rvc/assets/hubert_base"
        shard = hubert / "weights/encoder-00001.safetensors"
        shard.parent.mkdir()
        shard.write_bytes(b"first")
        second = hubert / "weights/nonstandard-second-shard.data"
        second.write_bytes(b"first")
        for name in ("model.safetensors.index.json", "pytorch_model.bin.index.json"):
            with self.subTest(index=name):
                index = hubert / name
                index.write_text(json.dumps({"metadata": {}, "weight_map": {
                    "encoder.weight": "weights/encoder-00001.safetensors",
                    "encoder.bias": "weights/nonstandard-second-shard.data"}}))
                before = self.fingerprint()
                pure = self.fingerprint(with_rvc=False)
                for target in (shard, second):
                    target.write_bytes(b"other")
                    self.assertNotEqual(before, self.fingerprint())
                    self.assertEqual(pure, self.fingerprint(with_rvc=False))
                    target.write_bytes(b"first")
                # The original index bytes remain bound, even if targets agree.
                index.write_text(index.read_text() + "\n")
                self.assertNotEqual(before, self.fingerprint())
                index.unlink()

    def test_hubert_indices_reject_malformed_weight_maps(self):
        hubert = self.runtime_root / "thirdparty/rvc/assets/hubert_base"
        invalid = ("not JSON", "[]", "{}", '{"weight_map": {}}', '{"weight_map": []}',
                   '{"weight_map": {"encoder": null}}', '{"weight_map": {"encoder": 1}}',
                   '{"weight_map": {"encoder": ""}}', '{"weight_map": {"encoder": " "}}')
        for name in ("model.safetensors.index.json", "pytorch_model.bin.index.json"):
            index = hubert / name
            for text in invalid:
                with self.subTest(index=name, text=text):
                    index.write_text(text)
                    pure = self.fingerprint(with_rvc=False)
                    with self.assertRaisesRegex(ValueError, "HuBERT.*index|weight_map"):
                        self.fingerprint()
                    self.assertEqual(pure, self.fingerprint(with_rvc=False))
            index.unlink()

    def test_hubert_index_only_representation_binds_its_required_shards(self):
        hubert = self.runtime_root / "thirdparty/rvc/assets/hubert_base"
        (hubert / "pytorch_model.bin").unlink()
        shard = hubert / "encoder-00001.safetensors"
        shard.write_bytes(b"first")
        (hubert / "model.safetensors.index.json").write_text(json.dumps({
            "metadata": {}, "weight_map": {"encoder.weight": shard.name}}))
        before = self.fingerprint()
        pure = self.fingerprint(with_rvc=False)
        shard.write_bytes(b"other")
        self.assertNotEqual(before, self.fingerprint())
        self.assertEqual(pure, self.fingerprint(with_rvc=False))

    def test_hubert_indices_reject_missing_directory_absolute_and_escaping_shards(self):
        hubert = self.runtime_root / "thirdparty/rvc/assets/hubert_base"
        outside = self.runtime_root / "outside.safetensors"
        outside.write_bytes(b"outside")
        directory = hubert / "not-a-file.safetensors"
        directory.mkdir()
        (hubert / "escape.safetensors").symlink_to(outside)
        (hubert / "escape-dir").symlink_to(self.runtime_root, target_is_directory=True)
        (hubert / "cycle-a").symlink_to("cycle-b")
        (hubert / "cycle-b").symlink_to("cycle-a")
        invalid = ("missing.safetensors", "not-a-file.safetensors", str(outside),
                   "../outside.safetensors", "escape.safetensors", "escape-dir/outside.safetensors",
                   "cycle-a")
        for name in ("model.safetensors.index.json", "pytorch_model.bin.index.json"):
            index = hubert / name
            for target in invalid:
                with self.subTest(index=name, target=target):
                    index.write_text(json.dumps({"metadata": {}, "weight_map": {"encoder": target}}))
                    pure = self.fingerprint(with_rvc=False)
                    with self.assertRaisesRegex(ValueError, "HuBERT.*(shard|index)"):
                        self.fingerprint()
                    self.assertEqual(pure, self.fingerprint(with_rvc=False))
            index.unlink()

    def test_host_numpy_and_python_runtime_same_size_changes_invalidate_both_modes(self):
        inventory = self.runtime_inventories[self.runtime_root / "thirdparty/venv/bin/python"]
        for path in (inventory["package/numpy"] / "core.py", inventory["stdlib/code.py"]):
            with self.subTest(path=path):
                before = [self.fingerprint(with_rvc=value) for value in (False, True)]
                original = path.read_bytes()
                path.write_bytes(b"x" * len(original))
                self.assertTrue(all(old != self.fingerprint(with_rvc=value)
                                    for old, value in zip(before, (False, True))))
                path.write_bytes(original)

    def test_selected_rvc_interpreter_inventory_not_first_site_packages_directory(self):
        python = self.runtime_root / "selected-python"
        python.write_bytes(b"selected executable")
        self.synthetic_executables.add(python)
        selected = self.runtime_root / "selected-site/torch"
        selected.mkdir(parents=True)
        code = selected / "core.py"
        code.write_bytes(b"first")
        self.runtime_inventories[python] = {
            **self.runtime_inventories[self.runtime_root / "thirdparty/rvc_env/bin/python"],
            "package/torch": selected}
        before = self.fingerprint(rvc_python=python)
        pure = self.fingerprint(with_rvc=False)
        code.write_bytes(b"other")
        self.assertNotEqual(before, self.fingerprint(rvc_python=python))
        self.assertEqual(pure, self.fingerprint(with_rvc=False, rvc_python=python))
        ignored = self.runtime_root / "thirdparty/rvc_env/lib/python0/site-packages/torch"
        ignored.mkdir(parents=True)
        (ignored / "core.py").write_bytes(b"unselected")
        current = self.fingerprint(rvc_python=python)
        (ignored / "core.py").write_bytes(b"irrelevant")
        self.assertEqual(current, self.fingerprint(rvc_python=python))

    def test_auxiliary_assets_are_required_regular_files_and_select_rmvpe_override(self):
        root = self.runtime_root
        for relative in ("hubert_base/config.json", "hubert_base/preprocessor_config.json",
                         "hubert_base/pytorch_model.bin", "rmvpe/rmvpe.pt"):
            path = root / "thirdparty/rvc/assets" / relative
            with self.subTest(asset=relative):
                original = path.read_bytes()
                pure = self.fingerprint(with_rvc=False)
                path.unlink()
                with self.assertRaisesRegex(ValueError, "required|regular file"):
                    self.fingerprint()
                path.mkdir()
                with self.assertRaisesRegex(ValueError, "regular file"):
                    self.fingerprint()
                self.assertEqual(pure, self.fingerprint(with_rvc=False))
                path.rmdir()
                path.write_bytes(original)
        override = root / "selected-rmvpe"
        override.mkdir()
        asset = override / "rmvpe.pt"
        asset.write_bytes(b"first")
        with mock.patch.dict(os.environ, {"rmvpe_root": str(override)}):
            before = self.fingerprint()
            pure = self.fingerprint(with_rvc=False)
            asset.write_bytes(b"other")
            self.assertNotEqual(before, self.fingerprint())
            self.assertEqual(pure, self.fingerprint(with_rvc=False))

    def test_link_resolution_uses_stage_loader_environments_and_effective_executables(self):
        root = self.runtime_root
        codec = root / "selected-codec.so"
        codec.write_bytes(b"first")
        cli = root / "thirdparty/audio.cpp-drama3/app/audiocpp_cli"
        runtime = root / "thirdparty/audio.cpp-bin/runtime"
        encoder = root / "ffmpeg"
        from pipeline.drama3_adapter import build_env
        from pipeline.rvc_convert import build_rvc_env
        drama_env = build_env(runtime_dir=runtime)
        rvc_env = build_rvc_env(rvc_root=root / "thirdparty/rvc")

        def links(executable, *, env=None):
            if executable == cli:
                if env != drama_env:
                    raise ValueError("wrong Drama loader environment")
                return {"codec": codec}
            if executable == root / "thirdparty/rvc_env/bin/python":
                self.assertEqual(env, rvc_env)
            elif executable == encoder:
                self.assertIn(env, (dict(os.environ), rvc_env))
            return {}

        with mock.patch("run.production_recipe.linked_libraries", side_effect=links):
            before = self.fingerprint()
            pure = self.fingerprint(with_rvc=False)
            codec.write_bytes(b"other")
            self.assertNotEqual(before, self.fingerprint())
            self.assertNotEqual(pure, self.fingerprint(with_rvc=False))

    def test_missing_required_runtime_tools_fail_and_optional_package_absence_is_bound(self):
        inventory = self.runtime_inventories[self.runtime_root / "thirdparty/rvc_env/bin/python"]
        inventory["package/torchaudio"] = None
        before = self.fingerprint()
        path = self.runtime_root / "optional-torchaudio"
        path.mkdir()
        (path / "core.py").write_bytes(b"code")
        inventory["package/torchaudio"] = path
        self.assertNotEqual(before, self.fingerprint())
        inventory["package/torch"] = None
        with self.assertRaisesRegex(ValueError, "required.*torch"):
            self.fingerprint()
        for name in ("ffmpeg", "thirdparty/audio.cpp-drama3/model_specs/fish_drama3.json"):
            path = self.runtime_root / name
            original = path.read_bytes()
            path.unlink()
            with self.assertRaisesRegex(ValueError, "required|missing|executable"):
                self.fingerprint(with_rvc=False)
            path.write_bytes(original)
            path.chmod(0o755)

    def test_missing_required_rvc_inference_code_fails_without_affecting_pure_drama(self):
        path = self.runtime_root / "thirdparty/rvc/infer/hubert.py"
        path.write_bytes(b"code")
        pure = self.fingerprint(with_rvc=False)
        path.unlink()
        with self.assertRaisesRegex(ValueError, "required.*hubert"):
            self.fingerprint()
        self.assertEqual(pure, self.fingerprint(with_rvc=False))

    def test_adapter_bound_defaults_and_current_host_executable_are_selected(self):
        from pipeline import drama3_adapter, rvc_convert
        root = self.runtime_root
        alternate = root / "actual-cli"
        alternate.write_bytes(b"first")
        self.synthetic_executables.add(alternate)
        drama_options = {"cli_path": alternate,
                         "spec_path": root / "thirdparty/audio.cpp-drama3/model_specs/fish_drama3.json",
                         "runtime_dir": root / "thirdparty/audio.cpp-bin/runtime"}
        rvc_options = {"rvc_python": root / "thirdparty/rvc_env/bin/python",
                       "rvc_root": root / "thirdparty/rvc"}
        with mock.patch.dict(drama3_adapter.run_sequence.__kwdefaults__, drama_options), \
             mock.patch.dict(rvc_convert.convert_batch.__kwdefaults__, rvc_options), \
             mock.patch("run.generate_dub.sys.executable", str(root / "thirdparty/venv/bin/python")), \
             mock.patch.dict(sys.modules, {"numpy": mock.Mock(__file__=str(
                 root / "thirdparty/venv/lib/python9/site-packages/numpy/core.py"))}):
            before = self.real_fingerprint()
            alternate.write_bytes(b"other")
            self.assertNotEqual(before, self.real_fingerprint())
            selected = self.real_fingerprint()
            (root / "thirdparty/audio.cpp-drama3/app/audiocpp_cli").write_bytes(b"unselected")
            self.assertEqual(selected, self.real_fingerprint())

    def test_host_binds_already_loaded_numpy_not_a_shadow_on_the_current_search_path(self):
        root = self.runtime_root
        loaded = root / "loaded-numpy"
        loaded.mkdir()
        module = loaded / "__init__.py"
        module.write_bytes(b"first")
        options = dict(cli_path=root / "thirdparty/audio.cpp-drama3/app/audiocpp_cli",
                       spec_path=root / "thirdparty/audio.cpp-drama3/model_specs/fish_drama3.json",
                       runtime_dir=root / "thirdparty/audio.cpp-bin/runtime", with_rvc=False)
        with mock.patch("run.generate_dub.sys.executable", str(root / "thirdparty/venv/bin/python")), \
             mock.patch.dict(sys.modules, {"numpy": mock.Mock(__file__=str(module))}):
            before = self.real_fingerprint(**options)
            module.write_bytes(b"other")
            self.assertNotEqual(before, self.real_fingerprint(**options))

    def test_rvc_codec_is_resolved_in_rvc_env_not_drama_loader_env(self):
        from pipeline import rvc_convert
        root = self.runtime_root
        selected = root / "rvc-codec.so"
        selected.write_bytes(b"first")
        rvc_env = rvc_convert.build_rvc_env(rvc_root=root / "thirdparty/rvc")
        rvc_env["LD_LIBRARY_PATH"] = str(root / "rvc-libraries")
        rvc_env["PATH"] = str(root)
        def links(executable, *, env=None):
            if executable == root / "ffmpeg" and env == rvc_env:
                return {"codec": selected}
            return {}
        with mock.patch.object(rvc_convert, "build_rvc_env", return_value=rvc_env), \
             mock.patch("run.production_recipe.linked_libraries", side_effect=links):
            before = self.fingerprint()
            pure = self.fingerprint(with_rvc=False)
            selected.write_bytes(b"other")
            self.assertNotEqual(before, self.fingerprint())
            self.assertEqual(pure, self.fingerprint(with_rvc=False))

    def test_host_encoder_argument_and_rvc_path_encoder_have_distinct_identities(self):
        host = self.runtime_root / "host-encoder"
        host.write_bytes(b"first")
        host.chmod(0o755)
        self.synthetic_executables.add(host)
        before = self.fingerprint(ffmpeg=str(host))
        pure = self.fingerprint(ffmpeg=str(host), with_rvc=False)
        rvc = self.runtime_root / "ffmpeg"
        rvc.write_bytes(b"other")
        self.assertNotEqual(before, self.fingerprint(ffmpeg=str(host)))
        self.assertEqual(pure, self.fingerprint(ffmpeg=str(host), with_rvc=False))
        both = self.fingerprint(ffmpeg=str(host))
        host.write_bytes(b"other")
        self.assertNotEqual(both, self.fingerprint(ffmpeg=str(host)))
        self.assertNotEqual(pure, self.fingerprint(ffmpeg=str(host), with_rvc=False))

    def test_rvc_relative_path_tools_resolve_after_cli_changes_working_directory(self):
        from pipeline import rvc_convert
        root = self.runtime_root
        rvc_root = root / "thirdparty/rvc"
        selected = rvc_root / "relative-bin"
        selected.mkdir()
        for name in ("ffmpeg", "ffprobe"):
            path = selected / name
            path.write_bytes(b"first")
            path.chmod(0o755)
            self.synthetic_executables.add(path)
        env = rvc_convert.build_rvc_env(rvc_root=rvc_root)
        env["PATH"] = "relative-bin"
        with mock.patch.object(rvc_convert, "build_rvc_env", return_value=env):
            before = self.fingerprint()
            pure = self.fingerprint(with_rvc=False)
            (selected / "ffmpeg").write_bytes(b"other")
            self.assertNotEqual(before, self.fingerprint())
            self.assertEqual(pure, self.fingerprint(with_rvc=False))

    def test_rvc_codec_relative_loader_path_is_interpreted_from_cli_directory(self):
        from pipeline import rvc_convert
        root = self.runtime_root
        rvc_root = root / "thirdparty/rvc"
        selected = rvc_root / "relative-libs/libcodec.so"
        selected.parent.mkdir()
        selected.write_bytes(b"first")
        env = rvc_convert.build_rvc_env(rvc_root=rvc_root)
        env["LD_LIBRARY_PATH"] = "relative-libs"
        def links(executable, *, env=None):
            if executable == root / "ffmpeg":
                path = (env or {}).get("LD_LIBRARY_PATH")
                if path == str(rvc_root / "relative-libs"):
                    return {"codec": selected}
                if path == "relative-libs":
                    raise ValueError("RVC codec resolved from planner cwd, not CLI cwd")
            return {}
        with mock.patch.object(rvc_convert, "build_rvc_env", return_value=env), \
             mock.patch("run.production_recipe.linked_libraries", side_effect=links):
            before = self.fingerprint()
            pure = self.fingerprint(with_rvc=False)
            selected.write_bytes(b"other")
            self.assertNotEqual(before, self.fingerprint())
            self.assertEqual(pure, self.fingerprint(with_rvc=False))

    def test_hubert_alternate_weight_presence_and_bytes_are_bound(self):
        path = self.runtime_root / "thirdparty/rvc/assets/hubert_base/model.safetensors"
        before = self.fingerprint()
        pure = self.fingerprint(with_rvc=False)
        path.write_bytes(b"first")
        self.assertNotEqual(before, self.fingerprint())
        installed = self.fingerprint()
        path.write_bytes(b"other")
        self.assertNotEqual(installed, self.fingerprint())
        self.assertEqual(pure, self.fingerprint(with_rvc=False))
        path.unlink()
        path.mkdir()
        with self.assertRaisesRegex(ValueError, "regular file"):
            self.fingerprint()

    def test_rvc_package_initialization_code_is_bound(self):
        path = self.runtime_root / "thirdparty/rvc/infer/vc/__init__.py"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"first")
        before = self.fingerprint()
        pure = self.fingerprint(with_rvc=False)
        path.write_bytes(b"other")
        self.assertNotEqual(before, self.fingerprint())
        self.assertEqual(pure, self.fingerprint(with_rvc=False))

    def test_numpy_native_external_library_replacement_invalidates_its_runtime(self):
        root = self.runtime_root
        library = root / "external-blas.so"
        library.write_bytes(b"first")
        inventory = self.runtime_inventories[root / "thirdparty/venv/bin/python"]
        extension = inventory["package/numpy"] / "_core/_multiarray_umath.fixture.so"
        extension.parent.mkdir()
        extension.write_bytes(b"native")
        def links(executable, *, env=None):
            return {"blas": library} if executable == extension else {}
        with mock.patch("run.production_recipe.linked_libraries", side_effect=links):
            before = self.fingerprint()
            pure = self.fingerprint(with_rvc=False)
            library.write_bytes(b"other")
            self.assertNotEqual(before, self.fingerprint())
            self.assertNotEqual(pure, self.fingerprint(with_rvc=False))


class PythonRuntimeInventoryTests(unittest.TestCase):
    def test_probe_uses_selected_python_environment_without_importing_packages(self):
        from run.generate_dub import _python_runtime_inventory
        with tempfile.TemporaryDirectory(dir=ROOT / "thirdparty/tmp") as directory:
            root = Path(directory)
            package = root / "never_import_me"
            package.mkdir()
            (package / "__init__.py").write_text("raise RuntimeError('ML import forbidden')")
            env = {**os.environ, "PYTHONPATH": str(root)}
            inventory = _python_runtime_inventory(Path(sys.executable),
                packages=("never_import_me", "absent_runtime_package"), env=env,
                script_dir=ROOT / "pipeline")
            self.assertEqual(inventory["package/never_import_me"], package)
            self.assertIsNone(inventory["package/absent_runtime_package"])
            self.assertTrue(inventory["stdlib"].is_dir())

    def test_package_code_and_data_are_bound_but_bytecode_is_not(self):
        from run.generate_dub import _runtime_code_paths
        from run.production_recipe import fingerprint_paths
        with tempfile.TemporaryDirectory(dir=ROOT / "thirdparty/tmp") as directory:
            root = Path(directory)
            (root / "code.py").write_bytes(b"first")
            (root / "kernel.so").write_bytes(b"first")
            (root / "config.json").write_bytes(b"first")
            cache = root / "__pycache__"
            cache.mkdir()
            (cache / "code.pyc").write_bytes(b"first")
            def fingerprint():
                return fingerprint_paths(_runtime_code_paths({"package/selected": root}))
            before = fingerprint()
            (cache / "code.pyc").write_bytes(b"other")
            self.assertEqual(before, fingerprint())
            for name in ("code.py", "kernel.so", "config.json"):
                (root / name).write_bytes(b"other")
                self.assertNotEqual(before, fingerprint(), name)
                (root / name).write_bytes(b"first")

    def test_selected_package_symlink_escape_fails_closed(self):
        from run.generate_dub import _runtime_code_paths
        with tempfile.TemporaryDirectory(dir=ROOT / "thirdparty/tmp") as directory:
            root = Path(directory)
            package = root / "package"
            package.mkdir()
            outside = root / "outside.py"
            outside.write_bytes(b"code")
            (package / "escape.py").symlink_to(outside)
            with self.assertRaisesRegex(ValueError, "escape|outside"):
                _runtime_code_paths({"package/selected": package})

    def test_empty_installed_namespace_is_distinct_from_absent_optional_package(self):
        from run.generate_dub import _runtime_code_paths
        from run.production_recipe import fingerprint_paths
        with tempfile.TemporaryDirectory(dir=ROOT / "thirdparty/tmp") as directory:
            absent = fingerprint_paths(_runtime_code_paths({"package/optional": None}))
            installed = fingerprint_paths(_runtime_code_paths({"package/optional": Path(directory)}))
            self.assertNotEqual(absent, installed)

    def test_probe_failure_is_not_a_missing_optional_package(self):
        from run.generate_dub import _python_runtime_inventory
        with self.assertRaisesRegex(ValueError, "cannot inspect selected Python"):
            _python_runtime_inventory(Path("/nonexistent/tf2hu-python"), packages=(),
                                      env=dict(os.environ))


class DramaModelIdentityTests(_SyntheticRuntimeTests):
    def _plan(self, *, ledger=None):
        from run.generate_dub import plan_speaker
        rows = [{"line_id": name, "rel_path": f"{name}.wav", "line_hash": name,
                 "voice_speaker": "unit", "variant": "base"}
                for name in ("a", "b")]
        with mock.patch("run.generate_dub.load_speaker_lines", return_value=rows), \
                mock.patch("mapping.reference_set.references_for", return_value=()):
            return plan_speaker("unit", output_root=self.runtime_root / "out",
                                model_store=self.runtime_root / "models", ledger=ledger)

    def test_same_size_gguf_corruption_fails_before_a_recipe_is_reused(self):
        self._plan()
        self.drama_model.write_bytes(b"corrupted GGUF")
        with self.assertRaisesRegex(ValueError, "model SHA-256 mismatch"):
            self._plan()

    def test_missing_gguf_fails_explicitly(self):
        self.drama_model.unlink()
        with self.assertRaisesRegex(FileNotFoundError, "drama.gguf"):
            self._plan()

    def test_wrong_size_gguf_fails_explicitly(self):
        self.drama_model.write_bytes(b"short")
        with self.assertRaisesRegex(ValueError, "model size mismatch"):
            self._plan()

    def test_new_verified_model_pin_invalidates_prior_takes_and_keeps_history(self):
        first = self._plan()["pending_lines"]
        out = self.runtime_root / "out/sound/vo"
        out.mkdir(parents=True)
        ledger = {"unit": {}}
        for row in first:
            (out / row["rel_path"]).write_bytes(b"finished")
            ledger["unit"][row["line_id"]] = {
                "line_hash": row["line_hash"], "refs_hash": row["refs_hash"],
                "recipe_hash": row["recipe_hash"], "rvc_model_hash": None,
                "output_sha256": hashlib.sha256(b"finished").hexdigest(),
                "history": ["prior rejection"],
            }
        self.assertEqual(self._plan(ledger=ledger)["completed_lines"], 2)
        self.drama_model.write_bytes(b"different GGUF")
        with mock.patch("pipeline.drama3_adapter.EXPECTED_MODEL_SHA256",
                        hashlib.sha256(b"different GGUF").hexdigest()):
            changed = self._plan(ledger=ledger)
        self.assertEqual(changed["completed_lines"], 0)
        self.assertTrue(all(new["recipe_hash"] != old["recipe_hash"]
                            for new, old in zip(changed["pending_lines"], first)))
        self.assertEqual(ledger["unit"]["a"]["history"], ["prior rejection"])

    def test_changed_declared_pin_does_not_bless_unchanged_model(self):
        self._plan()
        with mock.patch("pipeline.drama3_adapter.EXPECTED_MODEL_SHA256", "a" * 64):
            with self.assertRaisesRegex(ValueError, "model SHA-256 mismatch"):
                self._plan()

    def test_gguf_is_measured_once_per_standalone_plan_not_per_line(self):
        from run import generate_dub
        real_hash = generate_dub._hash_file
        reads = []

        def measure(path):
            if Path(path) == self.drama_model:
                reads.append(path)
            return real_hash(path)

        with mock.patch.object(generate_dub, "_hash_file", side_effect=measure):
            self._plan()
            self.assertEqual(len(reads), 1)
            self._plan()
            self.assertEqual(len(reads), 2)

    def test_run_shares_one_model_measurement_across_speakers_and_remeasures_next_run(self):
        from run import generate_dub
        real_hash = generate_dub._hash_file
        reads = []

        def measure(path):
            if Path(path) == self.drama_model:
                reads.append(path)
            return real_hash(path)

        def rows(speaker, **kwargs):
            return [{"line_id": speaker, "rel_path": f"{speaker}.wav", "line_hash": speaker,
                     "voice_speaker": speaker, "variant": "base"}]

        with mock.patch.object(generate_dub, "_hash_file", side_effect=measure), \
                mock.patch.object(generate_dub, "load_speaker_lines", side_effect=rows), \
                mock.patch("mapping.reference_set.references_for", return_value=()):
            options = dict(speakers=["unit", "scout"], dry_run=True,
                           model_store=self.runtime_root / "models",
                           ledger_path=self.runtime_root / "ledger.json",
                           output_root=self.runtime_root / "out")
            generate_dub.run_dub(**options)
            self.assertEqual(len(reads), 1)
            generate_dub.run_dub(**options)
            self.assertEqual(len(reads), 2)


class PlanningSnapshotTests(_SyntheticRuntimeTests):
    def _rows(self, speaker, **kwargs):
        return [{"line_id": f"{speaker}-{i}", "rel_path": "shared.wav",
                 "line_hash": f"{speaker}-{i}", "voice_speaker": speaker,
                 "variant": "base"} for i in range(2)]

    def test_run_hashes_shared_inputs_once_and_refreshes_next_invocation(self):
        from run import generate_dub
        shared = self.runtime_root / "input/sound/vo/shared.wav"
        shared.parent.mkdir(parents=True)
        shared.write_bytes(b"first")
        host = self.runtime_root / "thirdparty/venv/bin/python"
        self.runtime_inventories[host]["stdlib/shared.py"] = shared
        # This selected stage is also a runtime entry and a reference. Byte
        # deduplication must cross inventories, not just identical ref packs.
        code = ROOT / "qa/audio_qa.py"
        self.runtime_inventories[host]["stdlib/stage.py"] = code
        reads = {}
        real_open = Path.open

        def opened(path, mode="r", *args, **kwargs):
            if mode == "rb":
                key = path.resolve()
                reads[key] = reads.get(key, 0) + 1
            return real_open(path, mode, *args, **kwargs)

        def references(speaker, **kwargs):
            return (Reference(str(shared), speaker), Reference(str(code), "stage"))

        options = dict(speakers=["scout", "soldier"], dry_run=True,
                       model_store=self.runtime_root / "models",
                       ledger_path=self.runtime_root / "ledger.json",
                       output_root=self.runtime_root / "out",
                       input_root=self.runtime_root / "input")
        with mock.patch.object(Path, "open", opened), \
                mock.patch.object(generate_dub, "load_speaker_lines", side_effect=self._rows), \
                mock.patch("mapping.reference_set.references_for", side_effect=references), \
                mock.patch("mapping.reference_set.exclude_target_references",
                           side_effect=lambda owner, **kw: kw["references"]), \
                mock.patch.object(generate_dub, "_runtime_code_paths",
                                  wraps=generate_dub._runtime_code_paths) as inventories:
            generate_dub.run_dub(**options)
            self.assertEqual(reads[shared.resolve()], 1)
            self.assertEqual(reads[code.resolve()], 1)
            self.assertTrue(all(count == 1 for count in reads.values()), reads)
            self.assertEqual(inventories.call_count, 1)
            shared.write_bytes(b"other")
            generate_dub.run_dub(**options)
            self.assertEqual(reads[shared.resolve()], 2)
            self.assertEqual(reads[code.resolve()], 2)
            self.assertEqual(inventories.call_count, 2)

    def test_snapshot_keeps_tool_and_rvc_selections_distinct(self):
        from run.generate_dub import _external_tool_fingerprint
        from run.production_recipe import PlanningSnapshot
        snapshot = PlanningSnapshot()
        pure = _external_tool_fingerprint(with_rvc=False, snapshot=snapshot)
        rvc = _external_tool_fingerprint(with_rvc=True, snapshot=snapshot)
        self.assertNotEqual(pure, rvc)
        other = self.runtime_root / "alternate-ffmpeg"
        other.write_bytes(b"different executable")
        other.chmod(0o755)
        self.synthetic_executables.add(other)
        self.assertNotEqual(pure, _external_tool_fingerprint(
            with_rvc=False, ffmpeg=str(other), snapshot=snapshot))
        self.assertEqual(pure, _external_tool_fingerprint(with_rvc=False, snapshot=snapshot))

    def test_mixed_rvc_modes_share_host_inventory_and_all_selected_byte_reads(self):
        from run import generate_dub
        from run.production_recipe import PlanningSnapshot
        reads = {}
        real_open = Path.open

        def opened(path, mode="r", *args, **kwargs):
            if mode == "rb":
                key = path.resolve()
                reads[key] = reads.get(key, 0) + 1
            return real_open(path, mode, *args, **kwargs)

        with mock.patch.object(Path, "open", opened), \
                mock.patch.object(generate_dub, "_runtime_code_paths",
                                  wraps=generate_dub._runtime_code_paths) as inventories:
            snapshot = PlanningSnapshot()
            pure = generate_dub._external_tool_fingerprint(with_rvc=False, snapshot=snapshot)
            rvc = generate_dub._external_tool_fingerprint(with_rvc=True, snapshot=snapshot)
            self.assertNotEqual(pure, rvc)
            self.assertTrue(all(count == 1 for count in reads.values()), reads)
            self.assertEqual(inventories.call_count, 2)  # one host, one RVC

    def test_shared_speaker_model_is_measured_once_and_next_standalone_plan_refreshes(self):
        from run import generate_dub
        from run.production_recipe import PlanningSnapshot
        store = self.runtime_root / "models"
        _valid_model(store, "scout", b"first model")
        model = store / "scout/model.pth"
        rows = [{"line_id": "a", "rel_path": "a.wav", "line_hash": "fixed",
                 "voice_speaker": "scout", "variant": "base"}]
        real_hash = generate_dub._hash_file
        reads = []

        def measure(path):
            if Path(path) == model:
                reads.append(path)
            return real_hash(path)

        # rvc_readiness intentionally owns its own live-byte check outside the
        # planner; instrument that boundary too, without replacing validation.
        import run.rvc_readiness as readiness
        with mock.patch.object(generate_dub, "_hash_file", side_effect=measure), \
                mock.patch.object(readiness, "_hash_file", side_effect=measure), \
                mock.patch.object(generate_dub, "load_speaker_lines", return_value=rows), \
                mock.patch("mapping.reference_set.references_for", return_value=()):
            options = dict(model_store=store, require_rvc=True, explicit_preview=True)
            snapshot = PlanningSnapshot()
            first = generate_dub.plan_speaker("scout", snapshot=snapshot, **options)
            second = generate_dub.plan_speaker("soldier", snapshot=snapshot, **options)
            self.assertEqual(first["pending_lines"][0]["recipe_hash"],
                             second["pending_lines"][0]["recipe_hash"])
            self.assertEqual(len(reads), 1)
            _valid_model(store, "scout", b"other model")
            changed = generate_dub.plan_speaker("scout", **options)
            self.assertEqual(len(reads), 2)
            self.assertNotEqual(first["pending_lines"][0]["recipe_hash"],
                                changed["pending_lines"][0]["recipe_hash"])

    def test_shared_snapshot_does_not_reuse_a_different_gguf_selection(self):
        from run import generate_dub
        from run.production_recipe import PlanningSnapshot
        from pipeline import drama3_adapter
        rows = self._rows("scout")
        options = dict(model_store=self.runtime_root / "models", snapshot=PlanningSnapshot())
        other = self.runtime_root / "other.gguf"
        other.write_bytes(b"different GGUF")
        with mock.patch.object(generate_dub, "load_speaker_lines", return_value=rows), \
                mock.patch("mapping.reference_set.references_for", return_value=()):
            first = generate_dub.plan_speaker("scout", **options)
            with mock.patch.object(drama3_adapter, "DEFAULT_MODEL_PATH", other), \
                    mock.patch.object(drama3_adapter, "EXPECTED_MODEL_SHA256",
                                      hashlib.sha256(b"different GGUF").hexdigest()):
                second = generate_dub.plan_speaker("scout", **options)
            self.assertNotEqual(first["pending_lines"][0]["recipe_hash"],
                                second["pending_lines"][0]["recipe_hash"])


class VoiceSynthesisTests(unittest.TestCase):
    def profile(self, **changes):
        values = dict(speaker_id="unit", references=(Reference("ref.wav", "ref"),),
                      sampling=Sampling(seed=42, max_tokens=512))
        values.update(changes)
        return SpeakerVoiceProfile(**values)

    def test_component_has_no_game_or_runner_imports(self):
        source = inspect.getsource(importlib.import_module("pipeline.voice_synth"))
        self.assertNotRegex(source, r"(?m)^\s*(?:from|import)\s+(?:mapping|qa|run)(?:\.|\s|$)")
        self.assertNotRegex(source.lower(), r"\b(?:scout|heavy|medic|spy|demoman)\b")

    def test_profile_validation_and_request_mapping(self):
        profile = self.profile()
        self.assertEqual(profile.problems(), [])
        with self.assertRaises(ValueError):
            build_speaker_requests(self.profile(speaker_id=" "), [], out_dir="out")
        line = SynthLineSpec("line-1", "Helló!", tags="[shout]", style_override="[bright]")
        request, = build_speaker_requests(profile, [line], out_dir="out")
        self.assertEqual((request.style, request.tags, request.language), ("[bright]", "[shout]", "hu"))
        self.assertEqual(request.output_path, "out/line-1.wav")
        with self.assertRaises(ValueError):
            build_speaker_requests(profile, [SynthLineSpec("", "")], out_dir="out")

    def test_fingerprint_is_stable_and_tracks_configuration_and_provenance(self):
        profile = self.profile()
        self.assertEqual(profile_fingerprint(profile), profile_fingerprint(profile))
        self.assertNotEqual(profile_fingerprint(profile), profile_fingerprint(self.profile(style="[warm]")))
        with tempfile.TemporaryDirectory(dir=ROOT / "bin/staging") as directory:
            model = Path(directory)
            (model / "provenance.txt").write_text("first", encoding="utf-8")
            one = profile_fingerprint(self.profile(rvc_model_dir=model))
            (model / "provenance.txt").write_text("second", encoding="utf-8")
            self.assertNotEqual(one, profile_fingerprint(self.profile(rvc_model_dir=model)))

    def test_batch_uses_mocked_drama_and_rvc_runners(self):
        from pipeline.rvc_seed import derive_line_seed
        with tempfile.TemporaryDirectory(dir=ROOT / "bin/staging") as directory:
            root = Path(directory)
            rvc = _mock_rvc_model(root / "model")
            profile = self.profile(rvc_model_dir=rvc)
            wav = root / "generated.wav"
            def adapter(requests, **kwargs):
                requests[0].output_path and Path(requests[0].output_path).parent.mkdir(parents=True, exist_ok=True)
                Path(requests[0].output_path).write_bytes(b"RIFF mock")
                return {"items": [{"line_id": "l1", "output_path": requests[0].output_path}], "session": {"ok": True}}
            def rvc_runner(command, **kwargs):
                target = Path(command[command.index("--opt_path") + 1])
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(b"converted")
                return mock.Mock(returncode=0, stdout="", stderr="")
            def convert_batch(sources, target_dir, model_dir, **kwargs):
                source = Path(sources)
                target = Path(target_dir)
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(b"converted")
                return {"items": [{"source_path": source.name,
                                    "output_path": str(target)}]}
            with mock.patch("pipeline.drama3_adapter.run_sequence", side_effect=adapter):
                with mock.patch("pipeline.rvc_convert.convert_batch", create=True, side_effect=convert_batch):
                    result = synthesize_speaker_batch(profile, [SynthLineSpec("l1", "Szia")],
                                                      staging_dir=root / "stage", rvc_runner=rvc_runner)
            self.assertEqual(result["speaker_id"], "unit")
            self.assertEqual(result["items"][0]["final_wav_path"], str(root / "stage" / "rvc" / "l1.wav"))
            self.assertEqual(result["items"][0]["rvc_seed"], derive_line_seed("l1", 42))

    def test_incomplete_drama_generation_never_reaches_rvc_conversion(self):
        with tempfile.TemporaryDirectory(dir=ROOT / "bin/staging") as directory:
            with mock.patch("pipeline.drama3_adapter.run_sequence",
                            side_effect=ValueError("generation_limit_reached")), \
                 mock.patch("pipeline.voice_synth._convert_rvc") as convert:
                with self.assertRaisesRegex(ValueError, "generation_limit_reached"):
                    synthesize_speaker_batch(
                        self.profile(rvc_model_dir=Path(directory) / "model"),
                        [SynthLineSpec("limited", "Ez a mondat félbemaradt.")],
                        staging_dir=Path(directory) / "stage")
                convert.assert_not_called()

    def test_a_retried_subset_ignores_stale_sources_from_the_parent_batch(self):
        """A halved retry must not treat the parent batch's WAVs as its own input.

        The synthesis directory is per speaker, not per batch, so a retry after a
        failure sees the parent batch's files. Rejecting them turned one failure
        into a cascade: every split failed with ``RVC source has no synthesis
        line`` and the speaker lost lines that would have converted fine alone.
        """
        with tempfile.TemporaryDirectory(dir=ROOT / "bin/staging") as directory:
            root = Path(directory)
            profile = self.profile(rvc_model_dir=_mock_rvc_model(root / "model"))
            converted = []

            def adapter(requests, **kwargs):
                items = []
                for request in requests:
                    output = Path(request.output_path)
                    output.parent.mkdir(parents=True, exist_ok=True)
                    output.write_bytes(b"RIFF mock")
                    items.append({"line_id": request.line_id, "output_path": str(output)})
                return {"items": items, "session": {}}

            def convert_batch(source, target, model, *, params, **kwargs):
                converted.append(Path(source).name)
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(b"converted")
                return {"items": [{"input_path": source, "output_path": target}]}

            with mock.patch("pipeline.drama3_adapter.run_sequence", side_effect=adapter), \
                    mock.patch("pipeline.rvc_convert.convert_batch", side_effect=convert_batch):
                synthesize_speaker_batch(
                    profile, [SynthLineSpec("a1", "Egy"), SynthLineSpec("a2", "Kettő")],
                    staging_dir=root / "stage")
                retried = synthesize_speaker_batch(
                    profile, [SynthLineSpec("a1", "Egy")], staging_dir=root / "stage")

            self.assertEqual(converted, ["a1.wav", "a2.wav", "a1.wav"])
            self.assertEqual([item["line_id"] for item in retried["items"]], ["a1"])

    def test_a_requested_line_without_a_converted_output_is_reported(self):
        with tempfile.TemporaryDirectory(dir=ROOT / "bin/staging") as directory:
            root = Path(directory)
            profile = self.profile(rvc_model_dir=_mock_rvc_model(root / "model"))

            def adapter(requests, **kwargs):
                # Synthesis reported success but left no WAV on disk.
                return {"items": [{"line_id": requests[0].line_id,
                                   "output_path": requests[0].output_path}], "session": {}}

            def convert_batch(source, target, model, *, params, **kwargs):
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(b"converted")
                return {"items": [{"input_path": source, "output_path": target}]}

            with mock.patch("pipeline.drama3_adapter.run_sequence", side_effect=adapter), \
                    mock.patch("pipeline.rvc_convert.convert_batch", side_effect=convert_batch):
                with self.assertRaisesRegex(ValueError, "b2"):
                    synthesize_speaker_batch(
                        profile, [SynthLineSpec("b2", "Három")], staging_dir=root / "stage")

    def test_rvc_seed_is_stable_per_line_and_tracks_attempt_sampling_seed(self):
        from pipeline.rvc_seed import derive_line_seed
        with tempfile.TemporaryDirectory(dir=ROOT / "bin/staging") as directory:
            root = Path(directory)
            profile = self.profile(rvc_model_dir=_mock_rvc_model(root / "model"))
            observed = []

            def adapter(requests, **kwargs):
                output = Path(requests[0].output_path)
                output.parent.mkdir(parents=True, exist_ok=True)
                output.write_bytes(b"RIFF mock")
                return {"items": [{"line_id": "retry", "output_path": str(output)}]}

            def convert_batch(source, target, model, *, params, **kwargs):
                observed.append((Path(source).name, params.seed))
                target = Path(target)
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(b"converted")
                return {"items": [{"input_path": source, "output_path": str(target)}]}

            with mock.patch("pipeline.drama3_adapter.run_sequence", side_effect=adapter), \
                    mock.patch("pipeline.rvc_convert.convert_batch", side_effect=convert_batch):
                for sampling in (Sampling(seed=42, max_tokens=512),
                                 Sampling(seed=42, max_tokens=512),
                                 Sampling(seed=43, max_tokens=512)):
                    synthesize_speaker_batch(
                        profile, [SynthLineSpec("retry", "Szia", sampling=sampling)],
                        staging_dir=root / f"stage-{sampling.seed}-{len(observed)}")

            first, repeated, retried = (seed for _, seed in observed)
            self.assertEqual(first, repeated)
            self.assertNotEqual(first, retried)
            self.assertEqual(first, derive_line_seed("retry", 42))


class DubRunnerTests(_SyntheticRuntimeTests):
    @staticmethod
    def _candidate_fixture(root, owner="pyro", code_overrides=None):
        from run.rvc_retrain import PARAMETERS, PINNED, PRETRAINED
        dataset = root / "dataset" / owner
        dataset.mkdir(parents=True)
        (dataset / "clip.wav").write_bytes(b"current staged training clip")
        from run.rvc_train import dataset_hash
        digest = dataset_hash(dataset)
        from run.rvc_train import file_hash
        code = {"run/rvc_train.py": file_hash(ROOT / "run/rvc_train.py"),
                "run/rvc_step.py": file_hash(ROOT / "run/rvc_step.py")}
        code.update(code_overrides or {})
        dependencies = {str(ROOT / name): digest for name, digest in code.items()}
        dependencies.update({str(PRETRAINED / name): digest for name, digest in PINNED.items()})
        identity = hashlib.sha256(json.dumps({"dataset": digest, "parameters": PARAMETERS,
                                               "dependencies": dependencies}, sort_keys=True).encode()).hexdigest()
        store = root / "models"
        candidate = store / "_candidates" / owner / identity
        candidate.mkdir(parents=True)
        (candidate / "model.pth").write_bytes(b"candidate weights")
        (candidate / "index.faiss").write_bytes(b"selected index")
        model_hash = hashlib.sha256(b"candidate weights").hexdigest()
        command = ["python", "run/rvc_step.py", "--speaker", owner,
                   "--output", str(candidate), "--attempt-id", identity,
                   "--dataset-hash", digest, "--epochs", "40", "--batch", "32",
                   "--save-every", "10", "--cache-gpu", "1",
                   "--pretrain-g", str(PRETRAINED / "f0G48k.pth"),
                   "--pretrain-d", str(PRETRAINED / "f0D48k.pth")]
        record = {"model_hash": model_hash, "dataset_hash": digest,
                  "training_identity": identity, "training_parameters": PARAMETERS,
                  "pretrained": PINNED, "training_code": code, "command": command,
                  "validation": {"passed": False, "gate": {"status": "BLOCKED"}}}
        (candidate / "provenance.txt").write_text(json.dumps(record), encoding="utf-8")
        return store, dataset.parent, candidate, record

    def test_candidate_ignores_archival_alias_but_converter_selects_exact_regular_index(self):
        from pipeline.rvc_convert import verify_rvc_model
        from run.generate_dub import plan_speaker
        with tempfile.TemporaryDirectory(dir=ROOT / "thirdparty/tmp") as directory:
            root = Path(directory)
            store, datasets, candidate, record = self._candidate_fixture(root)
            archive = root / "archived.index"
            archive.write_bytes(b"not an inference input")
            (candidate / "tf2hu_pyro_legacy_added_IVF.index").symlink_to(archive)
            selected = verify_rvc_model(candidate, check_hash=True)
            self.assertEqual(selected["index_path"], candidate / "index.faiss")
            self.assertFalse(selected["index_path"].is_symlink())
            with mock.patch("run.generate_dub.load_speaker_lines", return_value=[]), \
                 mock.patch("mapping.reference_set.references_for",
                            return_value=(Reference("ref.wav", "ref"),)):
                plan = plan_speaker("pyro", model_store=store, require_rvc=True,
                                    allow_unvalidated=True, candidate_models={"pyro": candidate},
                                    candidate_dataset_root=datasets, ledger={})
            self.assertEqual(plan["rvc_model_dir"], candidate)
            self.assertEqual(plan["rvc_model_hash"], record["model_hash"])
            self.assertTrue(plan["preview_only"])
            self.assertFalse(plan["rvc_ready"])

    def test_candidate_preview_reaches_conversion_profile_without_changing_other_speakers(self):
        from run.generate_dub import plan_speaker, run_dub
        with tempfile.TemporaryDirectory(dir=ROOT / "bin/staging") as directory:
            root = Path(directory)
            store, datasets, candidate, record = self._candidate_fixture(root)
            normal = store / "soldier"
            normal.mkdir()
            (normal / "model.pth").write_bytes(b"validated soldier")
            soldier_hash = hashlib.sha256(b"validated soldier").hexdigest()
            (normal / "provenance.txt").write_text(json.dumps({
                "model_hash": soldier_hash,
                "validation": {"passed": True, "model_hash": soldier_hash,
                               "gate": {"status": "PASS", "criteria_version": "textless-v2"}}}))
            merasmus_model = store / "merasmus"
            merasmus_model.mkdir()
            (merasmus_model / "model.pth").write_bytes(b"validated merasmus")
            merasmus_hash = hashlib.sha256(b"validated merasmus").hexdigest()
            (merasmus_model / "provenance.txt").write_text(json.dumps({
                "model_hash": merasmus_hash,
                "validation": {"passed": True, "model_hash": merasmus_hash,
                               "gate": {"status": "PASS", "criteria_version": "textless-v2"}}}))
            refs = (Reference("ref.wav", "ref"),)
            lines = {
                "pyro": self._gate_lines([("PYRO-TEST", "Ez itt rendben van")]),
                "soldier": self._gate_lines([("SOLDI-TEST", "Ez itt rendben van")]),
                "merasmus": self._gate_lines([("MERAS-TEST", "Ez itt rendben van")]),
            }
            for owner, rows in lines.items():
                for row in rows:
                    row["voice_speaker"] = owner
                    row["variant"] = "base"
            lines["merasmus"][0]["voice_speaker"] = "pyro"
            seen = []
            def batch(profile, specs, **kwargs):
                seen.append((profile.speaker_id, profile.rvc_model_dir))
                items = []
                for spec in specs:
                    wav = Path(kwargs["staging_dir"]) / f"{spec.line_id}.wav"
                    wav.parent.mkdir(parents=True, exist_ok=True)
                    wav.write_bytes(b"wav")
                    items.append({"line_id": spec.line_id, "final_wav_path": str(wav)})
                return {"profile_hash": "profile", "items": items}
            def encode(source, target, **kwargs):
                return _mock_encode_target(target)
            with mock.patch("run.generate_dub.load_speaker_lines", side_effect=lambda name, **kw: lines[name]), \
                 mock.patch("mapping.reference_set.references_for", return_value=refs), \
                 mock.patch("pipeline.voice_synth.synthesize_speaker_batch", side_effect=batch), \
                 mock.patch("run.generate_dub.encode_to_output", side_effect=encode):
                plan = plan_speaker("pyro", model_store=store, require_rvc=True,
                                    allow_unvalidated=True, candidate_models={"pyro": candidate},
                                    candidate_dataset_root=datasets)
                self.assertEqual(plan["rvc_model_dir"], candidate)
                self.assertEqual(plan["rvc_model_hash"], record["model_hash"])
                self.assertTrue(plan["preview_only"])
                self.assertFalse(plan["rvc_ready"])
                self.assertIn("preview only", plan["blocked_reason"])
                self.assertEqual(plan["pending_lines"][0]["rvc_model_dir"], candidate)
                report = run_dub(speakers=["pyro", "soldier", "merasmus"], model_store=store,
                                 candidate_models={"pyro": candidate},
                                 candidate_dataset_root=datasets, use_rvc=True,
                                 allow_unvalidated=True, skip_gpu_check=True,
                                 output_root=root / "out", staging_root=root / "staging",
                                 ledger_path=root / "ledger.json", gate=self.fake_gate({}))
            self.assertEqual(report["completed_lines"], 3)
            self.assertEqual(seen, [("pyro", candidate), ("soldier", normal), ("pyro", candidate)])
            self.assertEqual(report["plans"][1]["rvc_model_hash"], soldier_hash)
            self.assertEqual(report["plans"][0]["pending_lines"][0]["rvc_model_hash"], record["model_hash"])
            self.assertEqual(report["plans"][2]["rvc_model_hash"], merasmus_hash)
            self.assertEqual(report["plans"][2]["pending_lines"][0]["rvc_model_hash"], record["model_hash"])

    def test_candidate_requires_explicit_preview_and_rvc_even_if_validation_passed(self):
        from run.generate_dub import plan_speaker, run_dub
        with tempfile.TemporaryDirectory(dir=ROOT / "thirdparty/tmp") as directory:
            root = Path(directory)
            store, datasets, candidate, record = self._candidate_fixture(root)
            record["validation"] = {"passed": True, "model_hash": record["model_hash"]}
            (candidate / "provenance.txt").write_text(json.dumps(record))
            with mock.patch("run.generate_dub.load_speaker_lines", return_value=[]), \
                 mock.patch("mapping.reference_set.references_for", return_value=(Reference("ref.wav", "ref"),)):
                plan = plan_speaker("pyro", model_store=store, require_rvc=True,
                                    allow_unvalidated=True, candidate_models={"pyro": candidate},
                                    candidate_dataset_root=datasets)
            self.assertTrue(plan["preview_only"])
            self.assertFalse(plan["rvc_ready"])
            for flags in ({"require_rvc": False, "allow_unvalidated": True},
                          {"require_rvc": True, "allow_unvalidated": False}):
                with self.subTest(flags=flags), self.assertRaises(ValueError):
                    plan_speaker("pyro", model_store=store, candidate_models={"pyro": candidate},
                                 candidate_dataset_root=datasets, **flags)
            for flags in ({"use_rvc": False, "allow_unvalidated": True},
                          {"use_rvc": True, "allow_unvalidated": False}):
                with self.subTest(flags=flags), self.assertRaises(ValueError):
                    run_dub(speakers=["pyro"], model_store=store,
                            candidate_models={"pyro": candidate}, candidate_dataset_root=datasets,
                            dry_run=True, **flags)

    def test_preview_tolerates_an_edited_supervisor_but_records_it(self):
        from run.generate_dub import plan_speaker
        with tempfile.TemporaryDirectory(dir=ROOT / "thirdparty/tmp") as directory:
            root = Path(directory)
            store, datasets, candidate, record = self._candidate_fixture(
                root, code_overrides={"run/rvc_train.py": "1" * 64})
            with mock.patch("run.generate_dub.load_speaker_lines", return_value=[]), \
                 mock.patch("mapping.reference_set.references_for",
                            return_value=(Reference("ref.wav", "ref"),)), \
                 mock.patch("run.generate_dub._log") as log:
                plan = plan_speaker("pyro", model_store=store, require_rvc=True,
                                    allow_unvalidated=True, candidate_models={"pyro": candidate},
                                    candidate_dataset_root=datasets, ledger={})
            self.assertEqual(plan["rvc_model_dir"], candidate)
            self.assertTrue(plan["preview_only"])
            self.assertIn("candidate-lineage-supervisor", [call.args[0] for call in log.call_args_list])

    def test_preview_refuses_a_candidate_trained_by_a_different_step_script(self):
        from run.generate_dub import plan_speaker
        with tempfile.TemporaryDirectory(dir=ROOT / "thirdparty/tmp") as directory:
            root = Path(directory)
            store, datasets, candidate, record = self._candidate_fixture(
                root, code_overrides={"run/rvc_step.py": "2" * 64})
            with mock.patch("run.generate_dub.load_speaker_lines", return_value=[]), \
                 mock.patch("mapping.reference_set.references_for",
                            return_value=(Reference("ref.wav", "ref"),)):
                with self.assertRaisesRegex(ValueError, "step lineage"):
                    plan_speaker("pyro", model_store=store, require_rvc=True,
                                 allow_unvalidated=True, candidate_models={"pyro": candidate},
                                 candidate_dataset_root=datasets, ledger={})

    def test_candidate_rejects_escape_symlink_wrong_owner_identity_and_stale_lineage(self):
        from run.generate_dub import plan_speaker
        with tempfile.TemporaryDirectory(dir=ROOT / "thirdparty/tmp") as directory:
            root = Path(directory)
            store, datasets, candidate, original = self._candidate_fixture(root)
            refs = (Reference("ref.wav", "ref"),)
            def attempt(path=candidate, owner="pyro"):
                with mock.patch("run.generate_dub.load_speaker_lines", return_value=[]), \
                     mock.patch("mapping.reference_set.references_for", return_value=refs):
                    return plan_speaker(owner, model_store=store, require_rvc=True,
                                        allow_unvalidated=True, candidate_models={owner: path},
                                        candidate_dataset_root=datasets)
            wrong = root / "escape"
            wrong.symlink_to(candidate, target_is_directory=True)
            cases = [("escape", wrong), ("wrong owner", candidate),
                     ("wrong identity", candidate), ("changed dataset", candidate),
                     ("pinned hash", candidate), ("model hash", candidate),
                     ("missing training parameters", candidate),
                     ("forged identity", candidate), ("training code", candidate),
                     ("pretrained command", candidate),
                     ("attempt id", candidate), ("symlink model", candidate),
                     ("symlink index", candidate),
                     ("symlink provenance", candidate)]
            for name, path in cases:
                with self.subTest(case=name):
                    record = json.loads(json.dumps(original))
                    if name == "wrong owner":
                        path = store / "_candidates" / "soldier" / candidate.name
                    elif name == "wrong identity":
                        record["training_identity"] = "d" * 64
                    elif name == "changed dataset":
                        (datasets / "pyro/clip.wav").write_bytes(b"changed")
                    elif name == "pinned hash":
                        record["pretrained"]["f0G48k.pth"] = "0" * 64
                    elif name == "model hash":
                        record["model_hash"] = "0" * 64
                    elif name == "missing training parameters":
                        del record["training_parameters"]
                    elif name == "forged identity":
                        forged = "a" * 64
                        forged_dir = candidate.with_name(forged)
                        candidate.rename(forged_dir)
                        record["training_identity"] = forged
                        record["command"][record["command"].index("--attempt-id") + 1] = forged
                        record["command"][record["command"].index("--output") + 1] = str(forged_dir)
                        path = forged_dir
                    elif name == "training code":
                        record["training_code"]["run/rvc_train.py"] = "0" * 64
                    elif name == "pretrained command":
                        record["command"][record["command"].index("--pretrain-g") + 1] = "other.pth"
                    elif name == "attempt id":
                        record["command"][record["command"].index("--attempt-id") + 1] = "e" * 64
                    elif name == "symlink model":
                        (candidate / "model.pth").rename(root / "weights")
                        (candidate / "model.pth").symlink_to(root / "weights")
                    elif name == "symlink index":
                        (candidate / "index.faiss").rename(root / "index")
                        (candidate / "index.faiss").symlink_to(root / "index")
                    elif name == "symlink provenance":
                        (candidate / "provenance.txt").rename(root / "record")
                        (candidate / "provenance.txt").symlink_to(root / "record")
                    if not (path / "provenance.txt").is_symlink() and path in (candidate, candidate.with_name("a" * 64)):
                        (path / "provenance.txt").write_text(json.dumps(record))
                    try:
                        with self.assertRaises((ValueError, RuntimeError)):
                            attempt(path)
                    finally:
                        if name == "forged identity":
                            path.rename(candidate)
                    if (candidate / "model.pth").is_symlink():
                        (candidate / "model.pth").unlink()
                        (root / "weights").rename(candidate / "model.pth")
                    if (candidate / "index.faiss").is_symlink():
                        (candidate / "index.faiss").unlink()
                        (root / "index").rename(candidate / "index.faiss")
                    if (candidate / "provenance.txt").is_symlink():
                        (candidate / "provenance.txt").unlink()
                        (root / "record").rename(candidate / "provenance.txt")
                    (datasets / "pyro/clip.wav").write_bytes(b"current staged training clip")

    def test_candidate_does_not_bless_donor_and_refuses_invalid_mapping_key(self):
        from run.generate_dub import plan_speaker
        with tempfile.TemporaryDirectory(dir=ROOT / "thirdparty/tmp") as directory:
            root = Path(directory)
            store, datasets, candidate, record = self._candidate_fixture(root, "scout")
            refs = (Reference("ref.wav", "ref"),)
            with mock.patch("run.generate_dub.load_speaker_lines", return_value=[]), \
                 mock.patch("mapping.reference_set.references_for", return_value=refs):
                with self.assertRaises(ValueError):
                    plan_speaker("scout", model_store=store, require_rvc=True,
                                 allow_unvalidated=True, candidate_models={"typo": candidate},
                                 candidate_dataset_root=datasets)
                donor = plan_speaker("bot_worker", model_store=store, require_rvc=True,
                                     allow_unvalidated=True, candidate_models={"scout": candidate},
                                     candidate_dataset_root=datasets)
            self.assertFalse(donor["preview_only"])
            self.assertIsNone(donor["rvc_model_hash"])
            self.assertIn("donor", donor["blocked_reason"])

    def test_pyro_uses_mask_dsp_without_english_source_and_three_arg_mock(self):
        lines = self._gate_lines([("PYRO-TEST", "Ez itt rendben van")])
        calls = []
        def dsp(source, target, variant):
            calls.append(variant)
            return source
        with tempfile.TemporaryDirectory(dir=ROOT / "bin/staging") as directory, mock.patch(
                "mapping.variant_profiles.apply_variant_dsp", side_effect=dsp):
            root = Path(directory)
            report = self._run_gate_case(root, lines, self.fake_gate({}), speaker="pyro")
            self.assertEqual(report["completed_lines"], 1)
            self.assertEqual(calls, ["pyro_mask"])

    def test_mvm_dsp_uses_english_source_and_persists_pitch_ratio(self):
        import json
        lines = self._gate_lines([("SOLDI-TEST", "Ez itt rendben van")])
        lines[0]["rel_path"] = "mvm/norm/vo/soldier_test.mp3"
        lines[0]["variant"] = "mvm_normal"
        with tempfile.TemporaryDirectory(dir=ROOT / "bin/staging") as directory:
            root = Path(directory)
            english = root / "input/sound/vo" / lines[0]["rel_path"]
            english.parent.mkdir(parents=True)
            english.write_bytes(b"English source")
            seen = []
            def dsp(source, target, variant, *, english_reference_path, speaker):
                seen.append((variant, english_reference_path, speaker))
                return {"output_path": source, "pitch_ratio": .52, "english_f0_hz": 151.0}
            with mock.patch("mapping.variant_profiles.apply_variant_dsp", side_effect=dsp):
                self._run_gate_case(root, lines, self.fake_gate({}), speaker="soldier",
                                    input_root=root / "input")
            self.assertEqual(seen, [("mvm_normal", english, "soldier")])
            entry = json.loads((root / "ledger.json").read_text())["soldier"]["SOLDI-TEST"]
            self.assertEqual((entry["pitch_ratio"], entry["english_f0_hz"]), (.52, 151.0))

    def test_mvm_english_source_retains_three_argument_mock_compatibility(self):
        lines = self._gate_lines([("SOLDI-TEST", "Ez itt rendben van")])
        lines[0]["rel_path"] = "mvm/norm/vo/soldier_test.mp3"
        with tempfile.TemporaryDirectory(dir=ROOT / "bin/staging") as directory:
            root = Path(directory)
            english = root / "input/sound/vo" / lines[0]["rel_path"]
            english.parent.mkdir(parents=True)
            english.write_bytes(b"source")
            with mock.patch("mapping.variant_profiles.apply_variant_dsp",
                            side_effect=lambda source, target, variant: source) as dsp:
                report = self._run_gate_case(root, lines, self.fake_gate({}),
                                             speaker="soldier", input_root=root / "input")
            self.assertEqual(report["completed_lines"], 1)
            self.assertEqual(dsp.call_args.kwargs, {})

    def test_bombinomicon_voice_owner_and_delivery_matched_references(self):
        from run.generate_dub import load_speaker_lines, plan_speaker
        row = next(row for row in load_speaker_lines("merasmus", apply_accents=False)
                   if row["line_id"] == "MERAS-0207")
        self.assertEqual(row["rel_path"], "halloween_merasmus/sf12_bcon_headbomb44.mp3")
        self.assertEqual(row["voice_speaker"], "bombinomicon")
        refs = (Reference("bomb.wav", "Bombinomicon"),)
        with tempfile.TemporaryDirectory(dir=ROOT / "bin/staging") as directory, mock.patch(
                "run.generate_dub.load_speaker_lines", return_value=[row]), mock.patch(
                "mapping.reference_set.references_for_line", return_value=refs) as line_refs, mock.patch(
                "mapping.reference_set.references_for", return_value=refs):
            plan = plan_speaker("merasmus", model_store=Path(directory) / "models",
                                delivery_match_refs=True, input_root=Path(directory) / "input")
            self.assertEqual(plan["pending_lines"][0]["references"], refs)
            self.assertEqual(plan["pending_lines"][0]["voice_speaker"], "bombinomicon")
            self.assertEqual(line_refs.call_args.args, ("bombinomicon",))
            self.assertEqual(line_refs.call_args.kwargs["path"], row["rel_path"])

    def test_load_lines_can_attach_delivery_references(self):
        from run.generate_dub import load_speaker_lines
        refs = (Reference("bomb.wav", "Bombinomicon"),)
        with mock.patch("mapping.reference_set.references_for_line", return_value=refs) as selector:
            rows = load_speaker_lines("merasmus", apply_accents=False, delivery_match_refs=True)
        line = next(row for row in rows if row["line_id"] == "MERAS-0207")
        self.assertEqual(line["references"], refs)
        self.assertEqual(line["voice_speaker"], "bombinomicon")
        self.assertIn("delivery", selector.call_args.kwargs)

    def test_delivery_references_and_bombinomicon_model_reach_synthesis(self):
        from run.generate_dub import run_dub
        lines = self._gate_lines([("MERAS-0207", "Ez itt rendben van"),
                                  ("MERAS-0208", "És ez is rendben van")])
        lines[0].update(rel_path="halloween_merasmus/sf12_bcon_headbomb44.mp3",
                        delivery="excited")
        lines[1].update(rel_path="halloween_merasmus/sf12_bcon_other.mp3",
                        delivery="quiet")
        refs = {"excited": (Reference("loud.wav", "loud"),),
                "quiet": (Reference("soft.wav", "soft"),)}
        seen = []
        def batch(profile, specs, **kwargs):
            seen.append((profile.speaker_id, profile.references, profile.rvc_model_dir,
                         [spec.line_id for spec in specs]))
            items = []
            for spec in specs:
                path = Path(kwargs["staging_dir"]) / "drama3" / f"{spec.line_id}.wav"
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(b"wav")
                items.append({"line_id": spec.line_id, "final_wav_path": str(path)})
            return {"profile_hash": "profile", "items": items}
        def encode(source, target, **kwargs):
            return _mock_encode_target(target)
        with tempfile.TemporaryDirectory(dir=ROOT / "bin/staging") as directory:
            root = Path(directory)
            for speaker in ("merasmus", "bombinomicon"):
                model = root / "models" / speaker
                model.mkdir(parents=True)
                (model / "model.pth").write_bytes(speaker.encode())
                digest = hashlib.sha256(speaker.encode()).hexdigest()
                (model / "provenance.txt").write_text(json.dumps({
                    "model_hash": digest, "validation": {"passed": True, "model_hash": digest,
                    "gate": {"status": "PASS", "criteria_version": "textless-v2"}}}))
            with mock.patch("run.generate_dub.load_speaker_lines", return_value=lines), mock.patch(
                    "mapping.reference_set.references_for", return_value=refs["quiet"]), mock.patch(
                    "mapping.reference_set.references_for_line",
                    side_effect=lambda speaker, **kwargs: refs[kwargs["delivery"]]), mock.patch(
                    "pipeline.voice_synth.synthesize_speaker_batch", side_effect=batch), mock.patch(
                    "run.generate_dub.encode_to_output", side_effect=encode), mock.patch(
                    "mapping.variant_profiles.apply_variant_dsp", side_effect=lambda source, target, variant: source):
                report = run_dub(speakers=["merasmus"], output_root=root / "out",
                                 staging_root=root / "staging", ledger_path=root / "ledger.json",
                                 input_root=root / "input", model_store=root / "models",
                                 gate=self.fake_gate({}), skip_gpu_check=True,
                                 delivery_match_refs=True, use_rvc=True,
                                 allow_unvalidated=True)
            self.assertEqual(report["completed_lines"], 2)
            self.assertEqual([entry[0:2] for entry in seen],
                             [("bombinomicon", refs["excited"]),
                              ("bombinomicon", refs["quiet"])])
            self.assertTrue(all(entry[2] == root / "models/bombinomicon" for entry in seen))

    def test_cli_verifier_and_delivery_flags(self):
        from run.generate_dub import _build_parser
        args = _build_parser().parse_args(["--identity-gate", "--delivery-refs"])
        self.assertEqual((args.identity_gate, args.delivery_refs), (True, True))
        self.assertEqual(_build_parser().parse_args(["--verifier-mode", "high_precision"])
                         .verifier_mode, "high_precision")

    def test_identity_rejection_persists_badness_and_advances_retry_seed(self):
        import json
        from run.generate_dub import run_dub
        with tempfile.TemporaryDirectory(dir=ROOT / "bin/staging") as directory:
            root = Path(directory)
            lines = self._gate_lines([("L1", "Ez itt rendben van")])
            reason = "identity ratio 0.41 below 0.65 speaker floor"
            def reject(row, take):
                return {"passed": False, "reasons": [reason], "composite_badness": .81}
            first = self._run_gate_case(root, lines, self.fake_gate({}), identity_gate=reject)
            self.assertFalse((root / "out/sound/vo/L1.wav").exists())
            entry = json.loads((root / "ledger.json").read_text())["unit"]["L1"]
            self.assertEqual((entry["rejected"], entry["attempts"]), (True, 1))
            self.assertIn(reason, entry["last_problems"])
            self.assertEqual(entry["composite_badness"], .81)
            self.assertEqual(first["gate"]["failures"][0]["composite_badness"], .81)
            received = []
            second = self._run_gate_case(root, lines, self.fake_gate({}),
                                         received_seeds=received,
                                         identity_gate=lambda row, take: {"passed": True, "reasons": [],
                                                                          "composite_badness": -.2})
            self.assertEqual(received, [43])
            self.assertEqual(second["completed_lines"], 1)

    def test_verifier_mode_calls_verify_take_with_source_and_voice_owner(self):
        from run.generate_dub import run_dub
        lines = self._gate_lines([("MERAS-0207", "Ez itt rendben van")])
        lines[0]["rel_path"] = "halloween_merasmus/sf12_bcon_headbomb44.mp3"
        with tempfile.TemporaryDirectory(dir=ROOT / "bin/staging") as directory:
            root = Path(directory)
            english = root / "input/sound/vo" / lines[0]["rel_path"]
            english.parent.mkdir(parents=True)
            english.write_bytes(b"source")
            model = root / "models/merasmus"
            model.mkdir(parents=True)
            def batch(profile, specs, **kwargs):
                path = root / "take.wav"
                path.write_bytes(b"wav")
                return {"profile_hash": "profile", "items": [{"line_id": specs[0].line_id,
                                                                "final_wav_path": str(path)}]}
            with mock.patch("run.generate_dub.load_speaker_lines", return_value=lines), mock.patch(
                    "mapping.reference_set.references_for", return_value=(Reference("a.wav", "a"),
                                                                           Reference("b.wav", "b"))), mock.patch(
                    "pipeline.voice_synth.synthesize_speaker_batch", side_effect=batch), mock.patch(
                    "qa.verifier.verify_take", return_value={"passed": False,
                                                              "reasons": ["wrong speaker"],
                                                              "composite_badness": .75}) as verify:
                report = run_dub(speakers=["merasmus"], input_root=root / "input",
                                 output_root=root / "out", staging_root=root / "staging",
                                 ledger_path=root / "ledger.json", model_store=root / "models",
                                 gate=self.fake_gate({}), skip_gpu_check=True,
                                 verifier_mode="high_precision",
                                 allow_unvalidated=True)
            self.assertEqual(verify.call_args.args[0], english)
            self.assertEqual(verify.call_args.args[4], "bombinomicon")
            self.assertEqual(verify.call_args.kwargs["mode"], "high_precision")
            self.assertEqual(report["failed_lines"], 1)
            self.assertFalse((root / "out/sound/vo" / lines[0]["rel_path"]).exists())

    @staticmethod
    def fake_gate(verdicts):
        def gate(items, *, language, min_similarity, short_line_tokens):
            reports = []
            for expected, path in items:
                score, problems = verdicts.get(Path(path).stem, (1.0, []))
                reports.append({"path": str(path), "similarity": score,
                                "passed": score >= min_similarity, "problems": problems,
                                "transcript": expected})
            failed = [item for item in reports if not item["passed"]]
            return {"checked": len(reports), "passed": len(reports) - len(failed),
                    "failed": len(failed), "failures": failed,
                    "mean_similarity": sum(x["similarity"] for x in reports) / len(reports)
                    if reports else None, "reports": reports}
        return gate

    def _run_gate_case(self, root, lines, gate, *, batch_size=10,
                       take_seconds=None, received_seeds=None, speaker="unit",
                       input_root=None, identity_gate=None, audition_only=False,
                       encode_fn=None, run_options=None):
        from run.generate_dub import run_dub
        model = root / "models" / speaker
        model.mkdir(parents=True, exist_ok=True)
        (model / "model.pth").touch()
        (model / "provenance.txt").write_text("trained", encoding="utf-8")

        def batch(profile, pending, **kwargs):
            items = []
            for row in pending:
                output = Path(kwargs["staging_dir"]) / "drama3" / f"{row.line_id}.wav"
                output.parent.mkdir(parents=True, exist_ok=True)
                if received_seeds is not None:
                    received_seeds.append(row.sampling.seed)
                if take_seconds is None:
                    output.write_bytes(b"wav")
                else:
                    with wave.open(str(output), "wb") as handle:
                        handle.setnchannels(1)
                        handle.setsampwidth(2)
                        handle.setframerate(8000)
                        handle.writeframes(b"\0\0" * round(take_seconds * 8000))
                items.append({"line_id": row.line_id, "final_wav_path": str(output)})
            return {"profile_hash": "profile", "items": items}

        def encode(source, target, **kwargs):
            return _mock_encode_target(target)

        with mock.patch("run.generate_dub.load_speaker_lines", return_value=lines), mock.patch(
                "mapping.reference_set.references_for", return_value=(Reference("ref.wav", "ref"),)), mock.patch(
                "pipeline.voice_synth.synthesize_speaker_batch", side_effect=batch), mock.patch(
                "run.generate_dub.encode_to_output", side_effect=encode_fn or encode):
            options = dict(speakers=[speaker], output_root=root / "out",
                           staging_root=root / "staging", ledger_path=root / "ledger.json",
                           model_store=root / "models", skip_gpu_check=True,
                           batch_size=batch_size, gate=gate, identity_gate=identity_gate,
                           allow_unvalidated=True,
                           **({"audition_only": True} if audition_only else {}),
                           input_root=input_root or root / "input")
            options.update(run_options or {})
            return run_dub(**options)

    def test_audition_can_show_bad_timing_without_accepting_it_for_production(self):
        from run.generate_dub import plan_speaker, run_dub
        with tempfile.TemporaryDirectory(dir=ROOT / "bin/staging") as directory:
            root = Path(directory)
            lines = self._gate_lines([("L1", "Ez itt rendben van")])
            lines[0]["seconds"] = 1.0
            try:
                report = self._run_gate_case(root, lines, self.fake_gate({}),
                                             take_seconds=4.0, audition_only=True)
            except TypeError as exc:
                self.fail(f"isolated audition write missing: {exc}")
            self.assertEqual(report["failed_lines"], 0)
            self.assertEqual(report["completed_lines"], 1)
            verdict = report["gate"]["verdicts"][0]
            self.assertFalse(verdict["passed"])
            self.assertTrue(verdict["written"])
            self.assertIn("duration_runaway", verdict["problems"])
            ledger = json.loads((root / "ledger.json").read_text())
            self.assertTrue(ledger["unit"]["L1"]["audition_only"])
            with mock.patch("run.generate_dub.load_speaker_lines", return_value=lines), mock.patch(
                    "mapping.reference_set.references_for", return_value=(Reference("ref.wav", "ref"),)):
                plan = plan_speaker("unit", output_root=root / "out", ledger=ledger,
                                    model_store=root / "models")
            self.assertEqual(plan["completed_lines"], 0)
            with self.assertRaisesRegex(ValueError, "staging|audition"):
                run_dub(speakers=[], audition_only=True, allow_unvalidated=True,
                        output_root=ROOT / "output")

    def test_duration_runaway_rejected_and_retry_advances_seed(self):
        import json
        with tempfile.TemporaryDirectory(dir=ROOT / "bin/staging") as directory:
            root = Path(directory)
            lines = self._gate_lines([("DEMOM-0235", "Ez itt rendben van")])
            lines[0]["seconds"] = 0.63
            seeds = []
            first = self._run_gate_case(root, lines, self.fake_gate({}),
                                        take_seconds=6.7, received_seeds=seeds)
            rejected = json.loads((root / "ledger.json").read_text())["unit"]["DEMOM-0235"]
            self.assertFalse((root / "out/sound/vo/DEMOM-0235.wav").exists())
            self.assertEqual((first["completed_lines"], first["failed_lines"]), (0, 1))
            self.assertEqual((rejected["rejected"], rejected["attempts"]), (True, 1))
            self.assertAlmostEqual(rejected["last_duration_ratio"], 6.7 / 0.63)
            self.assertIn("duration_runaway", rejected["last_problems"])
            self.assertAlmostEqual(first["gate"]["failures"][0]["duration_ratio"], 6.7 / 0.63)
            self.assertIn("duration_runaway", first["gate"]["failures"][0]["problems"])
            self.assertAlmostEqual(first["gate"]["failures"][0]["last_duration_ratio"], 6.7 / 0.63)
            self.assertIn("duration_runaway", first["gate"]["failures"][0]["last_problems"])
            second = self._run_gate_case(root, lines, self.fake_gate({}),
                                         take_seconds=0.63, received_seeds=seeds)
            self.assertEqual(seeds, [42, 43])
            self.assertEqual(second["completed_lines"], 1)
            self.assertTrue((root / "out/sound/vo/DEMOM-0235.wav").is_file())

    def test_duration_truncated_rejected_without_output(self):
        import json
        with tempfile.TemporaryDirectory(dir=ROOT / "bin/staging") as directory:
            root = Path(directory)
            lines = self._gate_lines([("L1", "Ez itt rendben van")])
            report = self._run_gate_case(root, lines, self.fake_gate({}), take_seconds=0.34)
            rejected = json.loads((root / "ledger.json").read_text())["unit"]["L1"]
            self.assertFalse((root / "out/sound/vo/L1.wav").exists())
            self.assertEqual((report["completed_lines"], report["gate"]["failed_lines"]), (0, 1))
            self.assertEqual((rejected["rejected"], rejected["attempts"]), (True, 1))
            self.assertAlmostEqual(rejected["last_duration_ratio"], 0.34)
            self.assertIn("duration_truncated", rejected["last_problems"])
            self.assertIn("duration_truncated", report["gate"]["failures"][0]["problems"])

    def test_duration_runaway_at_boundary_overrides_short_line_exemption(self):
        import json
        with tempfile.TemporaryDirectory(dir=ROOT / "bin/staging") as directory:
            root = Path(directory)
            lines = self._gate_lines([("L1", "Jaj!")])
            lines[0]["seconds"] = 0.4
            report = self._run_gate_case(root, lines, self.fake_gate({"L1": (0.2, ["low"])}),
                                         take_seconds=1.0)
            rejected = json.loads((root / "ledger.json").read_text())["unit"]["L1"]
            self.assertFalse((root / "out/sound/vo/L1.wav").exists())
            self.assertEqual((report["gate"]["short_lines"], report["gate"]["failed_lines"]), (1, 1))
            self.assertEqual((rejected["attempts"], rejected["last_duration_ratio"]), (1, 2.5))
            self.assertIn("duration_runaway", rejected["last_problems"])

    def test_duration_review_band_passes_and_flags_for_human_review(self):
        import json
        with tempfile.TemporaryDirectory(dir=ROOT / "bin/staging") as directory:
            root = Path(directory)
            lines = self._gate_lines([("L1", "Ez itt rendben van")])
            report = self._run_gate_case(root, lines, self.fake_gate({}), take_seconds=1.6)
            completed = json.loads((root / "ledger.json").read_text())["unit"]["L1"]
            self.assertTrue((root / "out/sound/vo/L1.wav").is_file())
            self.assertEqual((report["completed_lines"], report["gate"]["passed_lines"]), (1, 1))
            self.assertEqual(completed["duration_ratio"], 1.6)
            self.assertIn("duration_review", completed["problems"])
            self.assertEqual(report["gate"]["duration_review_count"], 1)
            self.assertEqual(report["gate"]["review_lines"], [
                {"line_id": "L1", "duration_ratio": 1.6, "problems": ["duration_review"]}])

    def test_normal_duration_passes_without_review(self):
        import json
        with tempfile.TemporaryDirectory(dir=ROOT / "bin/staging") as directory:
            root = Path(directory)
            lines = self._gate_lines([("L1", "Ez itt rendben van")])
            report = self._run_gate_case(root, lines, self.fake_gate({}), take_seconds=0.35)
            completed = json.loads((root / "ledger.json").read_text())["unit"]["L1"]
            self.assertTrue((root / "out/sound/vo/L1.wav").is_file())
            self.assertEqual((report["completed_lines"], report["gate"]["failed_lines"]), (1, 0))
            self.assertEqual(completed["duration_ratio"], 0.35)
            self.assertNotIn("problems", completed)
            self.assertEqual(report["gate"]["duration_review_count"], 0)
            self.assertEqual(report["gate"]["review_lines"], [])

    @staticmethod
    def _gate_lines(texts):
        return [{"line_id": line_id, "rel_path": f"{line_id}.wav", "hungarian": text,
                 "tags": "", "style": "", "seconds": 1.0,
                 "target_output_path": f"sound/vo/{line_id}.wav",
                 "line_hash": hashlib.sha256(line_id.encode()).hexdigest()}
                for line_id, text in texts]

    def test_gate_pass_encodes_and_marks_line_complete(self):
        with tempfile.TemporaryDirectory(dir=ROOT / "bin/staging") as directory:
            root = Path(directory)
            report = self._run_gate_case(root, self._gate_lines([("L1", "Ez itt rendben van")]),
                                         self.fake_gate({"L1": (0.9, [])}))
            import json
            ledger = json.loads((root / "ledger.json").read_text(encoding="utf-8"))
            self.assertTrue((root / "out/sound/vo/L1.wav").is_file())
            self.assertIn("L1", ledger["unit"])
            self.assertEqual((report["gate"]["gated_lines"], report["gate"]["passed_lines"],
                              report["gate"]["failed_lines"]), (1, 1, 0))

    def test_gate_failure_isolated_and_reported_with_rejection_record(self):
        with tempfile.TemporaryDirectory(dir=ROOT / "bin/staging") as directory:
            root = Path(directory)
            lines = self._gate_lines([("L1", "Ez itt rendben van"),
                                      ("L2", "Ez is rendben van")])
            report = self._run_gate_case(root, lines,
                                         self.fake_gate({"L1": (0.2, ["similarity below minimum"]),
                                                         "L2": (0.9, [])}))
            import json
            ledger = json.loads((root / "ledger.json").read_text(encoding="utf-8"))
            self.assertFalse((root / "out/sound/vo/L1.wav").exists())
            self.assertEqual(ledger["unit"]["L1"]["attempts"], 1)
            self.assertTrue(ledger["unit"]["L1"]["rejected"])
            self.assertTrue((root / "out/sound/vo/L2.wav").is_file())
            self.assertIn("L2", ledger["unit"])
            self.assertEqual(report["completed_lines"], 1)
            self.assertEqual(report["failed_lines"], 1)
            self.assertEqual(report["gate"]["failures"], [
                {"line_id": "L1", "similarity": 0.2,
                 "problems": ["similarity below minimum"]}])

    def test_gate_exception_stops_without_accepting_lines(self):
        with tempfile.TemporaryDirectory(dir=ROOT / "bin/staging") as directory:
            root = Path(directory)
            def broken(*args, **kwargs):
                raise RuntimeError("Whisper model missing")
            with self.assertRaisesRegex(RuntimeError, "intelligibility gate.*Whisper model missing"):
                self._run_gate_case(root, self._gate_lines([("L1", "Szia")]), broken)
            self.assertFalse((root / "out/sound/vo/L1.wav").exists())
            self.assertFalse((root / "ledger.json").exists())

    def test_gate_summary_handles_all_fail_and_single_line(self):
        with tempfile.TemporaryDirectory(dir=ROOT / "bin/staging") as directory:
            root = Path(directory)
            report = self._run_gate_case(root, self._gate_lines([("L1", "Ez itt rendben van"),
                                                                  ("L2", "Ez is rendben van")]),
                                         self.fake_gate({"L1": (0.2, ["low"]), "L2": (0.3, ["low"])}))
            self.assertEqual((report["gate"]["gated_lines"], report["gate"]["passed_lines"],
                              report["gate"]["failed_lines"]), (2, 0, 2))
            self.assertAlmostEqual(report["gate"]["mean_similarity"], 0.25)
        with tempfile.TemporaryDirectory(dir=ROOT / "bin/staging") as directory:
            root = Path(directory)
            report = self._run_gate_case(root, self._gate_lines([("L1", "Ez itt rendben van")]),
                                         self.fake_gate({"L1": (0.9, [])}))
            self.assertEqual(report["gate"]["gated_lines"], 1)
            self.assertAlmostEqual(report["gate"]["min_similarity"], 0.9)

    def test_short_line_boundary_accepts_one_token_but_rejects_four(self):
        with tempfile.TemporaryDirectory(dir=ROOT / "bin/staging") as directory:
            root = Path(directory)
            gate = self.fake_gate({"L1": (0.33, ["similarity below minimum"]),
                                   "L2": (0.33, ["similarity below minimum"])})
            report = self._run_gate_case(root, self._gate_lines([("L1", "Jaj!"),
                                                                  ("L2", "Ez itt nagyon rossz")]), gate)
            self.assertTrue((root / "out/sound/vo/L1.wav").is_file())
            self.assertFalse((root / "out/sound/vo/L2.wav").exists())
            self.assertEqual(report["gate"]["short_lines"], 1)
            self.assertEqual(report["gate"]["short_line_verdicts"][0]["line_id"], "L1")
            self.assertEqual(report["gate"]["failures"][0]["line_id"], "L2")

    def test_encode_uses_reference_mastering_for_readable_wav(self):
        from run.generate_dub import encode_to_output
        with tempfile.TemporaryDirectory(dir=ROOT / "bin/staging") as directory:
            root = Path(directory)
            source, reference, target = root / "source.wav", root / "reference.wav", root / "target.wav"
            _write_test_wav(source, seconds=1.0, level=7000)
            _write_test_wav(reference, seconds=1.0, level=15000)
            result = encode_to_output(source, target, reference_audio_path=reference)
            self.assertTrue(target.is_file())
            self.assertIn("reference_rms_dbfs", result["mastering"])

    def test_encode_gates_mocked_non_wav_fallback_and_hashes_real_bytes(self):
        from run.generate_dub import encode_to_output
        with tempfile.TemporaryDirectory(dir=ROOT / "bin/staging") as directory:
            root = Path(directory)
            output = root / "out"
            source, target = root / "source.raw", output / "sound/vo/line.wav"
            source.write_bytes(b"not a wav container")

            def runner(command, **kwargs):
                _write_test_wav(command[-1], seconds=0.5)
                return mock.Mock(returncode=0, stderr="")

            result = encode_to_output(source, target, output_root=output,
                                      rel_path="line.wav", runner=runner)
            actual = hashlib.sha256(target.read_bytes()).hexdigest()
            self.assertEqual(result["sha256"], actual)
            self.assertEqual(result["bytes"], target.stat().st_size)
            self.assertEqual(result["final_checks"]["sha256"], actual)
            self.assertEqual(result["final_checks"]["verdict"], "pass")
            self.assertTrue(result["final_checks"]["grade"]["measurements"]["readable"])

    def test_final_verdict_labels_must_match_their_boolean_evidence(self):
        from run.generate_dub import FinalPublicationError, _require_final_checks
        with tempfile.TemporaryDirectory(dir=ROOT / "bin/staging") as directory:
            target = Path(directory) / "final.wav"
            _write_test_wav(target)
            digest = hashlib.sha256(target.read_bytes()).hexdigest()
            grade = {
                "passed": True, "verdict": "pass", "problems": [],
                "measurements": {key: None for key in (
                    "container", "container_ok", "readable", "silent", "duration_s",
                    "sample_rate", "sample_rate_ok", "channels", "channels_ok",
                    "rms_dbfs", "peak_dbfs", "clipping_ratio")}}
            valid = {
                "version": "final_publication/1", "sha256": digest,
                "passed": True, "verdict": "pass", "problems": [],
                "grade": grade,
                "validator": {"passed": True, "problems": [],
                              "gate": {"passed": True, "path": str(target)},
                              "verifier": None},
                "output_path": str(target)}
            for label_path, label, component_passed in (
                    ("top", "review", True), ("grade", "fail", True),
                    ("grade", "review", True), ("validator", "fail", True),
                    ("validator", "pass", False), ("top", "pending", True),
                    ("validator", "pending", True)):
                with self.subTest(label_path=label_path, label=label):
                    checks = json.loads(json.dumps(valid))
                    if label_path == "top":
                        checks["verdict"] = label
                    elif label_path == "grade":
                        checks["grade"]["verdict"] = label
                    else:
                        checks["validator"]["passed"] = component_passed
                        checks["validator"]["verdict"] = label
                        checks["passed"] = component_passed
                        checks["verdict"] = "fail" if not component_passed else "pass"
                    for require_pass in (True, False):
                        with self.subTest(require_pass=require_pass), self.assertRaises(
                                FinalPublicationError):
                            _require_final_checks(
                                checks, sha256=digest, require_pass=require_pass,
                                output_path=target, rel_path="line.wav")

            review = json.loads(json.dumps(valid))
            review.update(passed=False, verdict="review")
            review["grade"].update(passed=False, verdict="review")
            review["validator"].update(passed=False, verdict="review")
            normalized = _require_final_checks(review, sha256=digest, require_pass=False,
                                               output_path=target, rel_path="line.wav")
            self.assertFalse(normalized["passed"])
            self.assertEqual(normalized["verdict"], "review")

    def test_encode_forwards_original_slot_duration_to_mastering(self):
        from run.generate_dub import encode_to_output
        with tempfile.TemporaryDirectory(dir=ROOT / "bin/staging") as tmp:
            root = Path(tmp)
            source, reference, target = (root / "source.wav", root / "reference.wav",
                                         root / "output.wav")
            with wave.open(str(source), "wb") as handle:
                handle.setnchannels(1)
                handle.setsampwidth(2)
                handle.setframerate(8000)
                handle.writeframes(b"\0\0" * 8000)
            reference.write_bytes(b"original")
            def master(source_wav, target_path, **kwargs):
                _write_test_wav(target_path, seconds=0.9)
                return {"sha256": "ignored"}
            with mock.patch("pipeline.audio_mastering.master_audio",
                            side_effect=master) as mastering:
                encode_to_output(source, target, reference_audio_path=reference,
                                 target_seconds=0.9)
            self.assertEqual(mastering.call_args.kwargs["target_seconds"], 0.9)
            self.assertTrue(mastering.call_args.kwargs["reject_unfittable"])

    def test_encode_rejects_malformed_or_empty_encoder_bytes_and_preserves_prior(self):
        from run.generate_dub import FinalPublicationError, encode_to_output
        with tempfile.TemporaryDirectory(dir=ROOT / "bin/staging") as directory:
            root = Path(directory)
            output = root / "out"
            source = root / "source.raw"
            source.write_bytes(b"not a wav container")
            target = output / "sound/vo/line.wav"
            for payload in (b"", b"encoded"):
                with self.subTest(payload=payload):
                    target.parent.mkdir(parents=True, exist_ok=True)
                    target.write_bytes(b"previous accepted take")

                    def runner(command, **kwargs):
                        Path(command[-1]).write_bytes(payload)
                        return mock.Mock(returncode=0, stderr="")

                    with self.assertRaises(FinalPublicationError):
                        encode_to_output(source, target, output_root=output,
                                         rel_path="line.wav", runner=runner)
                    self.assertEqual(target.read_bytes(), b"previous accepted take")

    def test_encode_rejects_decodable_silent_candidate_and_preserves_prior(self):
        from run.generate_dub import FinalPublicationError, encode_to_output
        with tempfile.TemporaryDirectory(dir=ROOT / "bin/staging") as directory:
            root = Path(directory)
            output = root / "out"
            source = root / "source.raw"
            source.write_bytes(b"not a wav container")
            target = output / "sound/vo/line.wav"
            target.parent.mkdir(parents=True)
            target.write_bytes(b"previous accepted take")

            def runner(command, **kwargs):
                _write_test_wav(command[-1], seconds=0.5, level=0)
                return mock.Mock(returncode=0, stderr="")

            with self.assertRaisesRegex(FinalPublicationError, "silent"):
                encode_to_output(source, target, output_root=output,
                                 rel_path="line.wav", runner=runner)
            self.assertEqual(target.read_bytes(), b"previous accepted take")

    def test_encode_rejects_stereo_final_candidate_even_when_decodable(self):
        from run.generate_dub import FinalPublicationError, encode_to_output
        with tempfile.TemporaryDirectory(dir=ROOT / "bin/staging") as directory:
            root = Path(directory)
            output = root / "out"
            source = root / "source.raw"
            source.write_bytes(b"not a wav container")
            target = output / "sound/vo/line.wav"

            def runner(command, **kwargs):
                _write_test_wav(command[-1], seconds=0.5, channels=2)
                return mock.Mock(returncode=0, stderr="")

            with self.assertRaisesRegex(FinalPublicationError, "channel"):
                encode_to_output(source, target, output_root=output,
                                 rel_path="line.wav", runner=runner)
            self.assertFalse(target.exists())

    def test_encode_validates_final_candidate_before_atomic_replacement(self):
        from run.generate_dub import encode_to_output
        with tempfile.TemporaryDirectory(dir=ROOT / "bin/staging") as directory:
            root = Path(directory)
            output = root / "out"
            source = root / "source.raw"
            source.write_bytes(b"not a wav container")
            target = output / "sound/vo/line.wav"
            seen = []

            def runner(command, **kwargs):
                _write_test_wav(command[-1], seconds=0.5)
                return mock.Mock(returncode=0, stderr="")

            def validator(candidate):
                candidate = Path(candidate)
                seen.append(candidate)
                self.assertTrue(candidate.is_file())
                self.assertNotEqual(candidate, target)
                return {"passed": True, "problems": [], "gate": {"path": str(candidate)}}

            result = encode_to_output(source, target, output_root=output,
                                      rel_path="line.wav", runner=runner,
                                      validator=validator)
            self.assertEqual(len(seen), 1)
            self.assertTrue(target.is_file())
            self.assertEqual(result["final_checks"]["sha256"],
                             hashlib.sha256(target.read_bytes()).hexdigest())

    def test_encode_rejects_unsafe_targets_before_any_write(self):
        from run.generate_dub import encode_to_output
        with tempfile.TemporaryDirectory(dir=ROOT / "bin/staging") as directory:
            root = Path(directory)
            output = root / "out"
            source = root / "source.raw"
            source.write_bytes(b"not a wav container")
            target = output / "sound/vo/line.wav"

            def runner(command, **kwargs):
                raise AssertionError("unsafe target reached the encoder")

            for rel_path in ("/absolute.wav", "../escape.wav", "dir\\line.wav", ""):
                with self.subTest(rel_path=rel_path):
                    with self.assertRaises(ValueError):
                        encode_to_output(source, target, output_root=output,
                                         rel_path=rel_path, runner=runner)
                    self.assertFalse(target.exists())
            with self.assertRaises(ValueError):
                encode_to_output(source, target, output_root=output,
                                 rel_path="different.wav", runner=runner)
            self.assertFalse(target.exists())

    def test_encode_rejects_symlinked_parent_escape_before_write(self):
        from run.generate_dub import encode_to_output
        with tempfile.TemporaryDirectory(dir=ROOT / "bin/staging") as directory:
            root = Path(directory)
            output, outside = root / "out", root / "outside"
            outside.mkdir()
            (output / "sound").mkdir(parents=True)
            (output / "sound/vo").symlink_to(outside, target_is_directory=True)
            target = output / "sound/vo/line.wav"
            source = root / "source.raw"
            source.write_bytes(b"not a wav container")

            def runner(command, **kwargs):
                raise AssertionError("symlink escape reached the encoder")

            with self.assertRaisesRegex(ValueError, "escape|contain"):
                encode_to_output(source, target, output_root=output,
                                 rel_path="line.wav", runner=runner)
            self.assertFalse((outside / "line.wav").exists())

    def test_run_rejects_damaged_final_candidate_after_pre_gate_passed(self):
        import json
        from run.generate_dub import encode_to_output
        with tempfile.TemporaryDirectory(dir=ROOT / "bin/staging") as directory:
            root = Path(directory)
            lines = self._gate_lines([("L1", "Ez itt rendben van")])

            def silent_encoder(command, **kwargs):
                _write_test_wav(command[-1], seconds=0.5, level=0)
                return mock.Mock(returncode=0, stderr="")

            report = self._run_gate_case(
                root, lines, self.fake_gate({}), encode_fn=encode_to_output,
                audition_only=True,
                run_options={"ffmpeg_runner": silent_encoder})
            target = root / "out/sound/vo/L1.wav"
            entry = json.loads((root / "ledger.json").read_text())["unit"]["L1"]
            self.assertFalse(target.exists())
            self.assertEqual((report["completed_lines"], report["failed_lines"]), (0, 1))
            self.assertTrue(entry["rejected"])
            self.assertNotIn("output_sha256", entry)
            self.assertIn("final_publication_rejected", " ".join(entry["last_problems"]))

    def test_run_binds_final_verdict_and_on_disk_hash_after_encoding(self):
        import json
        from run.generate_dub import encode_to_output
        with tempfile.TemporaryDirectory(dir=ROOT / "bin/staging") as directory:
            root = Path(directory)
            lines = self._gate_lines([("L1", "Ez itt rendben van")])
            seen = []

            def valid_encoder(command, **kwargs):
                _write_test_wav(command[-1], seconds=0.9)
                return mock.Mock(returncode=0, stderr="")

            def gate(items, *, language, min_similarity, short_line_tokens):
                seen.append(Path(items[0][1]))
                return self.fake_gate({})(items, language=language,
                                          min_similarity=min_similarity,
                                          short_line_tokens=short_line_tokens)

            report = self._run_gate_case(
                root, lines, gate, encode_fn=encode_to_output,
                audition_only=True,
                run_options={"ffmpeg_runner": valid_encoder})
            target = root / "out/sound/vo/L1.wav"
            entry = json.loads((root / "ledger.json").read_text())["unit"]["L1"]
            actual = hashlib.sha256(target.read_bytes()).hexdigest()
            self.assertEqual(report["completed_lines"], 1)
            self.assertEqual(len(seen), 2)
            self.assertNotEqual(seen[0], seen[1])
            self.assertEqual(entry["output_sha256"], actual)
            self.assertEqual(entry["final_checks"]["sha256"], actual)
            self.assertTrue(entry["final_checks"]["passed"])
            self.assertEqual(entry["final_checks"]["verdict"], "pass")
            self.assertEqual(entry["final_checks"]["version"],
                             "final_publication/1")
            self.assertEqual(entry["final_checks"]["gate"]["path"], "L1.wav")
            self.assertEqual(entry["final_checks"]["output_rel_path"], "L1.wav")
            self.assertEqual(entry["final_checks"]["output_path"], str(target))
            self.assertFalse(seen[1].exists(),
                             "durable evidence must not point at a deleted candidate")

    def test_wrong_encoder_return_hash_cannot_bless_published_bytes(self):
        import json
        with tempfile.TemporaryDirectory(dir=ROOT / "bin/staging") as directory:
            root = Path(directory)
            lines = self._gate_lines([("L1", "Ez itt rendben van")])

            def lying_encoder(source, target, **kwargs):
                target = Path(target)
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(b"unbound bytes")
                return {"output_path": str(target), "bytes": 13,
                        "sha256": "0" * 64}

            report = self._run_gate_case(root, lines, self.fake_gate({}),
                                         encode_fn=lying_encoder)
            entry = json.loads((root / "ledger.json").read_text())["unit"]["L1"]
            self.assertEqual((report["completed_lines"], report["failed_lines"]), (0, 1))
            self.assertTrue(entry["rejected"])
            self.assertNotIn("output_sha256", entry)
            self.assertNotIn("final_checks", entry)
            self.assertIn("digest", " ".join(entry["last_problems"]))

    def test_run_rejects_missing_malformed_or_unbound_final_verdicts(self):
        import json
        with tempfile.TemporaryDirectory(dir=ROOT / "bin/staging") as directory:
            root = Path(directory)
            lines = self._gate_lines([("L1", "Ez itt rendben van")])

            def mutate(name):
                def encoder(source, target, **kwargs):
                    result = _mock_encode_target(target)
                    checks = result["final_checks"]
                    if name == "missing":
                        result.pop("final_checks")
                    elif name == "wrong_version":
                        checks["version"] = "final_publication/0"
                    elif name == "non_bool":
                        checks["passed"] = "yes"
                    elif name == "unbound":
                        checks["sha256"] = "0" * 64
                    elif name == "incomplete_grade":
                        checks["grade"]["measurements"].pop("readable")
                    elif name == "no_gate":
                        checks["validator"].pop("gate")
                    elif name == "contradictory":
                        checks["passed"] = True
                        checks["validator"]["passed"] = False
                    return result
                return encoder

            expected = {
                "missing": "no final verdict",
                "wrong_version": "version",
                "non_bool": "boolean",
                "unbound": "bound",
                "incomplete_grade": "measurements",
                "no_gate": "gate",
                "contradictory": "contradicts",
            }
            for name, fragment in expected.items():
                with self.subTest(case=name):
                    case_root = root / name
                    report = self._run_gate_case(
                        case_root, lines, self.fake_gate({}),
                        encode_fn=mutate(name))
                    entry = json.loads(
                        (case_root / "ledger.json").read_text())["unit"]["L1"]
                    self.assertEqual((report["completed_lines"],
                                      report["failed_lines"]), (0, 1))
                    self.assertTrue(entry["rejected"])
                    self.assertNotIn("output_sha256", entry)
                    self.assertNotIn("final_checks", entry)
                    self.assertIn(fragment, " ".join(entry["last_problems"]))

    def test_run_rejects_unpassed_final_verdict_outside_an_audition(self):
        import json
        with tempfile.TemporaryDirectory(dir=ROOT / "bin/staging") as directory:
            root = Path(directory)
            lines = self._gate_lines([("L1", "Ez itt rendben van")])

            def failing_encoder(source, target, **kwargs):
                return _mock_encode_target(target, gate_passed=False)

            report = self._run_gate_case(root, lines, self.fake_gate({}),
                                         encode_fn=failing_encoder)
            entry = json.loads((root / "ledger.json").read_text())["unit"]["L1"]
            self.assertEqual((report["completed_lines"], report["failed_lines"]), (0, 1))
            self.assertTrue(entry["rejected"])
            self.assertNotIn("output_sha256", entry)
            self.assertNotIn("final_checks", entry)
            self.assertIn("did not pass", " ".join(entry["last_problems"]))

    def test_isolated_audition_keeps_false_final_verdict_labelled_and_durable(self):
        import json
        from run.generate_dub import encode_to_output
        with tempfile.TemporaryDirectory(dir=ROOT / "bin/staging") as directory:
            root = Path(directory)
            lines = self._gate_lines([("L1", "Ez itt rendben van")])

            def gate(items, **kwargs):
                final = "staging/encode" in str(Path(items[0][1]))
                return {"reports": [{
                    "path": items[0][1],
                    "similarity": 0.2 if final else 1.0,
                    "passed": not final,
                    "problems": (["final similarity below minimum"]
                                 if final else []),
                    "transcript": items[0][0]}]}

            def runner(command, **kwargs):
                _write_test_wav(command[-1], seconds=0.5)
                return mock.Mock(returncode=0, stderr="")

            report = self._run_gate_case(
                root, lines, gate, encode_fn=encode_to_output, audition_only=True,
                run_options={"ffmpeg_runner": runner})
            target = root / "out/sound/vo/L1.wav"
            entry = json.loads((root / "ledger.json").read_text())["unit"]["L1"]
            actual = hashlib.sha256(target.read_bytes()).hexdigest()
            self.assertEqual(report["completed_lines"], 1)
            self.assertTrue(entry["audition_only"])
            self.assertEqual(entry["output_sha256"], actual)
            self.assertFalse(entry["final_checks"]["passed"])
            self.assertEqual(entry["final_checks"]["verdict"], "fail")
            self.assertEqual(entry["final_checks"]["sha256"], actual)
            self.assertEqual(entry["final_checks"]["gate"]["path"], "L1.wav")
            self.assertEqual(entry["final_checks"]["output_rel_path"], "L1.wav")
            self.assertEqual(entry["final_checks"]["output_path"], str(target))
            self.assertIn("final similarity below minimum",
                          " ".join(entry["final_checks"]["problems"]))

    def test_audition_only_refuses_a_production_output_root(self):
        from run.generate_dub import run_dub
        with tempfile.TemporaryDirectory(dir=ROOT / "thirdparty/tmp") as outside:
            staging = ROOT / "bin/staging/audition-containment"
            ledger = ROOT / "bin/staging/audition-containment.json"
            with self.assertRaisesRegex(
                    ValueError, "preview writes require explicit preview and isolated"):
                run_dub(speakers=["unit"], audition_only=True, allow_unvalidated=True,
                        output_root=Path(outside), staging_root=staging,
                        ledger_path=ledger)
            self.assertFalse((Path(outside) / "sound").exists())

    def test_publication_failure_moves_prior_success_evidence_behind_previous_keys(self):
        import json
        with tempfile.TemporaryDirectory(dir=ROOT / "bin/staging") as directory:
            root = Path(directory)
            lines = self._gate_lines([("L1", "Ez itt rendben van")])
            old_checks = {
                "version": "final_publication/1", "sha256": "a" * 64,
                "passed": True, "verdict": "pass", "problems": [],
                "grade": {"passed": True, "verdict": "pass", "problems": [],
                          "measurements": {"readable": True}},
                "validator": {"passed": True, "problems": [],
                              "gate": {"path": "L1.wav", "passed": True},
                              "verifier": None}}
            ledger = {"unit": {"L1": {
                "line_hash": "0" * 64, "refs_hash": "0" * 64,
                "rvc_model_hash": None, "recipe_hash": "0" * 64,
                "output_sha256": "a" * 64, "final_checks": old_checks,
                "attempts": 0}}}
            (root / "ledger.json").write_text(json.dumps(ledger), encoding="utf-8")

            def broken_encoder(source, target, **kwargs):
                result = _mock_encode_target(target)
                result["final_checks"]["passed"] = "not-a-bool"
                return result

            report = self._run_gate_case(root, lines, self.fake_gate({}),
                                         encode_fn=broken_encoder)
            entry = json.loads((root / "ledger.json").read_text())["unit"]["L1"]
            self.assertEqual((report["completed_lines"], report["failed_lines"]), (0, 1))
            self.assertTrue(entry["rejected"])
            self.assertNotIn("output_sha256", entry)
            self.assertNotIn("final_checks", entry)
            self.assertEqual(entry["previous_output_sha256"], "a" * 64)
            self.assertEqual(entry["previous_final_checks"], old_checks)

    def test_timed_encode_never_uses_unverified_fallback(self):
        from run.generate_dub import encode_to_output
        with tempfile.TemporaryDirectory(dir=ROOT / "bin/staging") as tmp:
            root = Path(tmp)
            source, reference, target = (root / "source.wav", root / "reference.wav",
                                         root / "output.wav")
            source.write_bytes(b"invalid wav")
            reference.write_bytes(b"original")
            target.write_bytes(b"existing accepted audio")
            with self.assertRaisesRegex(ValueError, "timing_review_required"):
                encode_to_output(source, target, reference_audio_path=reference,
                                 target_seconds=1.0)
            self.assertEqual(target.read_bytes(), b"existing accepted audio")

    def test_run_passes_source_timing_only_for_production(self):
        from run.generate_dub import run_dub
        def attempt(*, preview):
            with tempfile.TemporaryDirectory(dir=ROOT / "bin/staging") as tmp:
                root = Path(tmp)
                lines = self._gate_lines([("L1", "Ez egy mondat")])
                lines[0]["seconds"] = 1.25
                _valid_model(root / "models", "unit")
                captured = []
                def batch(profile, specs, **kwargs):
                    source = root / "generated.wav"
                    source.write_bytes(b"wav")
                    return {"profile_hash": "profile", "items": [{"line_id": "L1",
                            "final_wav_path": str(source)}]}
                def encode(source, target, **kwargs):
                    captured.append(kwargs.get("target_seconds"))
                    return _mock_encode_target(target)
                options = dict(speakers=["unit"], output_root=root / "output",
                               staging_root=root / "staging",
                               ledger_path=root / "ledger.json",
                               model_store=root / "models", input_root=root / "input",
                               gate=self.fake_gate({}), skip_gpu_check=True,
                               use_rvc=True)
                decisions = root / "production.tsv"
                with mock.patch("run.generate_dub.load_speaker_lines", return_value=lines), \
                     mock.patch("mapping.reference_set.references_for",
                                return_value=(Reference("ref.wav", "ref"),)), \
                     mock.patch("pipeline.voice_synth.synthesize_speaker_batch", side_effect=batch), \
                     mock.patch("run.generate_dub.encode_to_output", side_effect=encode):
                    if preview:
                        report = run_dub(**options, audition_only=True,
                                         allow_unvalidated=True)
                    else:
                        planned = run_dub(**options, production_record=decisions,
                                          dry_run=True)["plans"][0]["pending_lines"][0]
                        _append_production(decisions, _production_row(
                            speaker="unit", line_id="L1",
                            line_hash=planned["line_hash"],
                            model_sha256=planned["rvc_model_hash"],
                            recipe_hash=planned["recipe_hash"]))
                        report = run_dub(**options, production_record=decisions)
                self.assertEqual(report["completed_lines"], 1)
                return captured
        self.assertEqual(attempt(preview=False), [1.25])
        self.assertEqual(attempt(preview=True), [None])

    def test_all_translation_corpora_and_spy_exceptions(self):
        from mapping.reference_set import PRODUCTION_SPEAKERS
        from run.generate_dub import load_speaker_lines
        counts = {speaker: len(load_speaker_lines(speaker)) for speaker in PRODUCTION_SPEAKERS}
        self.assertEqual(sum(counts.values()), 11933)
        self.assertNotIn("DEMOM-0235", {row["line_id"] for row in load_speaker_lines("demoman")})
        self.assertNotIn("ENGIN-0503", {row["line_id"] for row in load_speaker_lines("engineer")})
        spy = {row["line_id"]: row for row in load_speaker_lines("spy", apply_accents=True)}
        self.assertEqual(spy["SPY-0180"]["style"], "")
        self.assertEqual(spy["SPY-0448"]["style"], "")

    def test_accent_direction_is_on_by_default_and_can_be_switched_off(self):
        """Owner ruling 2026-10-26: the accent is part of the character."""
        from run.generate_dub import _build_parser, load_speaker_lines
        on = {row["line_id"]: row for row in load_speaker_lines("medic")}
        off = {row["line_id"]: row for row in load_speaker_lines("medic", apply_accents=False)}
        self.assertTrue(all(row["style"] == "" for row in off.values()))
        accented = [row for row in on.values() if row["style"]]
        self.assertEqual(len(accented), len(on))
        self.assertIn("German accent", accented[0]["style"])
        # a speaker the taxonomy deliberately excludes stays unaccented either way
        scout = {row["line_id"]: row for row in load_speaker_lines("scout")}
        self.assertTrue(all(row["style"] == "" for row in scout.values()))
        # the CLI default matches the function default, and --no-accents turns it off
        parser = _build_parser()
        self.assertTrue(parser.parse_args([]).apply_accents)
        self.assertFalse(parser.parse_args(["--no-accents"]).apply_accents)

    def test_speaker_plan_rvc_presence_and_blocked_reason(self):
        from run.generate_dub import plan_speaker
        with tempfile.TemporaryDirectory(dir=ROOT / "thirdparty/tmp") as directory:
            root = Path(directory)
            model_store = root / "models"
            for speaker in ("scout", "heavy", "medic", "spy"):
                model = model_store / speaker
                model.mkdir(parents=True)
                (model / "model.pth").write_bytes(speaker.encode())
                digest = hashlib.sha256(speaker.encode()).hexdigest()
                (model / "provenance.txt").write_text(json.dumps({
                    "model_hash": digest, "validation": {"passed": True, "model_hash": digest,
                    "gate": {"status": "PASS", "criteria_version": "textless-v2"}}}))
                with mock.patch("run.generate_dub.load_speaker_lines", return_value=[]), mock.patch(
                        "mapping.reference_set.references_for", return_value=()):
                    plan = plan_speaker(speaker, model_store=model_store, require_rvc=True)
                self.assertTrue(plan["rvc_ready"])
                self.assertIsNone(plan["blocked_reason"])
            (model_store / "missing").mkdir(parents=True)
            with mock.patch("run.generate_dub.load_speaker_lines", return_value=[]), mock.patch(
                    "mapping.reference_set.references_for", return_value=()):
                plan = plan_speaker("missing", model_store=model_store, require_rvc=True)
            self.assertFalse(plan["rvc_ready"])
            self.assertIn("missing trained RVC model", plan["blocked_reason"])

    def test_own_model_requires_verdict_or_hash_bound_owner_ear_acceptance(self):
        from run.generate_dub import plan_speaker
        from qa.signoff import COLUMNS
        with tempfile.TemporaryDirectory(dir=ROOT / "thirdparty/tmp") as directory:
            root = Path(directory)
            model = root / "pyro"
            model.mkdir()
            (model / "model.pth").write_bytes(b"unvalidated pyro")
            digest = hashlib.sha256(b"unvalidated pyro").hexdigest()
            (model / "provenance.txt").write_text(json.dumps({"model_hash": digest,
                                                              "validation": {}}))
            record = root / "signoff.tsv"
            def plan(**kwargs):
                with mock.patch("run.generate_dub.load_speaker_lines", return_value=[]), mock.patch(
                        "mapping.reference_set.references_for", return_value=()):
                    return plan_speaker("pyro", model_store=root, require_rvc=True,
                                        signoff_record=record, **kwargs)
            blocked = plan()
            self.assertFalse(blocked["rvc_ready"])
            self.assertFalse(blocked["preview_only"])
            self.assertIsNone(blocked["rvc_model_hash"])
            self.assertIn("missing validation verdict", blocked["blocked_reason"])
            preview = plan(allow_unvalidated=True)
            self.assertFalse(preview["rvc_ready"])
            self.assertTrue(preview["preview_only"])
            self.assertEqual(preview["rvc_model_hash"], digest)
            self.assertIn("not production-ready", preview["blocked_reason"])
            self.assertIn("missing validation verdict", preview["blocked_reason"])
            row = dict(date="2026-10-27", speaker="pyro", verdict="accept", basis="owner-ear",
                       model_sha256="0" * 64, page_sha256="a" * 64, seed="42", note="Approved")
            import csv
            with record.open("w", newline="") as handle:
                writer = csv.DictWriter(handle, fieldnames=COLUMNS, delimiter="\t", lineterminator="\n")
                writer.writeheader()
                writer.writerow(row)
            self.assertIn("missing validation verdict", plan()["blocked_reason"])
            row["model_sha256"] = digest
            with record.open("w", newline="") as handle:
                writer = csv.DictWriter(handle, fieldnames=COLUMNS, delimiter="\t", lineterminator="\n")
                writer.writeheader()
                writer.writerow(row)
            accepted = plan()
            self.assertTrue(accepted["rvc_ready"])
            self.assertFalse(accepted["preview_only"])
            self.assertEqual(accepted["rvc_model_hash"], digest)
            self.assertIsNone(accepted["blocked_reason"])
            self.assertIn("owner-ear acceptance signed 2026-10-27", accepted["acceptance_reason"])

    def test_unreadable_own_provenance_blocks_even_with_preview(self):
        from run.generate_dub import plan_speaker
        with tempfile.TemporaryDirectory(dir=ROOT / "thirdparty/tmp") as directory:
            model = Path(directory) / "pyro"
            model.mkdir()
            (model / "model.pth").write_bytes(b"model")
            (model / "provenance.txt").write_text("not json")
            with mock.patch("run.generate_dub.load_speaker_lines", return_value=[]), mock.patch(
                    "mapping.reference_set.references_for", return_value=()):
                for preview in (False, True):
                    with self.subTest(preview=preview):
                        plan = plan_speaker("pyro", model_store=directory, require_rvc=True,
                                            allow_unvalidated=preview)
                        self.assertFalse(plan["rvc_ready"])
                        self.assertFalse(plan["preview_only"])
                        self.assertIsNone(plan["rvc_model_hash"])
                        self.assertIn("unreadable provenance", plan["blocked_reason"])

    def test_preview_requires_every_foreign_line_model_to_have_proven_bytes(self):
        from run.generate_dub import plan_speaker
        with tempfile.TemporaryDirectory(dir=ROOT / "thirdparty/tmp") as directory:
            root = Path(directory)
            own = root / "models/scout"
            own.mkdir(parents=True)
            (own / "model.pth").write_bytes(b"scout")
            digest = hashlib.sha256(b"scout").hexdigest()
            (own / "provenance.txt").write_text(json.dumps({
                "model_hash": digest, "validation": {"passed": True, "model_hash": digest,
                "gate": {"status": "PASS", "criteria_version": "textless-v2"}}}))
            foreign = root / "models/heavy"
            foreign.mkdir()
            (foreign / "model.pth").write_bytes(b"heavy")
            foreign_digest = hashlib.sha256(b"heavy").hexdigest()
            (foreign / "provenance.txt").write_text(json.dumps({"model_hash": foreign_digest}))
            lines = self._gate_lines([("L1", "Ez itt rendben van")])
            lines[0]["voice_speaker"] = "heavy"
            def plan():
                with mock.patch("run.generate_dub.load_speaker_lines", return_value=lines), mock.patch(
                        "mapping.reference_set.references_for", return_value=()):
                    return plan_speaker("scout", model_store=root / "models", require_rvc=True,
                                        allow_unvalidated=True)
            preview = plan()
            self.assertTrue(preview["preview_only"])
            self.assertTrue(preview["rvc_ready"])
            self.assertEqual(preview["pending_lines"][0]["rvc_model_hash"], foreign_digest)
            (foreign / "provenance.txt").write_text(json.dumps({"model_hash": "0" * 64}))
            blocked = plan()
            self.assertFalse(blocked["preview_only"])
            self.assertIn("heavy", blocked["blocked_reason"])

    def test_run_dub_only_renders_unvalidated_model_with_explicit_preview(self):
        from run.generate_dub import run_dub
        with tempfile.TemporaryDirectory(dir=ROOT / "bin/staging") as directory:
            root = Path(directory)
            model = root / "models/pyro"
            model.mkdir(parents=True)
            (model / "model.pth").write_bytes(b"pyro preview")
            digest = hashlib.sha256(b"pyro preview").hexdigest()
            (model / "provenance.txt").write_text(json.dumps({"model_hash": digest}))
            lines = self._gate_lines([("P1", "Ez itt rendben van")])
            seen = []
            def batch(profile, specs, **kwargs):
                seen.append(profile.rvc_model_dir)
                take = root / "take.wav"
                take.write_bytes(b"wav")
                return {"profile_hash": "profile", "items": [
                    {"line_id": specs[0].line_id, "final_wav_path": str(take)}]}
            def encode(source, target, **kwargs):
                return _mock_encode_target(target)
            options = dict(speakers=["pyro"], model_store=root / "models",
                           output_root=root / "out", staging_root=root / "staging",
                           input_root=root / "input", ledger_path=root / "ledger.json",
                           use_rvc=True, skip_gpu_check=True, gate=self.fake_gate({}))
            with mock.patch("run.generate_dub.load_speaker_lines", return_value=lines), mock.patch(
                    "mapping.reference_set.references_for", return_value=()), mock.patch(
                    "pipeline.voice_synth.synthesize_speaker_batch", side_effect=batch), mock.patch(
                    "mapping.variant_profiles.apply_variant_dsp", side_effect=lambda source, *args: source), mock.patch(
                    "run.generate_dub.encode_to_output", side_effect=encode):
                with self.assertRaisesRegex(RuntimeError, "blocked speakers"):
                    run_dub(**options)
                self.assertFalse(seen)
                report = run_dub(**options, allow_unvalidated=True)
            self.assertEqual(seen, [model])
            self.assertEqual(report["completed_lines"], 1)
            self.assertTrue(report["plans"][0]["preview_only"])
            self.assertFalse(report["plans"][0]["rvc_ready"])
            with mock.patch("run.generate_dub.load_speaker_lines", return_value=lines), mock.patch(
                    "mapping.reference_set.references_for", return_value=()):
                plain = run_dub(**{**options, "use_rvc": False},
                                allow_unvalidated=True, dry_run=True)
            self.assertFalse(plain["plans"][0]["preview_only"])

    def test_preview_resumes_proven_take_without_granting_production_acceptance(self):
        from run.generate_dub import plan_speaker
        with tempfile.TemporaryDirectory(dir=ROOT / "thirdparty/tmp") as directory:
            root = Path(directory)
            store, dataset, candidate, record = self._candidate_fixture(root)
            take = root / "out/sound/vo/a.wav"
            take.parent.mkdir(parents=True)
            take.write_bytes(b"preview take")
            row = {"line_id": "P1", "rel_path": "a.wav", "line_hash": "line",
                   "voice_speaker": "pyro", "variant": "base"}
            entry = {"line_hash": "line", "refs_hash": hashlib.sha256(b"[]").hexdigest(),
                     "rvc_model_hash": record["model_hash"],
                     "output_sha256": hashlib.sha256(b"preview take").hexdigest()}
            options = dict(output_root=root / "out", model_store=store, require_rvc=True,
                           candidate_dataset_root=dataset, ledger={"pyro": {"P1": entry}},
                           signoff_record=root / "no-signoff.tsv")
            with mock.patch("run.generate_dub.load_speaker_lines", return_value=[row]), \
                    mock.patch("mapping.reference_set.references_for", return_value=()):
                fresh = plan_speaker("pyro", allow_unvalidated=True,
                                     candidate_models={"pyro": candidate},
                                     **{**options, "ledger": {}})
                entry["recipe_hash"] = fresh["pending_lines"][0]["recipe_hash"]
                preview = plan_speaker("pyro", allow_unvalidated=True,
                                       candidate_models={"pyro": candidate}, **options)
                self.assertEqual(preview["completed_lines"], 1)
                self.assertEqual(preview["pending_lines"], [])
                self.assertTrue(preview["preview_only"])
                self.assertFalse(preview["rvc_ready"])
                production = plan_speaker("pyro", **options)
                self.assertEqual(production["completed_lines"], 0)
                self.assertIsNotNone(production["blocked_reason"])
                take.write_bytes(b"replaced bytes")
                changed = plan_speaker("pyro", allow_unvalidated=True,
                                       candidate_models={"pyro": candidate}, **options)
                self.assertEqual(changed["completed_lines"], 0)
                self.assertEqual(len(changed["pending_lines"]), 1)

    def test_donor_veto_blocks_exact_donor_bytes_but_not_new_or_own_model(self):
        from run.generate_dub import plan_speaker
        from qa.signoff import COLUMNS
        import csv
        with tempfile.TemporaryDirectory(dir=ROOT / "thirdparty/tmp") as directory:
            root = Path(directory)
            donor = root / "models/scout"
            donor.mkdir(parents=True)
            record = root / "signoff.tsv"
            def promote(data):
                (donor / "model.pth").write_bytes(data)
                digest = hashlib.sha256(data).hexdigest()
                (donor / "provenance.txt").write_text(json.dumps({
                    "model_hash": digest, "validation": {"passed": True, "model_hash": digest,
                    "gate": {"status": "PASS", "criteria_version": "textless-v2"}}}))
                return digest
            digest = promote(b"rejected donor")
            with record.open("w", newline="") as handle:
                writer = csv.DictWriter(handle, fieldnames=COLUMNS, delimiter="\t", lineterminator="\n")
                writer.writeheader()
                writer.writerow(dict(date="2026-10-27", speaker="bot_worker", verdict="reject",
                                     basis="owner-ear-veto-donor", model_sha256=digest,
                                     page_sha256="a" * 64, seed="42", note="Rejected by owner"))
            def plan():
                with mock.patch("run.generate_dub.load_speaker_lines", return_value=[]), mock.patch(
                        "mapping.reference_set.references_for", return_value=()):
                    return plan_speaker("bot_worker", model_store=root / "models", require_rvc=True,
                                        allow_unvalidated=True, signoff_record=record)
            vetoed = plan()
            self.assertFalse(vetoed["preview_only"])
            self.assertFalse(vetoed["rvc_ready"])
            self.assertIn("veto", vetoed["blocked_reason"])
            new_digest = promote(b"new donor")
            self.assertEqual(plan()["rvc_model_hash"], new_digest)
            self.assertTrue(plan()["rvc_ready"])
            own = root / "models/bot_worker"
            own.mkdir()
            (own / "model.pth").write_bytes(b"own passed")
            own_digest = hashlib.sha256(b"own passed").hexdigest()
            (own / "provenance.txt").write_text(json.dumps({
                "model_hash": own_digest, "validation": {"passed": True, "model_hash": own_digest,
                "gate": {"status": "PASS", "criteria_version": "textless-v2"}}}))
            self.assertTrue(plan()["rvc_ready"])
            self.assertIsNone(plan()["voice_donor"])

    def test_owner_ear_acceptance_cannot_approve_an_unvalidated_donor(self):
        from run.generate_dub import plan_speaker
        from qa.signoff import COLUMNS
        import csv
        with tempfile.TemporaryDirectory(dir=ROOT / "thirdparty/tmp") as directory:
            root = Path(directory)
            donor = root / "scout"
            donor.mkdir()
            (donor / "model.pth").write_bytes(b"unvalidated donor")
            digest = hashlib.sha256(b"unvalidated donor").hexdigest()
            (donor / "provenance.txt").write_text(json.dumps({"model_hash": digest}))
            record = root / "signoff.tsv"
            with record.open("w", newline="") as handle:
                writer = csv.DictWriter(handle, fieldnames=COLUMNS, delimiter="\t", lineterminator="\n")
                writer.writeheader()
                writer.writerow(dict(date="2026-10-27", speaker="scout", verdict="accept",
                                     basis="owner-ear", model_sha256=digest, page_sha256="a" * 64,
                                     seed="42", note="not a gate PASS"))
            with mock.patch("run.generate_dub.load_speaker_lines", return_value=[]), mock.patch(
                    "mapping.reference_set.references_for", return_value=()):
                plan = plan_speaker("bot_worker", model_store=root, require_rvc=True,
                                    allow_unvalidated=True, signoff_record=record)
            self.assertFalse(plan["rvc_ready"])
            self.assertFalse(plan["preview_only"])
            self.assertIsNone(plan["rvc_model_hash"])

    def test_bot_worker_plan_uses_donor_hash_and_keeps_robot_voice(self):
        from run.generate_dub import plan_speaker
        with tempfile.TemporaryDirectory(dir=ROOT / "bin/staging") as directory:
            root = Path(directory)
            donor = root / "models/scout"
            donor.mkdir(parents=True)
            (donor / "model.pth").write_bytes(b"donor model")
            donor_digest = hashlib.sha256(b"donor model").hexdigest()
            # A donor is lent to production, so its own record has to prove it passed.
            (donor / "provenance.txt").write_text(json.dumps({
                "model_hash": donor_digest,
                "validation": {"passed": True, "model_hash": donor_digest,
                "gate": {"status": "PASS", "criteria_version": "textless-v2"}}}))
            # The historical, unaccepted Bot Worker bundle must not win by presence.
            own = root / "models/bot_worker"
            own.mkdir()
            (own / "model.pth").write_bytes(b"unaccepted model")
            (own / "provenance.txt").write_text("{}")
            lines = [{"line_id": "BOTWO-0001", "rel_path": "bot_worker/test.wav",
                      "line_hash": "line"}]
            with mock.patch("run.generate_dub.load_speaker_lines", return_value=lines), mock.patch(
                    "mapping.reference_set.references_for", return_value=()):
                plan = plan_speaker("bot_worker", model_store=root / "models", require_rvc=True)
            expected = hashlib.sha256(b"donor model").hexdigest()
            self.assertTrue(plan["rvc_ready"])
            self.assertIsNone(plan["blocked_reason"])
            self.assertEqual(plan["rvc_model_hash"], expected)
            self.assertEqual(plan.get("voice_donor"), "scout")
            row, = plan["pending_lines"]
            self.assertEqual(row["rvc_model_hash"], expected)
            self.assertEqual(row["voice_donor"], "scout")
            self.assertEqual(row["rvc_model_dir"], donor)
            self.assertEqual((row["voice_speaker"], row["variant"]),
                             ("bot_worker", "mvm_normal"))

    def test_normal_speaker_keeps_own_model_without_donor(self):
        from run.generate_dub import plan_speaker
        with tempfile.TemporaryDirectory(dir=ROOT / "bin/staging") as directory:
            root = Path(directory)
            model = root / "scout"
            model.mkdir()
            (model / "model.pth").write_bytes(b"own model")
            digest = hashlib.sha256(b"own model").hexdigest()
            (model / "provenance.txt").write_text(json.dumps({
                "model_hash": digest, "validation": {"passed": True, "model_hash": digest,
                "gate": {"status": "PASS", "criteria_version": "textless-v2"}}}))
            with mock.patch("run.generate_dub.load_speaker_lines", return_value=[]), mock.patch(
                    "mapping.reference_set.references_for", return_value=()):
                plan = plan_speaker("scout", model_store=root, require_rvc=True)
            self.assertIn("voice_donor", plan)
            self.assertIsNone(plan.get("voice_donor"))
            self.assertEqual(plan["rvc_model_hash"], hashlib.sha256(b"own model").hexdigest())
            self.assertIsNone(plan["blocked_reason"])

    def test_accepted_own_bot_worker_model_takes_precedence_over_donor(self):
        import json
        from run.generate_dub import plan_speaker
        with tempfile.TemporaryDirectory(dir=ROOT / "bin/staging") as directory:
            root = Path(directory)
            own = root / "bot_worker"
            own.mkdir()
            (own / "model.pth").write_bytes(b"accepted model")
            digest = hashlib.sha256(b"accepted model").hexdigest()
            (own / "provenance.txt").write_text(json.dumps({
                "model_hash": digest, "validation": {"passed": True, "model_hash": digest,
                "gate": {"status": "PASS", "criteria_version": "textless-v2"}}}))
            with mock.patch("run.generate_dub.load_speaker_lines", return_value=[]), mock.patch(
                    "mapping.reference_set.references_for", return_value=()):
                plan = plan_speaker("bot_worker", model_store=root, require_rvc=True)
            self.assertIn("voice_donor", plan)
            self.assertIsNone(plan.get("voice_donor"))
            self.assertEqual(plan["rvc_model_hash"], digest)
            self.assertTrue(plan["rvc_ready"])
            self.assertIsNone(plan["blocked_reason"])

    def test_missing_or_incomplete_donor_model_blocks_and_names_donor(self):
        from run.generate_dub import plan_speaker
        with tempfile.TemporaryDirectory(dir=ROOT / "bin/staging") as directory:
            root = Path(directory)
            donor = root / "scout"
            donor.mkdir()
            for present in (None, "model.pth", "provenance.txt"):
                with self.subTest(present=present):
                    if present:
                        (donor / present).write_text("incomplete")
                    with mock.patch("run.generate_dub.load_speaker_lines", return_value=[]), mock.patch(
                            "mapping.reference_set.references_for", return_value=()):
                        plan = plan_speaker("bot_worker", model_store=root, require_rvc=True)
                    self.assertFalse(plan["rvc_ready"])
                    self.assertIsNone(plan["rvc_model_hash"])
                    self.assertEqual(plan.get("voice_donor"), "scout")
                    self.assertIn("scout", plan["blocked_reason"])
                    if present:
                        (donor / present).unlink()

    def test_unvalidated_donor_model_blocks_instead_of_being_lent(self):
        """A donor bundle that merely exists must not become a production voice."""
        from run.generate_dub import plan_speaker
        with tempfile.TemporaryDirectory(dir=ROOT / "bin/staging") as directory:
            root = Path(directory)
            donor = root / "scout"
            donor.mkdir()
            (donor / "model.pth").write_bytes(b"donor model")
            digest = hashlib.sha256(b"donor model").hexdigest()
            records = {
                "no validation": {"model_hash": digest},
                "never passed": {"model_hash": digest,
                                 "validation": {"passed": False, "model_hash": digest}},
                "verdict for other bytes": {"model_hash": digest,
                                            "validation": {"passed": True,
                                                           "model_hash": "0" * 64}},
            }
            for label, record in records.items():
                with self.subTest(label=label):
                    (donor / "provenance.txt").write_text(json.dumps(record))
                    with mock.patch("run.generate_dub.load_speaker_lines", return_value=[]), mock.patch(
                            "mapping.reference_set.references_for", return_value=()):
                        plan = plan_speaker("bot_worker", model_store=root, require_rvc=True)
                    self.assertFalse(plan["rvc_ready"])
                    self.assertIsNone(plan["rvc_model_hash"])
                    self.assertEqual(plan.get("voice_donor"), "scout")
                    self.assertIn("scout", plan["blocked_reason"])

    def test_unknown_donor_fails_closed(self):
        from run.generate_dub import plan_speaker
        with tempfile.TemporaryDirectory(dir=ROOT / "bin/staging") as directory, mock.patch(
                "mapping.reference_set.VOICE_DONORS", {"bot_worker": "not_a_speaker"}, create=True), mock.patch(
                "run.generate_dub.load_speaker_lines", return_value=[]), mock.patch(
                "mapping.reference_set.references_for", return_value=()):
            with self.assertRaisesRegex(ValueError, "not_a_speaker"):
                plan_speaker("bot_worker", model_store=directory, require_rvc=True)

    def test_missing_donor_target_fails_closed(self):
        from mapping.reference_set import voice_donor_for
        with mock.patch.dict("mapping.reference_set.VOICE_DONORS", {"bot_worker": None}):
            with self.assertRaisesRegex(ValueError, "bot_worker"):
                voice_donor_for("bot_worker")

    def test_bot_worker_donor_model_reaches_synthesis_and_ledger(self):
        import json
        from run.generate_dub import run_dub
        lines = self._gate_lines([("BOTWO-0001", "Ez itt rendben van")])
        with tempfile.TemporaryDirectory(dir=ROOT / "bin/staging") as directory:
            root = Path(directory)
            donor = root / "models/scout"
            donor.mkdir(parents=True)
            (donor / "model.pth").write_bytes(b"donor model")
            donor_digest = hashlib.sha256(b"donor model").hexdigest()
            (donor / "provenance.txt").write_text(json.dumps({
                "model_hash": donor_digest,
                "validation": {"passed": True, "model_hash": donor_digest,
                "gate": {"status": "PASS", "criteria_version": "textless-v2"}}}))
            profiles, dsp_calls = [], []
            def batch(profile, specs, **kwargs):
                profiles.append(profile)
                take = root / "take.wav"
                take.write_bytes(b"wav")
                return {"profile_hash": "profile", "items": [
                    {"line_id": specs[0].line_id, "final_wav_path": str(take)}]}
            def dsp(source, target, variant):
                dsp_calls.append(variant)
                return source
            def encode(source, target, **kwargs):
                return _mock_encode_target(target)
            with mock.patch("run.generate_dub.load_speaker_lines", return_value=lines), mock.patch(
                    "mapping.reference_set.references_for", return_value=()), mock.patch(
                    "pipeline.voice_synth.synthesize_speaker_batch", side_effect=batch), mock.patch(
                    "mapping.variant_profiles.apply_variant_dsp", side_effect=dsp), mock.patch(
                    "run.generate_dub.encode_to_output", side_effect=encode):
                report = run_dub(speakers=["bot_worker"], model_store=root / "models",
                                 output_root=root / "out", staging_root=root / "staging",
                                 input_root=root / "input", ledger_path=root / "ledger.json",
                                 use_rvc=True, skip_gpu_check=True, gate=self.fake_gate({}),
                                 allow_unvalidated=True)
            self.assertEqual(report["completed_lines"], 1)
            profile, = profiles
            self.assertEqual((profile.speaker_id, profile.rvc_model_dir), ("bot_worker", donor))
            self.assertEqual(dsp_calls, ["mvm_normal"])
            entry = json.loads((root / "ledger.json").read_text())["bot_worker"]["BOTWO-0001"]
            self.assertEqual((entry["voice_speaker"], entry["voice_donor"]), ("bot_worker", "scout"))
            self.assertEqual(entry["rvc_model_hash"], hashlib.sha256(b"donor model").hexdigest())

    def test_incremental_resume_and_changed_translation(self):
        from run.generate_dub import run_dub
        with tempfile.TemporaryDirectory(dir=ROOT / "bin/staging") as directory:
            root = Path(directory)
            model_store = root / "models" / "unit"
            model_store.mkdir(parents=True)
            (model_store / "model.pth").touch()
            (model_store / "provenance.txt").write_text("trained", encoding="utf-8")
            lines = [{"line_id": "L1", "rel_path": "a.wav", "hungarian": "Szia", "tags": "",
                      "style": "", "seconds": 1.0, "target_output_path": "sound/vo/a.wav",
                      "line_hash": hashlib.sha256(b"first").hexdigest()}]
            calls = []
            def batch(profile, pending, **kwargs):
                calls.extend(row.line_id for row in pending)
                output = Path(kwargs["staging_dir"]) / "drama3" / "L1.wav"
                output.parent.mkdir(parents=True, exist_ok=True)
                output.write_bytes(b"wav")
                return {"profile_hash": "profile", "items": [{"line_id": "L1", "final_wav_path": str(output)}]}
            def encode(source, target, **kwargs):
                return _mock_encode_target(target)
            with mock.patch("run.generate_dub.load_speaker_lines", side_effect=lambda *a, **k: lines), mock.patch(
                    "mapping.reference_set.references_for", return_value=(Reference("ref.wav", "ref"),)), mock.patch(
                    "pipeline.voice_synth.synthesize_speaker_batch", side_effect=batch), mock.patch(
                    "run.generate_dub.encode_to_output", side_effect=encode):
                first = run_dub(speakers=["unit"], output_root=root / "out", staging_root=root / "staging",
                                ledger_path=root / "ledger.json", model_store=root / "models",
                                skip_gpu_check=True, gate=self.fake_gate({}),
                                allow_unvalidated=True)
                second = run_dub(speakers=["unit"], output_root=root / "out", staging_root=root / "staging",
                                 ledger_path=root / "ledger.json", model_store=root / "models",
                                 skip_gpu_check=True, gate=self.fake_gate({}),
                                 allow_unvalidated=True)
                lines[0] = {**lines[0], "line_hash": hashlib.sha256(b"changed").hexdigest()}
                third = run_dub(speakers=["unit"], output_root=root / "out", staging_root=root / "staging",
                                ledger_path=root / "ledger.json", model_store=root / "models",
                                skip_gpu_check=True, gate=self.fake_gate({}),
                                allow_unvalidated=True)
            self.assertEqual(first["pending_lines"], 1)
            self.assertEqual(second["pending_lines"], 0)
            self.assertEqual(third["pending_lines"], 1)
            self.assertEqual(calls, ["L1", "L1"])

    def test_batch_failure_is_logged_and_later_batches_still_run(self):
        from run.generate_dub import run_dub
        with tempfile.TemporaryDirectory(dir=ROOT / "bin/staging") as directory:
            root = Path(directory)
            model_store = root / "models" / "unit"
            model_store.mkdir(parents=True)
            (model_store / "model.pth").touch()
            (model_store / "provenance.txt").write_text("trained", encoding="utf-8")
            lines = [{"line_id": f"L{n}", "rel_path": f"a{n}.wav", "hungarian": "Szia",
                      "tags": "", "style": "", "seconds": 1.0,
                      "target_output_path": f"sound/vo/a{n}.wav",
                      "line_hash": hashlib.sha256(str(n).encode()).hexdigest()} for n in (1, 2)]
            seen = []
            def batch(profile, pending, **kwargs):
                line_id = pending[0].line_id
                seen.append(line_id)
                if line_id == "L1":
                    raise subprocess.CalledProcessError(1, ["fake"], stderr="cuda out of memory")
                output = Path(kwargs["staging_dir"]) / "drama3" / f"{line_id}.wav"
                output.parent.mkdir(parents=True, exist_ok=True)
                output.write_bytes(b"wav")
                return {"profile_hash": "profile",
                        "items": [{"line_id": row.line_id, "final_wav_path": str(output)}
                                  for row in pending]}
            def encode(source, target, **kwargs):
                return _mock_encode_target(target)
            with mock.patch("run.generate_dub.load_speaker_lines", side_effect=lambda *a, **k: lines), mock.patch(
                    "mapping.reference_set.references_for", return_value=(Reference("ref.wav", "ref"),)), mock.patch(
                    "pipeline.voice_synth.synthesize_speaker_batch", side_effect=batch), mock.patch(
                    "run.generate_dub.encode_to_output", side_effect=encode):
                report = run_dub(speakers=["unit"], output_root=root / "out",
                                 staging_root=root / "staging",
                                 ledger_path=root / "ledger.json", model_store=root / "models",
                                 skip_gpu_check=True, batch_size=2, gate=self.fake_gate({}),
                     allow_unvalidated=True)
            self.assertEqual(seen, ["L1", "L1", "L2"])
            self.assertEqual(report["failed_lines"], 1)
            self.assertEqual(report["completed_lines"], 1)
            self.assertEqual(report["failed_batches"][0]["speaker"], "unit")
            self.assertIn("cuda out of memory", report["failed_batches"][0]["stderr_tail"])
            self.assertTrue((root / "out" / "sound/vo/a2.wav").is_file())

    def test_generation_limit_failure_persists_attempts_and_advances_resume_seed(self):
        from run.generate_dub import run_dub
        with tempfile.TemporaryDirectory(dir=ROOT / "bin/staging") as directory:
            root = Path(directory)
            rows = [{"line_id": "L1", "rel_path": "line.wav", "hungarian": "Szia!",
                     "tags": "", "style": "", "seconds": 1., "line_hash": "fixed"}]
            seeds = []
            def incomplete(profile, lines, **kwargs):
                seed = lines[0].sampling.seed
                seeds.append(seed)
                error = ValueError("incomplete Drama 3 generation after retries")
                error.attempt_history = {"L1": [
                    {"attempt": 0, "seed": seed, "reached_limit": True,
                     "status": "generation_limit_reached"},
                    {"attempt": 1, "seed": seed + 1000, "reached_limit": True,
                     "status": "generation_limit_reached"}]}
                raise error
            options = dict(speakers=["unit"], output_root=root / "out",
                           staging_root=root / "staging", ledger_path=root / "ledger.json",
                           model_store=root / "models", skip_gpu_check=True,
                           allow_unvalidated=True)
            with mock.patch("run.generate_dub.load_speaker_lines", return_value=rows), \
                 mock.patch("mapping.reference_set.references_for", return_value=()), \
                 mock.patch("pipeline.voice_synth.synthesize_speaker_batch", side_effect=incomplete):
                first = run_dub(**options)
                self.assertEqual(first["completed_lines"], 0)
                self.assertTrue((root / "ledger.json").is_file(), "failed attempts must survive restart")
                rejected = json.loads((root / "ledger.json").read_text())["unit"]["L1"]
                self.assertTrue(rejected["rejected"])
                self.assertEqual([event["seed"] for event in rejected["generation_attempts"]], [42, 1042])
                run_dub(**options)
            self.assertEqual(seeds, [42, 43])
            self.assertFalse((root / "out/sound/vo/line.wav").exists())

    def test_line_ids_select_explicit_lines_in_the_requested_order(self):
        from run.generate_dub import run_dub
        lines = [{"line_id": f"L{n}", "rel_path": f"a{n}.wav", "hungarian": "Szia",
                  "tags": "", "style": "", "seconds": 1.0, "english": "hi",
                  "line_hash": hashlib.sha256(str(n).encode()).hexdigest()} for n in (1, 2, 3, 4)]
        with tempfile.TemporaryDirectory(dir=ROOT / "bin/staging") as directory:
            root = Path(directory)
            with mock.patch("run.generate_dub.load_speaker_lines", side_effect=lambda *a, **k: lines), \
                    mock.patch("mapping.reference_set.references_for", return_value=()):
                report = run_dub(speakers=["unit"], output_root=root / "out",
                                 ledger_path=root / "ledger.json", model_store=root / "models",
                                 line_ids={"unit": ["L3", "L1"]}, dry_run=True)
        self.assertEqual([row["line_id"] for row in report["plans"][0]["pending_lines"]],
                         ["L3", "L1"])
        self.assertEqual(report["pending_lines"], 2)

    def test_unknown_line_id_fails_closed_instead_of_silently_dropping_it(self):
        from run.generate_dub import run_dub
        lines = [{"line_id": "L1", "rel_path": "a1.wav", "hungarian": "Szia",
                  "tags": "", "style": "", "seconds": 1.0, "english": "hi",
                  "line_hash": hashlib.sha256(b"1").hexdigest()}]
        with tempfile.TemporaryDirectory(dir=ROOT / "bin/staging") as directory:
            root = Path(directory)
            with mock.patch("run.generate_dub.load_speaker_lines", side_effect=lambda *a, **k: lines), \
                    mock.patch("mapping.reference_set.references_for", return_value=()):
                with self.assertRaises(ValueError) as raised:
                    run_dub(speakers=["unit"], output_root=root / "out",
                            ledger_path=root / "ledger.json", model_store=root / "models",
                            line_ids={"unit": ["L1", "MISSING"]}, dry_run=True)
        self.assertIn("MISSING", str(raised.exception))

    def test_default_plan_calls_target_exclusion_per_line(self):
        from run.generate_dub import plan_speaker
        base_refs = (Reference("ref.wav", "English"),)
        safe_refs = (Reference("safe.wav", "English"),)
        rows = [{"line_id": "A1", "rel_path": "scout_a.mp3", "line_hash": "1"},
                {"line_id": "A2", "rel_path": "scout_b.mp3", "line_hash": "2"}]
        with tempfile.TemporaryDirectory() as directory, \
                mock.patch("run.generate_dub.load_speaker_lines", return_value=rows), \
                mock.patch("mapping.reference_set.references_for", return_value=base_refs), \
                mock.patch("mapping.reference_set.exclude_target_references",
                           return_value=safe_refs) as exclude, \
                mock.patch.dict("sys.modules", {"mapping.variant_profiles": mock.Mock(
                    resolve_line_dsp_variant=lambda *a, **kw: "base")}):
            plan = plan_speaker("scout", model_store=Path(directory) / "models",
                                require_rvc=False)
        self.assertEqual([row["references"] for row in plan["pending_lines"]],
                         [safe_refs, safe_refs])
        self.assertEqual([call.kwargs["target_path"] for call in exclude.call_args_list],
                         ["scout_a.mp3", "scout_b.mp3"])

    def test_identity_verifier_uses_target_independent_positive_references(self):
        from run.generate_dub import _verifier_identity_gate
        from mapping import reference_set
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory) / "input"
            base = root / "sound" / "vo"
            base.mkdir(parents=True)
            rows = []
            for index in range(5):
                name = f"scout_{index}.mp3"
                (base / name).write_bytes(f"distinct-{index}".encode())
                rows.append({"id": name, "speaker": "scout", "verdict": "translate",
                             "english": f"This is a voice reference {index}",
                             "seconds": "3.0", "source": "sound_script"})
            primary = (Reference(str(base / "scout_0.mp3"), "first"),
                       Reference(str(base / "scout_1.mp3"), "second"))
            with mock.patch.object(reference_set, "_catalogue", return_value=tuple(rows)), \
                    mock.patch.object(reference_set, "_evaluation_ids", return_value=frozenset()), \
                    mock.patch.object(reference_set, "_source_aliases", return_value={}), \
                    mock.patch("mapping.reference_set.PRODUCTION_SPEAKERS", ("scout",)), \
                    mock.patch("mapping.reference_set.references_for", return_value=primary), \
                    mock.patch("qa.verifier.verify_take", return_value={"passed": True}) as verify:
                gate = _verifier_identity_gate(mode="high_precision", input_root=root,
                                               ref_count=2)
                gate({"voice_speaker": "scout", "rel_path": "scout_0.mp3",
                      "english": "English", "hungarian": "Magyar", "variant": "base"},
                     "take.wav")
            positive = verify.call_args.kwargs["speaker_references"]
            self.assertEqual(len(positive), 2)
            self.assertNotIn(str(base / "scout_0.mp3"), positive)

    def test_reference_fingerprint_changes_when_audio_bytes_change_in_place(self):
        from run.generate_dub import _refs_hash
        with tempfile.TemporaryDirectory(dir=ROOT / "thirdparty/tmp") as directory:
            source = Path(directory) / "reference.mp3"
            source.write_bytes(b"voice A")
            reference = (Reference(str(source), "Original words"),)
            before = _refs_hash(reference)
            self.assertEqual(before, _refs_hash(reference))
            source.write_bytes(b"voice B")  # same path, size and transcript
            self.assertNotEqual(before, _refs_hash(reference))
            self.assertNotEqual(before, _refs_hash((Reference(str(source), "Changed words"),)))

    def test_resume_invalidates_take_after_reference_bytes_change(self):
        from run.generate_dub import plan_speaker
        with tempfile.TemporaryDirectory(dir=ROOT / "thirdparty/tmp") as directory:
            root = Path(directory)
            source = root / "input/sound/vo/reference.mp3"
            source.parent.mkdir(parents=True)
            source.write_bytes(b"first voice")
            (source.parent / "a.wav").write_bytes(b"original English")
            target = root / "output/sound/vo/a.wav"
            target.parent.mkdir(parents=True)
            target.write_bytes(b"existing take")
            rows = [{"line_id": "L1", "rel_path": "a.wav", "line_hash": "fixed",
                     "voice_speaker": "unit", "variant": "base"}]
            refs = (Reference(str(source), "Original words"),)
            options = dict(output_root=root / "output", input_root=root / "input",
                           model_store=root / "models", require_rvc=False)
            with mock.patch("run.generate_dub.load_speaker_lines", return_value=rows), \
                    mock.patch("mapping.reference_set.references_for", return_value=refs):
                fresh = plan_speaker("unit", **options)
                self.assertEqual(len(fresh["pending_lines"]), 1)
                recorded = fresh["pending_lines"][0]
                ledger = {"unit": {"L1": {
                    "line_hash": "fixed", "refs_hash": recorded["refs_hash"],
                    "recipe_hash": recorded["recipe_hash"], "rvc_model_hash": None,
                    "output_sha256": hashlib.sha256(b"existing take").hexdigest()}}}
                reusable = plan_speaker("unit", ledger=ledger, **options)
                self.assertEqual(reusable["completed_lines"], 1)
                # Legacy takes without effective recipe metadata are not reusable.
                legacy = {"unit": {"L1": {key: value for key, value in ledger["unit"]["L1"].items()
                                          if key != "recipe_hash"}}}
                self.assertEqual(plan_speaker("unit", ledger=legacy, **options)["completed_lines"], 0)
                self.assertEqual(plan_speaker("unit", ledger=ledger, seed=43, **options)["completed_lines"], 0)
                self.assertEqual(plan_speaker("unit", ledger=ledger, cpu_expert_layers=12,
                                              **options)["completed_lines"], 0)
                source.write_bytes(b"other voice")  # equal byte length; no path/text change
                changed = plan_speaker("unit", ledger=ledger, **options)
                self.assertEqual(changed["completed_lines"], 0)
                self.assertEqual([row["line_id"] for row in changed["pending_lines"]], ["L1"])
                self.assertNotEqual(recorded["refs_hash"], changed["pending_lines"][0]["refs_hash"])

    def test_recipe_rejects_changed_english_source_bytes_without_ref_changes(self):
        """A changed original changes mastering/DSP context despite fixed HU+refs."""
        from run.generate_dub import plan_speaker
        with tempfile.TemporaryDirectory(dir=ROOT / "thirdparty/tmp") as directory:
            root = Path(directory)
            original = root / "input/sound/vo/same.wav"
            original.parent.mkdir(parents=True)
            original.write_bytes(b"English-A")
            reference = root / "input/sound/vo/reference.mp3"
            reference.write_bytes(b"independent reference")
            output = root / "out/sound/vo/same.wav"
            output.parent.mkdir(parents=True)
            output.write_bytes(b"Hungarian output")
            rows = [{"line_id": "L1", "rel_path": "same.wav", "line_hash": "unchanged",
                     "voice_speaker": "unit", "variant": "mvm_normal", "seconds": 1.0}]
            options = dict(output_root=root / "out", input_root=root / "input",
                           model_store=root / "models", require_rvc=False)
            refs = (Reference(str(reference), "Other English"),)
            with mock.patch("run.generate_dub.load_speaker_lines", return_value=rows), \
                 mock.patch("mapping.reference_set.references_for", return_value=refs):
                initial = plan_speaker("unit", **options)["pending_lines"][0]
                ledger = {"unit": {"L1": {
                    "line_hash": "unchanged", "refs_hash": initial["refs_hash"],
                    "recipe_hash": initial["recipe_hash"], "rvc_model_hash": None,
                    "output_sha256": hashlib.sha256(b"Hungarian output").hexdigest()}}}
                self.assertEqual(plan_speaker("unit", ledger=ledger, **options)["completed_lines"], 1)
                original.write_bytes(b"English-B")  # same path and byte length
                changed = plan_speaker("unit", ledger=ledger, **options)
                self.assertEqual(changed["completed_lines"], 0)
                self.assertEqual(changed["pending_lines"][0]["refs_hash"], initial["refs_hash"])
                self.assertNotEqual(changed["pending_lines"][0]["recipe_hash"], initial["recipe_hash"])
                self.assertNotEqual(changed["pending_lines"][0]["source_sha256"], initial["source_sha256"])

    def test_external_tool_fingerprint_tracks_native_files_and_ffmpeg_bytes(self):
        from run.generate_dub import _external_tool_fingerprint
        with tempfile.TemporaryDirectory(dir=ROOT / "thirdparty/tmp") as directory:
            root = Path(directory)
            self._runtime_fixture(root)
            cli = root / "thirdparty/audio.cpp-drama3/app/audiocpp_cli"
            spec = root / "thirdparty/audio.cpp-drama3/model_specs/fish_drama3.json"
            rvc = root / "thirdparty/rvc/infer/cli.py"
            encoder = root / "ffmpeg"
            for path in (cli, spec, rvc, encoder):
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(b"first")
            with mock.patch("run.generate_dub.shutil.which", return_value=str(encoder)):
                first = _external_tool_fingerprint(root=root)
                self.assertEqual(first, _external_tool_fingerprint(root=root))
                for artifact in (cli, spec, rvc, encoder):
                    artifact.write_bytes(b"other")  # equal length and path
                    changed = _external_tool_fingerprint(root=root)
                    self.assertNotEqual(first, changed, str(artifact))
                    artifact.write_bytes(b"first")
                self.assertEqual(first, _external_tool_fingerprint(root=root))
                # Pure Drama targets must not be invalidated by an RVC-only edit.
                pure = _external_tool_fingerprint(root=root, with_rvc=False)
                rvc.write_bytes(b"new RVC")
                self.assertEqual(pure, _external_tool_fingerprint(root=root, with_rvc=False))
                self.assertNotEqual(first, _external_tool_fingerprint(root=root))
                rvc.write_bytes(b"first")
                library = root / "thirdparty/audio.cpp-bin/runtime/libcublas.so.12"
                library.parent.mkdir(parents=True, exist_ok=True)
                library.write_bytes(b"new runtime")
                self.assertNotEqual(first, _external_tool_fingerprint(root=root))

    def test_effective_rvc_runtime_package_config_and_auxiliary_identity(self):
        from run.generate_dub import _external_tool_fingerprint
        with tempfile.TemporaryDirectory(dir=ROOT / "thirdparty/tmp") as directory:
            root = Path(directory)
            self._runtime_fixture(root)
            encoder = root / "ffmpeg"
            encoder.write_bytes(b"encode")
            targets = ("thirdparty/rvc/configs/config.py",
                       "thirdparty/rvc/configs/v2/48k.json",
                       "thirdparty/rvc/infer/hubert.py",
                       "thirdparty/rvc/assets/hubert_base/pytorch_model.bin",
                       "thirdparty/rvc/assets/rmvpe/rmvpe.pt",
                       "thirdparty/rvc_env/lib/python9/site-packages/torch/core.py",
                       "thirdparty/rvc_env/lib/python9/site-packages/torch/native.so",
                       "thirdparty/rvc_env/lib/python9/site-packages/nvidia/cuda/libcuda.so.12",
                       "thirdparty/rvc_env/lib/python9/site-packages/av.libs/libavcodec.so.61",
                       "thirdparty/rvc_env/bin/python")
            for name in targets:
                target = root / name
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(b"old")
            with mock.patch("run.generate_dub.shutil.which", return_value=str(encoder)):
                baseline = _external_tool_fingerprint(root=root)
                drama = _external_tool_fingerprint(root=root, with_rvc=False)
                for name in targets:
                    target = root / name
                    target.write_bytes(b"new")
                    self.assertNotEqual(baseline, _external_tool_fingerprint(root=root), name)
                    self.assertEqual(drama, _external_tool_fingerprint(root=root, with_rvc=False), name)
                    target.write_bytes(b"old")
                self.assertEqual(baseline, _external_tool_fingerprint(root=root))

    def test_ffmpeg_linked_codec_replacement_invalidates_drama_and_rvc(self):
        from run.generate_dub import _external_tool_fingerprint
        with tempfile.TemporaryDirectory(dir=ROOT / "thirdparty/tmp") as directory:
            root = Path(directory)
            self._runtime_fixture(root)
            encoder, codec = root / "ffmpeg", root / "libcodec.so"
            encoder.write_bytes(b"encode")
            codec.write_bytes(b"first")
            with mock.patch("run.generate_dub.shutil.which", return_value=str(encoder)), \
                 mock.patch("run.production_recipe.linked_libraries",
                             side_effect=lambda executable, **kwargs: {"codec": codec}
                            if executable == encoder else {}):
                both = _external_tool_fingerprint(root=root)
                drama = _external_tool_fingerprint(root=root, with_rvc=False)
                codec.write_bytes(b"other")
                self.assertNotEqual(both, _external_tool_fingerprint(root=root))
                self.assertNotEqual(drama, _external_tool_fingerprint(root=root, with_rvc=False))

    def test_planning_boundary_rehashes_stage_code_without_erasing_history(self):
        from run.generate_dub import plan_speaker
        with tempfile.TemporaryDirectory(dir=ROOT / "thirdparty/tmp") as directory:
            root = Path(directory)
            code = root / "pipeline/audio_mastering.py"
            code.parent.mkdir(parents=True)
            code.write_bytes(b"old")
            output = root / "out/sound/vo/a.wav"
            output.parent.mkdir(parents=True)
            output.write_bytes(b"accepted audio")
            rows = [{"line_id": "L1", "rel_path": "a.wav", "line_hash": "fixed",
                     "voice_speaker": "unit", "variant": "base"}]
            options = dict(output_root=root / "out", input_root=root / "input",
                           model_store=root / "models", require_rvc=False)
            with mock.patch("run.generate_dub.ROOT", root), \
                 mock.patch("run.generate_dub._external_tool_fingerprint", return_value="runtime"), \
                 mock.patch("run.generate_dub.load_speaker_lines", return_value=rows), \
                 mock.patch("mapping.reference_set.references_for", return_value=()):
                initial = plan_speaker("unit", **options)["pending_lines"][0]
                ledger = {"unit": {"L1": {"line_hash": "fixed", "refs_hash": initial["refs_hash"],
                          "rvc_model_hash": None, "recipe_hash": initial["recipe_hash"],
                          "output_sha256": hashlib.sha256(b"accepted audio").hexdigest(),
                          "history": ["prior rejection"]}}}
                self.assertEqual(plan_speaker("unit", ledger=ledger, **options)["completed_lines"], 1)
                code.write_bytes(b"new")
                changed = plan_speaker("unit", ledger=ledger, **options)
                self.assertEqual(changed["completed_lines"], 0)
                self.assertNotEqual(changed["pending_lines"][0]["recipe_hash"], initial["recipe_hash"])
                self.assertEqual(ledger["unit"]["L1"]["history"], ["prior rejection"])

    def test_only_changed_reference_or_original_invalidates_its_take(self):
        from run.generate_dub import plan_speaker
        with tempfile.TemporaryDirectory(dir=ROOT / "thirdparty/tmp") as directory:
            root = Path(directory)
            input_vo = root / "input/sound/vo"
            input_vo.mkdir(parents=True)
            output_vo = root / "out/sound/vo"
            output_vo.mkdir(parents=True)
            rows = []
            for name in ("a", "b"):
                (input_vo / f"{name}.wav").write_bytes(b"english")
                (input_vo / f"{name}_ref.wav").write_bytes(b"voice")
                (output_vo / f"{name}.wav").write_bytes(b"finished")
                rows.append({"line_id": name, "rel_path": f"{name}.wav", "line_hash": name,
                             "voice_speaker": "unit", "variant": "base",
                             "references": (Reference(str(input_vo / f"{name}_ref.wav"), name),)})
            options = dict(output_root=root / "out", input_root=root / "input",
                           model_store=root / "models", require_rvc=False,
                           delivery_match_refs=True)
            with mock.patch("run.generate_dub.load_speaker_lines", return_value=rows), \
                 mock.patch("mapping.reference_set.references_for", return_value=()), \
                 mock.patch("run.generate_dub._external_tool_fingerprint", return_value="runtime"):
                initial = plan_speaker("unit", **options)["pending_lines"]
                ledger = {"unit": {row["line_id"]: {
                    "line_hash": row["line_hash"], "refs_hash": row["refs_hash"],
                    "recipe_hash": row["recipe_hash"], "rvc_model_hash": None,
                    "output_sha256": hashlib.sha256(b"finished").hexdigest()}
                    for row in initial}}
                self.assertEqual(plan_speaker("unit", ledger=ledger, **options)["completed_lines"], 2)
                (input_vo / "a_ref.wav").write_bytes(b"other")
                changed_ref = plan_speaker("unit", ledger=ledger, **options)
                self.assertEqual(changed_ref["completed_lines"], 1)
                self.assertEqual([row["line_id"] for row in changed_ref["pending_lines"]], ["a"])
                (input_vo / "a_ref.wav").write_bytes(b"voice")
                (input_vo / "b.wav").write_bytes(b"changed")
                changed_source = plan_speaker("unit", ledger=ledger, **options)
                self.assertEqual(changed_source["completed_lines"], 1)
                self.assertEqual([row["line_id"] for row in changed_source["pending_lines"]], ["b"])

    def test_changed_model_only_stales_lines_using_that_voice(self):
        from run.generate_dub import plan_speaker
        with tempfile.TemporaryDirectory(dir=ROOT / "thirdparty/tmp") as directory:
            root = Path(directory)
            rows = [{"line_id": name, "rel_path": f"{name}.wav", "line_hash": name,
                     "voice_speaker": owner, "variant": "base"}
                    for name, owner in (("a", "unit"), ("b", "scout"))]
            for name in ("unit", "scout"):
                model = root / "models" / name / "model.pth"
                model.parent.mkdir(parents=True)
                model.write_bytes(b"model A")
            out = root / "out/sound/vo"
            out.mkdir(parents=True)
            for row in rows:
                (out / row["rel_path"]).write_bytes(b"finished")

            def validated(directory, _):
                return {"model_hash": hashlib.sha256((directory / "model.pth").read_bytes()).hexdigest(),
                        "blocked_reason": None}

            options = dict(output_root=root / "out", input_root=root / "input",
                           model_store=root / "models", require_rvc=True, explicit_preview=True)
            with mock.patch("run.generate_dub.load_speaker_lines", return_value=rows), \
                 mock.patch("mapping.reference_set.references_for", return_value=()), \
                 mock.patch("run.rvc_readiness._evidence", side_effect=validated), \
                 mock.patch("run.generate_dub._external_tool_fingerprint", return_value="runtime"):
                initial = plan_speaker("unit", **options)["pending_lines"]
                ledger = {"unit": {row["line_id"]: {
                    "line_hash": row["line_hash"], "refs_hash": row["refs_hash"],
                    "recipe_hash": row["recipe_hash"], "rvc_model_hash": row["rvc_model_hash"],
                    "output_sha256": hashlib.sha256(b"finished").hexdigest()}
                    for row in initial}}
                self.assertEqual(plan_speaker("unit", ledger=ledger, **options)["completed_lines"], 2)
                (root / "models/scout/model.pth").write_bytes(b"model B")
                changed = plan_speaker("unit", ledger=ledger, **options)
                self.assertEqual(changed["completed_lines"], 1)
                self.assertEqual([row["line_id"] for row in changed["pending_lines"]], ["b"])

    def test_resume_invalidates_changed_native_tool_fingerprint(self):
        from run.generate_dub import plan_speaker
        with tempfile.TemporaryDirectory(dir=ROOT / "thirdparty/tmp") as directory:
            root = Path(directory)
            output = root / "out/sound/vo/line.wav"
            output.parent.mkdir(parents=True)
            output.write_bytes(b"finished take")
            rows = [{"line_id": "L1", "rel_path": "line.wav", "line_hash": "fixed",
                     "voice_speaker": "unit", "variant": "base", "seconds": 1.0}]
            options = dict(output_root=root / "out", input_root=root / "input",
                           model_store=root / "models", require_rvc=False)
            with mock.patch("run.generate_dub.load_speaker_lines", return_value=rows), \
                 mock.patch("mapping.reference_set.references_for", return_value=()), \
                 mock.patch("run.generate_dub._external_tool_fingerprint", return_value="runtime A") as runtime:
                initial = plan_speaker("unit", **options)["pending_lines"][0]
                ledger = {"unit": {"L1": {
                    "line_hash": "fixed", "refs_hash": initial["refs_hash"],
                    "rvc_model_hash": None, "recipe_hash": initial["recipe_hash"],
                    "output_sha256": hashlib.sha256(b"finished take").hexdigest()}}}
                self.assertEqual(plan_speaker("unit", ledger=ledger, **options)["completed_lines"], 1)
                runtime.return_value = "runtime B"
                changed = plan_speaker("unit", ledger=ledger, **options)
                self.assertEqual(changed["completed_lines"], 0)
                self.assertNotEqual(initial["recipe_hash"], changed["pending_lines"][0]["recipe_hash"])

    def test_recipe_tracks_english_source_presence_and_duration_context(self):
        from run.generate_dub import plan_speaker
        with tempfile.TemporaryDirectory(dir=ROOT / "thirdparty/tmp") as directory:
            root = Path(directory)
            source = root / "input/sound/vo/original.mp3"
            source.parent.mkdir(parents=True)
            rows = [{"line_id": "L2", "rel_path": "original.mp3", "line_hash": "same",
                     "voice_speaker": "unit", "variant": "base", "seconds": 1.0}]
            options = dict(input_root=root / "input", output_root=root / "out",
                           model_store=root / "models", require_rvc=False)
            with mock.patch("run.generate_dub.load_speaker_lines", return_value=rows), \
                 mock.patch("mapping.reference_set.references_for", return_value=()):
                missing = plan_speaker("unit", **options)["pending_lines"][0]
                self.assertIsNone(missing["source_sha256"])
                source.write_bytes(b"English present")
                present = plan_speaker("unit", **options)["pending_lines"][0]
                self.assertNotEqual(missing["recipe_hash"], present["recipe_hash"])
                self.assertEqual(present["source_sha256"], hashlib.sha256(b"English present").hexdigest())
                rows[0]["seconds"] = 2.0
                revised_duration = plan_speaker("unit", **options)["pending_lines"][0]
                self.assertNotEqual(present["recipe_hash"], revised_duration["recipe_hash"])
                self.assertEqual(present["source_sha256"], revised_duration["source_sha256"])

    def test_recipe_rejects_stale_rvc_index_and_mastering_code(self):
        from run.generate_dub import plan_speaker
        with tempfile.TemporaryDirectory(dir=ROOT / "thirdparty/tmp") as directory:
            root = Path(directory)
            model = root / "models/unit"
            model.mkdir(parents=True)
            model_bytes = b"trained model"
            digest = hashlib.sha256(model_bytes).hexdigest()
            (model / "model.pth").write_bytes(model_bytes)
            (model / "index.faiss").write_bytes(b"index-A")
            (model / "provenance.txt").write_text(json.dumps({
                "model_hash": digest,
                "validation": {"passed": True, "model_hash": digest,
                "gate": {"status": "PASS", "criteria_version": "textless-v2"}}}), encoding="utf-8")
            target = root / "out/sound/vo/a.wav"
            target.parent.mkdir(parents=True)
            target.write_bytes(b"accepted audio")
            rows = [{"line_id": "L1", "rel_path": "a.wav", "line_hash": "same",
                     "voice_speaker": "unit", "variant": "mvm_normal"}]
            options = dict(output_root=root / "out", model_store=root / "models",
                           require_rvc=True, explicit_preview=True)
            with mock.patch("run.generate_dub.load_speaker_lines", return_value=rows), \
                 mock.patch("mapping.reference_set.references_for", return_value=()):
                initial = plan_speaker("unit", **options)["pending_lines"][0]
                ledger = {"unit": {"L1": {
                    "line_hash": "same", "refs_hash": initial["refs_hash"],
                    "rvc_model_hash": digest, "recipe_hash": initial["recipe_hash"],
                    "output_sha256": hashlib.sha256(b"accepted audio").hexdigest()}}}
                self.assertEqual(plan_speaker("unit", ledger=ledger, **options)["completed_lines"], 1)
                (model / "index.faiss").write_bytes(b"index-B")  # same length and path
                updated = plan_speaker("unit", ledger=ledger, **options)
                self.assertEqual(updated["completed_lines"], 0)
                self.assertNotEqual(updated["pending_lines"][0]["recipe_hash"], initial["recipe_hash"])
                (model / "index.faiss").write_bytes(b"index-A")
                with mock.patch("run.generate_dub._recipe_code_hash", return_value="new DSP and mastering"):
                    self.assertEqual(plan_speaker("unit", ledger=ledger,
                                                   **options)["completed_lines"], 0)

    def test_rvc_take_is_pending_for_rvc_free_plan(self):
        from run.generate_dub import plan_speaker
        with tempfile.TemporaryDirectory(dir=ROOT / "bin/staging") as directory:
            root = Path(directory)
            output = root / "out" / "sound/vo/a.wav"
            output.parent.mkdir(parents=True)
            output.write_bytes(b"old RVC take")
            lines = [{"line_id": "L1", "rel_path": "a.wav", "line_hash": "same"}]
            ledger = {"unit": {"L1": {"line_hash": "same", "refs_hash": "refs",
                                      "rvc_model_hash": "old-rvc-hash"}}}
            with mock.patch("run.generate_dub.load_speaker_lines", return_value=lines), mock.patch(
                    "mapping.reference_set.references_for", return_value=()), mock.patch(
                    "run.generate_dub._refs_hash", return_value="refs"):
                plan = plan_speaker("unit", output_root=root / "out", model_store=root / "models",
                                    ledger=ledger, require_rvc=False)
            self.assertEqual(plan["completed_lines"], 0)
            self.assertEqual([row["line_id"] for row in plan["pending_lines"]], ["L1"])

    def test_rvc_free_take_is_complete_for_rvc_free_plan(self):
        from run.generate_dub import plan_speaker
        with tempfile.TemporaryDirectory(dir=ROOT / "bin/staging") as directory:
            root = Path(directory)
            output = root / "out" / "sound/vo/a.wav"
            output.parent.mkdir(parents=True)
            output.write_bytes(b"existing drama3 take")
            lines = [{"line_id": "L1", "rel_path": "a.wav", "line_hash": "same"}]
            ledger = {"unit": {"L1": {"line_hash": "same", "refs_hash": "refs", "rvc_model_hash": None,
                                      "output_sha256": hashlib.sha256(
                                          b"existing drama3 take").hexdigest()}}}
            with mock.patch("run.generate_dub.load_speaker_lines", return_value=lines), mock.patch(
                    "mapping.reference_set.references_for", return_value=()), mock.patch(
                    "run.generate_dub._refs_hash", return_value="refs"):
                fresh = plan_speaker("unit", output_root=root / "out", model_store=root / "models",
                                     require_rvc=False)
                ledger["unit"]["L1"]["recipe_hash"] = fresh["pending_lines"][0]["recipe_hash"]
                plan = plan_speaker("unit", output_root=root / "out", model_store=root / "models",
                                    ledger=ledger, require_rvc=False)
            self.assertEqual(plan["completed_lines"], 1)
            self.assertEqual(plan["pending_lines"], [])

    def _plan_against_delivered_take(self, root, ledger_entry, delivered):
        from run.generate_dub import plan_speaker
        output = root / "out" / "sound/vo/a.wav"
        output.parent.mkdir(parents=True)
        output.write_bytes(delivered)
        lines = [{"line_id": "L1", "rel_path": "a.wav", "line_hash": "same"}]
        with mock.patch("run.generate_dub.load_speaker_lines", return_value=lines), mock.patch(
                "mapping.reference_set.references_for", return_value=()), mock.patch(
                "run.generate_dub._refs_hash", return_value="refs"):
            return plan_speaker("unit", output_root=root / "out", model_store=root / "models",
                                ledger={"unit": {"L1": {**ledger_entry, "line_hash": "same",
                                                        "refs_hash": "refs", "rvc_model_hash": None}}},
                                require_rvc=False)

    def test_resume_rerenders_take_whose_bytes_no_longer_match_the_ledger(self):
        with tempfile.TemporaryDirectory(dir=ROOT / "bin/staging") as directory:
            plan = self._plan_against_delivered_take(
                Path(directory),
                {"output_sha256": hashlib.sha256(b"the take it recorded").hexdigest()},
                b"truncated after a crash")
            self.assertEqual(plan["completed_lines"], 0)
            self.assertEqual([row["line_id"] for row in plan["pending_lines"]], ["L1"])

    def test_resume_refuses_a_ledger_entry_without_a_recorded_digest(self):
        with tempfile.TemporaryDirectory(dir=ROOT / "bin/staging") as directory:
            plan = self._plan_against_delivered_take(Path(directory), {}, b"unverifiable take")
            self.assertEqual(plan["completed_lines"], 0)
            self.assertEqual([row["line_id"] for row in plan["pending_lines"]], ["L1"])

    def test_rvc_plan_rebuilds_entry_without_rvc_model_hash(self):
        from run.generate_dub import plan_speaker
        with tempfile.TemporaryDirectory(dir=ROOT / "bin/staging") as directory:
            root = Path(directory)
            output = root / "out" / "sound/vo/a.wav"
            output.parent.mkdir(parents=True)
            output.write_bytes(b"existing drama3 take")
            model = root / "models" / "unit"
            model.mkdir(parents=True)
            (model / "model.pth").write_bytes(b"model")
            (model / "provenance.txt").write_text("trained", encoding="utf-8")
            lines = [{"line_id": "L1", "rel_path": "a.wav", "line_hash": "same"}]
            ledger = {"unit": {"L1": {"line_hash": "same", "refs_hash": "refs",
                                      "rvc_model_hash": None}}}
            with mock.patch("run.generate_dub.load_speaker_lines", return_value=lines), mock.patch(
                    "mapping.reference_set.references_for", return_value=()), mock.patch(
                    "run.generate_dub._refs_hash", return_value="refs"):
                plan = plan_speaker("unit", output_root=root / "out", model_store=root / "models",
                                    ledger=ledger, require_rvc=True)
            self.assertEqual(plan["completed_lines"], 0)
            self.assertEqual([row["line_id"] for row in plan["pending_lines"]], ["L1"])

    def test_dry_run_report_has_voice_path_and_summary_fields(self):
        from run.generate_dub import run_dub
        with tempfile.TemporaryDirectory(dir=ROOT / "bin/staging") as directory:
            root = Path(directory)
            with mock.patch("run.generate_dub.load_speaker_lines", return_value=[]), mock.patch(
                    "mapping.reference_set.references_for", return_value=()):
                drama3 = run_dub(speakers=["unit"], model_store=root / "empty-models",
                                 output_root=root / "out", ledger_path=root / "ledger.json",
                                 dry_run=True)
                rvc = run_dub(speakers=["unit"], model_store=root / "empty-models",
                              output_root=root / "out", ledger_path=root / "ledger.json",
                              dry_run=True, use_rvc=True)
            keys = {"voice_path", "completed_lines", "failed_lines", "failed_batches",
                    "total_lines", "pending_lines", "blocked_speakers", "gate"}
            self.assertTrue(keys.issubset(drama3))
            self.assertTrue(keys.issubset(rvc))
            self.assertEqual(drama3["voice_path"], "drama3")
            self.assertEqual(rvc["voice_path"], "drama3+rvc")
            gate_keys = {"gated_lines", "passed_lines", "failed_lines", "short_lines",
                         "mean_similarity", "min_similarity", "threshold",
                         "mean_short_similarity", "failures", "short_line_verdicts"}
            self.assertTrue(gate_keys.issubset(drama3["gate"]))
            self.assertEqual(drama3["gate"]["gated_lines"], 0)

    def test_dry_run_does_not_require_rvc_model_unless_opted_in(self):
        from run.generate_dub import run_dub
        with tempfile.TemporaryDirectory(dir=ROOT / "bin/staging") as directory:
            root = Path(directory)
            with mock.patch("run.generate_dub.load_speaker_lines", return_value=[]), mock.patch(
                    "mapping.reference_set.references_for", return_value=()):
                drama3 = run_dub(speakers=["unit"], model_store=root / "empty-models",
                                 output_root=root / "out", ledger_path=root / "ledger.json",
                                 dry_run=True)
                rvc = run_dub(speakers=["unit"], model_store=root / "empty-models",
                              output_root=root / "out", ledger_path=root / "ledger.json",
                              dry_run=True, use_rvc=True)
            self.assertEqual(drama3["blocked_speakers"], [])
            self.assertEqual(rvc["blocked_speakers"], ["unit"])

    def test_main_dry_run_prints_complete_json_summary(self):
        from run.generate_dub import main
        import contextlib
        import io
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            result = main(["--dry-run", "--speakers", "scout", "--limit", "0"])
        import json
        report = json.loads(output.getvalue())
        expected = {"voice_path", "completed_lines", "failed_lines", "failed_batches",
                    "total_lines", "pending_lines", "blocked_speakers"}
        self.assertEqual(result, 0)
        self.assertTrue(expected.issubset(report))
        self.assertEqual(report["voice_path"], "drama3+rvc")
        # Pure Drama 3 stays reachable, but only as an explicit diagnostic opt-out.
        plain = io.StringIO()
        with contextlib.redirect_stdout(plain):
            self.assertEqual(main(["--dry-run", "--speakers", "scout", "--limit", "0",
                                   "--drama3-only"]), 0)
        self.assertEqual(json.loads(plain.getvalue())["voice_path"], "drama3")

    def test_attempt_seed_is_unchanged_then_deterministic_and_collision_free(self):
        from run.generate_dub import _attempt_seed
        self.assertEqual(_attempt_seed(42, 0), 42)
        seeds = [_attempt_seed(42, attempt) for attempt in range(12)]
        self.assertEqual(len(set(seeds)), len(seeds))
        self.assertEqual(seeds, [_attempt_seed(42, attempt) for attempt in range(12)])
        self.assertNotEqual(_attempt_seed(42, 1), _attempt_seed(42, 2))

    def _run_retry_case(self, root, gate, received_seeds):
        from run.generate_dub import run_dub
        model = root / "models" / "unit"
        model.mkdir(parents=True, exist_ok=True)
        (model / "model.pth").touch()
        (model / "provenance.txt").write_text("trained", encoding="utf-8")
        lines = self._gate_lines([("L1", "Ez itt rendben van")])

        def batch(profile, pending, **kwargs):
            received_seeds.extend(spec.sampling.seed for spec in pending)
            items = []
            for spec in pending:
                output = Path(kwargs["staging_dir"]) / "drama3" / f"{spec.line_id}.wav"
                output.parent.mkdir(parents=True, exist_ok=True)
                output.write_bytes(b"wav")
                items.append({"line_id": spec.line_id, "final_wav_path": str(output)})
            return {"profile_hash": "profile", "items": items}

        def encode(source, target, **kwargs):
            return _mock_encode_target(target)

        with mock.patch("run.generate_dub.load_speaker_lines", return_value=lines), mock.patch(
                "mapping.reference_set.references_for", return_value=(Reference("ref.wav", "ref"),)), mock.patch(
                "pipeline.voice_synth.synthesize_speaker_batch", side_effect=batch), mock.patch(
                "run.generate_dub.encode_to_output", side_effect=encode), mock.patch(
                "run.generate_dub._content_token_count", return_value=5):
            return run_dub(speakers=["unit"], output_root=root / "out",
                           staging_root=root / "staging", ledger_path=root / "ledger.json",
                           model_store=root / "models", skip_gpu_check=True, seed=42, gate=gate,
                           allow_unvalidated=True)

    def test_rejection_is_persisted_pending_and_next_success_uses_incremented_seed(self):
        import json
        from run.generate_dub import plan_speaker
        with tempfile.TemporaryDirectory(dir=ROOT / "bin/staging") as directory:
            root = Path(directory)
            seeds = []
            reject = self.fake_gate({"L1": (0.2, ["low similarity"])})
            first = self._run_retry_case(root, reject, seeds)
            ledger_path = root / "ledger.json"
            ledger = json.loads(ledger_path.read_text(encoding="utf-8"))
            rejection = ledger["unit"]["L1"]
            self.assertEqual((rejection["attempts"], rejection["last_similarity"],
                              rejection["last_problems"]), (1, 0.2, ["low similarity"]))
            self.assertTrue(rejection["rejected"])
            self.assertEqual((first["completed_lines"], first["failed_lines"]), (0, 1))
            lines = self._gate_lines([("L1", "Ez itt rendben van")])
            with mock.patch("run.generate_dub.load_speaker_lines", return_value=lines), mock.patch(
                    "mapping.reference_set.references_for", return_value=(Reference("ref.wav", "ref"),)):
                plan = plan_speaker("unit", output_root=root / "out", model_store=root / "models",
                                    ledger=ledger)
            self.assertEqual((plan["completed_lines"], len(plan["pending_lines"])), (0, 1))
            success = self._run_retry_case(root, self.fake_gate({"L1": (0.9, [])}), seeds)
            ledger = json.loads(ledger_path.read_text(encoding="utf-8"))
            completed = ledger["unit"]["L1"]
            self.assertEqual(seeds, [42, 43])
            self.assertEqual(completed["attempts"], 1)
            self.assertNotIn("rejected", completed)
            self.assertNotIn("last_similarity", completed)
            self.assertEqual(success["completed_lines"], 1)
            with mock.patch("run.generate_dub.load_speaker_lines", return_value=lines), mock.patch(
                    "mapping.reference_set.references_for", return_value=(Reference("ref.wav", "ref"),)), mock.patch(
                    "run.generate_dub._refs_hash", return_value=completed["refs_hash"]):
                final_plan = plan_speaker("unit", output_root=root / "out", model_store=root / "models",
                                           ledger=ledger)
            self.assertEqual((final_plan["completed_lines"], final_plan["pending_lines"]), (1, []))

    def test_per_line_sampling_override_reaches_request_and_absence_uses_profile(self):
        profile = SpeakerVoiceProfile("unit", (Reference("ref.wav", "ref"),),
                                      sampling=Sampling(seed=42, max_tokens=512))
        override = Sampling(seed=43, max_tokens=512)
        overridden, fallback = build_speaker_requests(profile, [
            SynthLineSpec("retry", "Szia", sampling=override), SynthLineSpec("base", "Helló")
        ], out_dir="out")
        self.assertEqual(overridden.sampling, override)
        self.assertEqual(fallback.sampling, profile.sampling)


class ProductionApprovalIntegrationTests(_SyntheticRuntimeTests):
    """Planner/resume consume the current production decision contract."""

    @staticmethod
    def lines(*ids):
        return [{"line_id": line_id, "rel_path": f"{line_id}.wav",
                 "hungarian": "Ez itt rendben van", "tags": "", "style": "",
                 "seconds": 1.0, "target_output_path": f"sound/vo/{line_id}.wav",
                 "line_hash": hashlib.sha256(line_id.encode()).hexdigest()}
                for line_id in ids]

    def setUp(self):
        super().setUp()
        self.temp = tempfile.TemporaryDirectory(dir=ROOT / "bin/staging")
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.model_hash = _valid_model(self.root / "models", "unit")
        self.decisions = self.root / "production.tsv"
        self.synth_calls = []

    def _batch(self, profile, specs, **kwargs):
        self.synth_calls.append([spec.line_id for spec in specs])
        path = self.root / "take.wav"
        path.write_bytes(b"wav")
        return {"profile_hash": "profile",
                "items": [{"line_id": spec.line_id, "final_wav_path": str(path)}
                          for spec in specs]}

    @staticmethod
    def _encode(source, target, **kwargs):
        return _mock_encode_target(target)

    @staticmethod
    def _real_encoder_runner(command, **kwargs):
        """Stand in for ffmpeg while still producing real decodable bytes."""
        _write_test_wav(command[-1], seconds=0.5)
        return mock.Mock(returncode=0, stderr="")

    def _run(self, lines, *, encode_fn=None, run_options=None, **kwargs):
        from run.generate_dub import run_dub
        options = dict(speakers=["unit"], output_root=self.root / "out",
                       staging_root=self.root / "staging",
                       ledger_path=self.root / "ledger.json",
                       model_store=self.root / "models", input_root=self.root / "input",
                       gate=lambda items, **kw: {
                           "reports": [{"path": path, "similarity": 1.0,
                                        "passed": True, "problems": [],
                                        "transcript": text}
                                       for text, path in items]},
                       skip_gpu_check=True, use_rvc=True, batch_size=10)
        options.update(run_options or {})
        options.update(kwargs)
        with mock.patch("run.generate_dub.load_speaker_lines", return_value=lines), \
                mock.patch("mapping.reference_set.references_for",
                           return_value=(Reference("ref.wav", "ref"),)), \
                mock.patch("pipeline.voice_synth.synthesize_speaker_batch",
                           side_effect=self._batch), \
                mock.patch("run.generate_dub.encode_to_output",
                           side_effect=encode_fn or self._encode):
            return run_dub(**options)

    def _planned(self, lines, **kwargs):
        report = self._run(lines, dry_run=True, production_record=self.decisions, **kwargs)
        return report["plans"][0]["pending_lines"][0]

    def _approve(self, row, verdict="accept", **changes):
        values = dict(speaker=row["voice_speaker"], line_id=row["line_id"],
                      line_hash=row["line_hash"],
                      model_sha256=row["rvc_model_hash"],
                      recipe_hash=row["recipe_hash"],
                      voice_donor=row["voice_donor"] or "", verdict=verdict)
        values.update(changes)
        return _append_production(self.decisions, _production_row(**values))

    def test_accepted_recipe_permits_a_new_render_and_pending_review_is_not_overwritten(self):
        lines = self.lines("L1")
        planned = self._planned(lines)
        self.assertFalse(planned["production_permitted"])
        self.assertEqual(planned["production"]["recipe_state"], "pending")
        self._approve(planned)
        first = self._run(lines, production_record=self.decisions)
        self.assertEqual(first["completed_lines"], 1)
        self.assertEqual(self.synth_calls, [["L1"]])
        take = self.root / "out/sound/vo/L1.wav"
        accepted_bytes = take.read_bytes()
        # Fully generated but no take decision: keep the bytes for owner review
        # instead of silently accepting or overwriting them.
        second = self._run(lines, production_record=self.decisions)
        self.assertEqual((second["completed_lines"], second["pending_lines"]), (0, 0))
        self.assertEqual(second["pending_review"], 1)
        self.assertEqual(second["pending_review_lines"],
                         [{"speaker": "unit", "line_id": "L1"}])
        self.assertEqual(self.synth_calls, [["L1"]])
        self.assertEqual(take.read_bytes(), accepted_bytes)
        ledger = json.loads((self.root / "ledger.json").read_text())
        audio = ledger["unit"]["L1"]["output_sha256"]
        self.assertEqual(audio, hashlib.sha256(take.read_bytes()).hexdigest())
        _append_production(self.decisions, _production_row(
            speaker="unit", line_id="L1", line_hash=planned["line_hash"],
            model_sha256=planned["rvc_model_hash"],
            recipe_hash=planned["recipe_hash"], audio_sha256=audio, scope="take"))
        from run.generate_dub import plan_speaker
        with mock.patch("run.generate_dub.load_speaker_lines", return_value=lines), \
                mock.patch("mapping.reference_set.references_for",
                           return_value=(Reference("ref.wav", "ref"),)):
            resumed = plan_speaker("unit", output_root=self.root / "out",
                                   model_store=self.root / "models",
                                   require_rvc=True,
                                   production_record=self.decisions,
                                   ledger=ledger)
        self.assertEqual(resumed["completed_lines"], 1)
        self.assertEqual(resumed["pending_lines"], [])
        self.assertEqual(resumed["pending_review_lines"], [])
        third = self._run(lines, production_record=self.decisions)
        self.assertEqual((third["completed_lines"], third["pending_lines"],
                          third["pending_review"]), (0, 0, 0))
        self.assertEqual(self.synth_calls, [["L1"]])

    def test_rejected_recipe_blocks_rendering_before_synthesis(self):
        from run.generate_dub import plan_speaker
        lines = self.lines("L1")
        planned = self._planned(lines)
        self._approve(planned, verdict="reject")
        with self.assertRaisesRegex(RuntimeError, "production approval required"):
            self._run(lines, production_record=self.decisions)
        self.assertEqual(self.synth_calls, [])
        self.assertFalse((self.root / "out/sound/vo/L1.wav").exists())
        with mock.patch("run.generate_dub.load_speaker_lines", return_value=lines), \
                mock.patch("mapping.reference_set.references_for",
                           return_value=(Reference("ref.wav", "ref"),)):
            plan = plan_speaker("unit", output_root=self.root / "out",
                                model_store=self.root / "models",
                                require_rvc=True,
                                production_record=self.decisions)
        self.assertEqual(plan["completed_lines"], 0)
        self.assertEqual(plan["pending_lines"][0]["production"]["recipe_state"],
                         "rejected")
        self.assertFalse(plan["pending_lines"][0]["production_permitted"])

    def test_refresh_discovers_revocation_and_all_context_scopes_are_exact(self):
        from qa.signoff import ProductionDecisionStore, evaluate_production_eligibility
        from run.generate_dub import plan_speaker
        lines = self.lines("L1")
        planned = self._planned(lines)
        store = ProductionDecisionStore(self.decisions)
        store.refresh()

        def permitted():
            with mock.patch("run.generate_dub.load_speaker_lines", return_value=lines), \
                    mock.patch("mapping.reference_set.references_for",
                               return_value=(Reference("ref.wav", "ref"),)):
                return plan_speaker("unit", output_root=self.root / "out",
                                    model_store=self.root / "models",
                                    require_rvc=True, production_store=store)

        self.assertFalse(permitted()["pending_lines"][0]["production_permitted"])
        self._approve(planned)
        store.refresh()
        self.assertTrue(permitted()["pending_lines"][0]["production_permitted"])
        base = dict(speaker="unit", line_id="L1", line_hash=planned["line_hash"],
                    model_sha256=planned["rvc_model_hash"], voice_donor="",
                    recipe_hash=planned["recipe_hash"], model_ready=True)
        self.assertTrue(evaluate_production_eligibility(
            store, **base).generation_permitted)
        for changed in (dict(recipe_hash="b" * 64),
                        dict(model_sha256="c" * 64),
                        dict(line_hash="d" * 64),
                        dict(voice_donor="scout")):
            with self.subTest(changed=changed):
                result = evaluate_production_eligibility(store, **{**base, **changed})
                self.assertFalse(result.generation_permitted)
                self.assertEqual(result.recipe_state, "pending")
        _append_production(self.decisions, _production_row(
            speaker="unit", line_id="L1", line_hash=planned["line_hash"],
            model_sha256=planned["rvc_model_hash"],
            recipe_hash=planned["recipe_hash"], verdict="reject",
            date="2026-10-29"))
        store.refresh()
        revoked = permitted()["pending_lines"][0]
        self.assertFalse(revoked["production_permitted"])
        self.assertEqual(revoked["production"]["recipe_state"], "rejected")

    def test_historical_bad_bytes_veto_only_the_exact_take(self):
        from qa.signoff import (HistoricalTakeEvidence, ProductionDecisionStore,
                                evaluate_production_eligibility)
        history = HistoricalTakeEvidence()
        # Explicit frozen id and captured hashes: never "the next bad row",
        # whose identity would silently drift with the review document.
        record = next(item for item in history.records
                      if item["id"] == "administrator:ADMIN-0201")
        self.assertEqual(record["verdict"], "bad")
        self.assertEqual(record["model_sha256"],
                         "5a6d7298821830be7d3a7ad03cbe180517d81d0bba8066b3ad67eeb3b795942b")
        self.assertEqual(record["audio_sha256"],
                         "700dca0d988f6e3b892cfce931b4851483c38abd45793d024f16adae51939b22")
        store = ProductionDecisionStore(self.decisions)
        _append_production(self.decisions, _production_row(
            speaker=record["speaker"], line_id=record["line_id"],
            line_hash="1" * 64, model_sha256=record["model_sha256"],
            recipe_hash="2" * 64))
        store.refresh()
        base = dict(speaker=record["speaker"], line_id=record["line_id"],
                    line_hash="1" * 64, model_sha256=record["model_sha256"],
                    voice_donor="", recipe_hash="2" * 64, model_ready=True)
        exact = evaluate_production_eligibility(
            store, **base, audio_sha256=record["audio_sha256"])
        self.assertEqual((exact.take_state, exact.take_source),
                         ("rejected", "historical"))
        self.assertTrue(exact.generation_permitted)
        self.assertFalse(exact.eligible)
        other_audio = evaluate_production_eligibility(
            store, **base, audio_sha256="3" * 64)
        self.assertEqual((other_audio.take_state, other_audio.take_source),
                         ("pending", "none"))
        self.assertTrue(other_audio.generation_permitted)
        # A model hash mismatch is simply a different captured take, never a
        # blanket model or donor rejection.
        other_model = evaluate_production_eligibility(
            store, **{**base, "model_sha256": "4" * 64},
            audio_sha256=record["audio_sha256"])
        self.assertEqual(other_model.take_state, "pending")

    def test_explicit_preview_never_counts_as_production(self):
        from run.generate_dub import plan_speaker
        lines = self.lines("L1")
        preview = self._run(lines, allow_unvalidated=True, production_record=self.decisions)
        self.assertEqual(preview["completed_lines"], 1)
        ledger = json.loads((self.root / "ledger.json").read_text())
        self.assertTrue(ledger["unit"]["L1"]["preview"])
        with mock.patch("run.generate_dub.load_speaker_lines", return_value=lines), \
                mock.patch("mapping.reference_set.references_for",
                           return_value=(Reference("ref.wav", "ref"),)):
            production = plan_speaker("unit", output_root=self.root / "out",
                                      model_store=self.root / "models",
                                      require_rvc=True,
                                      production_record=self.decisions,
                                      ledger=ledger)
        self.assertEqual(production["completed_lines"], 0)
        with self.assertRaisesRegex(RuntimeError, "production approval required"):
            self._run(lines, production_record=self.decisions)

    def test_drama3_only_cannot_bypass_production_approval(self):
        from run.generate_dub import run_dub
        lines = self.lines("L1")
        options = dict(speakers=["unit"], output_root=self.root / "out",
                       staging_root=self.root / "staging",
                       ledger_path=self.root / "ledger.json",
                       model_store=self.root / "models", use_rvc=False,
                       skip_gpu_check=True)
        with mock.patch("run.generate_dub.load_speaker_lines", return_value=lines), \
                mock.patch("mapping.reference_set.references_for", return_value=()), \
                mock.patch("pipeline.voice_synth.synthesize_speaker_batch",
                           side_effect=self._batch):
            dry = run_dub(**options, dry_run=True,
                          production_record=self.decisions)
            self.assertFalse(dry["plans"][0]["pending_lines"][0]["production_permitted"])
            with self.assertRaisesRegex(RuntimeError, "requires RVC"):
                run_dub(**options, production_record=self.decisions)
        self.assertEqual(self.synth_calls, [])

    def test_line_filter_allows_an_explicitly_approved_subset(self):
        lines = self.lines("L1", "L2")
        planned = self._run(lines, dry_run=True,
                            production_record=self.decisions)["plans"][0]["pending_lines"]
        approved = {row["line_id"]: row for row in planned}["L1"]
        self._approve(approved)
        report = self._run(lines, production_record=self.decisions,
                           line_ids={"unit": ["L1"]})
        self.assertEqual(report["completed_lines"], 1)
        self.assertEqual(self.synth_calls, [["L1"]])
        with self.assertRaisesRegex(RuntimeError, "production approval required"):
            self._run(lines, production_record=self.decisions,
                      line_ids={"unit": ["L2"]})

    def _cli(self, *, dry_run=False, **changes):
        from run.generate_dub import main
        import contextlib
        import io
        report = {"total_lines": 1, "pending_lines": 0, "selected_lines": 0,
                  "pending_review": 0, "pending_review_lines": [],
                  "completed_lines": 0, "failed_lines": 0, "failed_batches": [],
                  "voice_path": "drama3+rvc", "blocked_speakers": [],
                  "gate": {"gated_lines": 0}}
        report.update(changes)
        out, err = io.StringIO(), io.StringIO()
        with mock.patch("run.generate_dub.run_dub", return_value=report), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = main(["--dry-run"] if dry_run else [])
        return code, err.getvalue()

    def test_newly_written_take_is_pending_review_not_final_acceptance(self):
        lines = self.lines("L1")
        planned = self._planned(lines)
        self._approve(planned)
        report = self._run(lines, production_record=self.decisions)
        self.assertEqual(report["completed_lines"], 1)
        self.assertEqual(report["pending_review"], 1)
        self.assertEqual(report["pending_review_lines"],
                         [{"speaker": "unit", "line_id": "L1"}])

    def _approved_prior_take(self):
        lines = self.lines("L1")
        lines[0]["seconds"] = 0.0
        planned = self._planned(lines)
        self._approve(planned)
        target = self.root / "out/sound/vo/L1.wav"
        target.parent.mkdir(parents=True, exist_ok=True)
        prior = b"prior accepted take"
        target.write_bytes(prior)
        return lines, target, prior

    def _assert_rejected_and_prior_preserved(self, report, target, prior):
        self.assertEqual((report["completed_lines"], report["failed_lines"]), (0, 1))
        self.assertEqual(target.read_bytes(), prior)
        entry = json.loads((self.root / "ledger.json").read_text())["unit"]["L1"]
        self.assertTrue(entry["rejected"])
        self.assertNotIn("output_sha256", entry)
        self.assertNotIn("final_checks", entry)
        return entry

    def test_production_final_intelligibility_failure_preserves_prior_audio(self):
        from run.generate_dub import encode_to_output
        lines, target, prior = self._approved_prior_take()

        def gate(items, **kwargs):
            final = "staging/encode" in str(Path(items[0][1]))
            return {"reports": [{
                "path": items[0][1],
                "similarity": 0.2 if final else 1.0,
                "passed": not final,
                "problems": ["final similarity below minimum"] if final else [],
                "transcript": items[0][0]}]}

        report = self._run(
            lines, production_record=self.decisions,
            encode_fn=encode_to_output,
            run_options={"gate": gate,
                         "ffmpeg_runner": self._real_encoder_runner})
        entry = self._assert_rejected_and_prior_preserved(report, target, prior)
        self.assertIn("final similarity below minimum",
                      " ".join(entry["last_problems"]))

    def test_production_final_identity_failure_preserves_prior_audio(self):
        from run.generate_dub import encode_to_output
        lines, target, prior = self._approved_prior_take()

        def identity(row, take):
            final = "staging/encode" in str(Path(take))
            return {"passed": not final,
                    "reasons": ["final identity mismatch"] if final else [],
                    "composite_badness": 0.9 if final else 0.1}

        report = self._run(
            lines, production_record=self.decisions,
            encode_fn=encode_to_output,
            run_options={"identity_gate": identity,
                         "ffmpeg_runner": self._real_encoder_runner})
        entry = self._assert_rejected_and_prior_preserved(report, target, prior)
        self.assertIn("final identity mismatch",
                      " ".join(entry["last_problems"]))

    def test_cli_pending_review_is_not_reported_as_success(self):
        sole = self._cli(pending_review=1, selected_lines=1,
                         pending_review_lines=[{"speaker": "unit", "line_id": "L1"}])
        self.assertEqual(sole[0], 1)
        self.assertIn("owner review", sole[1])
        mixed = self._cli(completed_lines=1, pending_review=2, selected_lines=2,
                          pending_review_lines=[{"speaker": "unit", "line_id": "L1"},
                                                {"speaker": "unit", "line_id": "L2"}])
        self.assertEqual(mixed[0], 1)
        self.assertIn("owner review", mixed[1])
        # A dry run never claims production success or failure for review work.
        self.assertEqual(self._cli(dry_run=True, pending_review=1,
                                   selected_lines=1)[0], 0)

    def test_cli_noop_and_failure_exit_codes(self):
        noop = self._cli()
        self.assertEqual(noop[0], 0)
        self.assertIn("nothing selected", noop[1])
        self.assertEqual(self._cli(failed_lines=1, selected_lines=1)[0], 1)
        self.assertEqual(self._cli(
            failed_batches=[{"speaker": "unit", "offset": 0, "lines": 1,
                             "error": "boom"}], selected_lines=1)[0], 1)

    def test_selected_review_take_is_reported_without_rendering_or_permission(self):
        lines = self.lines("L1", "L2")
        planned = self._run(lines, dry_run=True,
                            production_record=self.decisions)["plans"][0]["pending_lines"]
        self._approve({row["line_id"]: row for row in planned}["L2"])
        first = self._run(lines, production_record=self.decisions,
                          line_ids={"unit": ["L2"]})
        self.assertEqual((first["completed_lines"], first["pending_lines"]), (1, 1))
        self.assertEqual(self.synth_calls, [["L2"]])
        # L2 is now an unaccepted take. Selecting it alone reports review; it is
        # not a missing line and is never re-rendered. L1 stays unapproved but is
        # not selected, so it must not demand render permission.
        review = self._run(lines, production_record=self.decisions,
                           line_ids={"unit": ["L2"]})
        self.assertEqual((review["completed_lines"], review["pending_lines"]), (0, 0))
        self.assertEqual(review["pending_review"], 1)
        self.assertEqual(review["pending_review_lines"],
                         [{"speaker": "unit", "line_id": "L2"}])
        self.assertEqual(self.synth_calls, [["L2"]])

    def test_accepted_subset_ignores_unselected_pending_review(self):
        lines = self.lines("L1", "L2")
        planned = self._run(lines, dry_run=True,
                            production_record=self.decisions)["plans"][0]["pending_lines"]
        by_id = {row["line_id"]: row for row in planned}
        self._approve(by_id["L2"])
        self._run(lines, production_record=self.decisions,
                  line_ids={"unit": ["L2"]})
        self._approve(by_id["L1"])
        report = self._run(lines, production_record=self.decisions,
                           line_ids={"unit": ["L1"]})
        self.assertEqual(report["completed_lines"], 1)
        self.assertEqual(report["blocked_speakers"], [])
        self.assertNotIn({"speaker": "unit", "line_id": "L2"},
                         report["pending_review_lines"])

    def test_blocked_speakers_reflect_only_selected_work(self):
        lines = self.lines("L1", "L2")
        lines[1]["voice_speaker"] = "pyro"  # no pyro model: plan-level block
        planned = self._run(lines, dry_run=True,
                            production_record=self.decisions)["plans"][0]
        self.assertIn("pyro", planned["blocked_reason"])
        by_id = {row["line_id"]: row for row in planned["pending_lines"]}
        self._approve(by_id["L1"])
        report = self._run(lines, production_record=self.decisions,
                           line_ids={"unit": ["L1"]})
        self.assertEqual(report["completed_lines"], 1)
        self.assertEqual(report["blocked_speakers"], [])
        self.assertEqual(self.synth_calls, [["L1"]])

    def test_zero_limit_is_an_explicit_noop_without_permission(self):
        lines = self.lines("L1")
        report = self._run(lines, production_record=self.decisions,
                           limit_per_speaker=0)
        self.assertEqual((report["pending_lines"], report["pending_review"],
                          report["completed_lines"], report["selected_lines"]),
                         (0, 0, 0, 0))
        self.assertEqual(report["blocked_speakers"], [])
        self.assertEqual(self.synth_calls, [])
        self.assertFalse((self.root / "out").exists())

    def test_foreign_owner_recipe_requires_the_actual_owner_key(self):
        pyro_hash = _valid_model(self.root / "models", "pyro")
        lines = self.lines("L1")
        lines[0]["voice_speaker"] = "pyro"
        planned = self._planned(lines)
        self.assertEqual((planned["voice_speaker"], planned["rvc_model_hash"]),
                         ("pyro", pyro_hash))
        self.assertEqual(planned["production"]["recipe_state"], "pending")
        # A decision keyed to the nominal speaker is a different context.
        self._approve(planned, speaker="unit")
        with self.assertRaisesRegex(RuntimeError, "production approval required"):
            self._run(lines, production_record=self.decisions)
        self.assertEqual(self.synth_calls, [])
        self._approve(planned)
        report = self._run(lines, production_record=self.decisions)
        self.assertEqual(report["completed_lines"], 1)
        self.assertEqual(self.synth_calls, [["L1"]])

    def test_api_and_cli_forward_both_records(self):
        from run.generate_dub import main, run_dub
        signoffs = self.root / "signoffs.tsv"
        plan = {"speaker": "unit", "total_lines": 0, "completed_lines": 0,
                "pending_lines": [], "pending_review_lines": [],
                "rvc_ready": True, "preview_only": False,
                "rvc_model_hash": "0" * 64, "rvc_model_dir": None,
                "voice_donor": None, "refs_hash": "0" * 64, "references": (),
                "blocked_reason": None, "production_blocked_reason": None,
                "production_block_reasons": [], "production_ready": True,
                "acceptance_reason": None}
        with mock.patch("run.generate_dub.plan_speaker", return_value=plan) as planned:
            run_dub(speakers=["unit"], output_root=self.root / "out",
                    ledger_path=self.root / "ledger.json",
                    dry_run=True, signoff_record=signoffs,
                    production_record=self.decisions)
        kwargs = planned.call_args.kwargs
        self.assertEqual(kwargs["signoff_record"], signoffs)
        self.assertEqual(kwargs["production_store"].path, self.decisions)
        report = {"total_lines": 0, "pending_lines": 0, "pending_review": 0,
                  "pending_review_lines": [], "completed_lines": 0,
                  "failed_lines": 0, "failed_batches": [],
                  "voice_path": "drama3+rvc", "blocked_speakers": [],
                  "gate": {"gated_lines": 0}}
        with mock.patch("run.generate_dub.run_dub", return_value=report) as run:
            import contextlib
            import io
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(main(["--dry-run", "--signoff-record", str(signoffs),
                                       "--production-record", str(self.decisions)]), 0)
        forwarded = run.call_args.kwargs
        self.assertEqual(forwarded["signoff_record"], signoffs)
        self.assertEqual(forwarded["production_record"], self.decisions)


class TranslationSchemeWiringTests(unittest.TestCase):
    """The 11-column corpus feeds synthesis via tts_text (owner freeze 2026-10-30)."""

    def test_tts_text_reaches_the_line_dict_with_embedded_tags(self):
        from run import generate_dub
        lines = generate_dub.load_speaker_lines("heavy")
        self.assertTrue(lines)
        first = next(row for row in lines if row["line_id"] == "HEAVY-0001")
        self.assertEqual(first["tts_text"], "[laughing] Ha ha ha!")
        self.assertEqual(first["tags"], "[laughing]")
        self.assertEqual(first["hungarian"], "Ha ha ha!")
        style = (first["style"] + "\0" + first["voice_speaker"]
                 + "\0" + first["variant"])
        self.assertEqual(first["line_hash"], generate_dub._line_hash(
            "HEAVY-0001", first["rel_path"], first["hungarian"], first["tags"],
            first["tts_text"], style))
        self.assertNotEqual(first["line_hash"], generate_dub._line_hash(
            "HEAVY-0001", first["rel_path"], first["hungarian"], first["tags"],
            "[proud] Ha ha ha!", style))

    def test_mann_brothers_lines_use_engine_speaker_slots(self):
        from run import generate_dub
        lines = generate_dub.load_speaker_lines("mann_brothers")
        self.assertTrue(lines)
        for row in lines:
            self.assertNotIn("<redmond>", row["tts_text"])
            self.assertNotIn("<blutarch>", row["tts_text"])
        self.assertIn("<|speaker:0|>", lines[0]["tts_text"])
        self.assertIn("<|speaker:1|>", lines[0]["tts_text"])

    def test_mann_brothers_reference_pack_is_one_reference_per_slot(self):
        from mapping import reference_set
        refs = reference_set.references_for("mann_brothers")
        self.assertEqual(len(refs), 3)
        self.assertIn("redmond", refs[0].audio_path)
        self.assertIn("blutarch", refs[1].audio_path)
        # Zepheniah's audio lives in the shared pool.
        self.assertIn("mann_brothers", refs[2].audio_path)
        self.assertEqual(reference_set.references_for_line("mann_brothers"), refs)


class RvcStageCaptureTests(_SyntheticRuntimeTests):
    """T6.57.capture.rvc: the ledger persists exact converted RVC bytes/hash
    and the effective selected model/index; skipped stages stay explicit."""

    @staticmethod
    def _lines(texts):
        return [{"line_id": line_id, "rel_path": f"{line_id}.wav", "hungarian": text,
                 "tags": "", "style": "", "seconds": 1.0,
                 "target_output_path": f"sound/vo/{line_id}.wav",
                 "line_hash": hashlib.sha256(line_id.encode()).hexdigest()}
                for line_id, text in texts]

    @staticmethod
    def _rvc_stage(**overrides):
        from pipeline import take_lineage
        values = dict(stage="rvc.converted", component="voice_synth",
                      component_version="voice_synth/1", status="complete",
                      options={"pitch": 0, "f0_method": "rmvpe",
                               "index_rate": 0.75, "resample_sr": 48000,
                               "rms_mix_rate": 0.25, "protect": 0.33,
                               "output_format": "wav"},
                      seed=99,
                      input_sha256="a" * 64, input_bytes=100,
                      output_sha256="f" * 64, output_bytes=2000,
                      artifact="rvc/L1.wav",
                      detail={"model_sha256": "1" * 64, "model_bytes": 555,
                              "index_sha256": "2" * 64, "index_bytes": 666,
                              "index_present": True,
                              "model_dir": "/models/unit"})
        values.update(overrides)
        return take_lineage.record_to_dict(take_lineage.stage_record(**values))

    def _run_with_stages(self, root, lines, stages_by_line):
        from run.generate_dub import run_dub
        from pipeline.synthesis_request import Reference
        model = root / "models" / "unit"
        model.mkdir(parents=True, exist_ok=True)
        (model / "model.pth").touch()
        (model / "provenance.txt").write_text("trained", encoding="utf-8")

        def batch(profile, pending, **kwargs):
            items = []
            for row in pending:
                output = Path(kwargs["staging_dir"]) / "drama3" / f"{row.line_id}.wav"
                output.parent.mkdir(parents=True, exist_ok=True)
                output.write_bytes(b"wav")
                item = {"line_id": row.line_id, "final_wav_path": str(output)}
                stages = stages_by_line.get(row.line_id)
                if stages is not None:
                    item["stages"] = stages
                items.append(item)
            return {"profile_hash": "profile", "items": items}

        def gate(items, *, language, min_similarity, short_line_tokens):
            reports = [{"path": path, "similarity": 1.0, "passed": True,
                        "problems": [], "transcript": expected}
                       for expected, path in items]
            return {"checked": len(items), "passed": len(items), "failed": 0,
                    "failures": [], "mean_similarity": 1.0, "reports": reports}

        def encode(source, target, **kwargs):
            return _mock_encode_target(target)

        with mock.patch("run.generate_dub.load_speaker_lines", return_value=lines), mock.patch(
                "mapping.reference_set.references_for",
                return_value=(Reference("ref.wav", "ref"),)), mock.patch(
                "pipeline.voice_synth.synthesize_speaker_batch", side_effect=batch), mock.patch(
                "run.generate_dub.encode_to_output", side_effect=encode):
            run_dub(speakers=["unit"], output_root=root / "out",
                    staging_root=root / "staging", ledger_path=root / "ledger.json",
                    model_store=root / "models", skip_gpu_check=True,
                    batch_size=10, gate=gate, allow_unvalidated=True,
                    input_root=root / "input")
            return json.loads((root / "ledger.json").read_text(encoding="utf-8"))

    def test_ledger_persists_exact_converted_rvc_bytes_hash_and_effective_model_index(self):
        with tempfile.TemporaryDirectory(dir=ROOT / "bin/staging") as directory:
            root = Path(directory)
            stage = self._rvc_stage()
            ledger = self._run_with_stages(
                root, self._lines([("L1", "Ez itt rendben van")]),
                {"L1": [{"stage": "drama3.raw", "status": "complete"}, stage]})
            capture = ledger["unit"]["L1"]["rvc_stage"]
            self.assertEqual(capture["status"], "complete")
            self.assertEqual(capture["output_sha256"], "f" * 64)
            self.assertEqual(capture["output_bytes"], 2000)
            self.assertEqual(capture["seed"], 99)
            self.assertEqual(capture["model_sha256"], "1" * 64)
            self.assertEqual(capture["index_sha256"], "2" * 64)
            self.assertTrue(capture["index_present"])
            self.assertEqual(capture["index_rate"], 0.75)

    def test_skipped_rvc_stage_is_persisted_without_invented_measurements(self):
        with tempfile.TemporaryDirectory(dir=ROOT / "bin/staging") as directory:
            root = Path(directory)
            stage = self._rvc_stage(status="skipped", seed=None, options=None,
                                    input_sha256=None, input_bytes=None,
                                    output_sha256=None, output_bytes=None,
                                    artifact=None,
                                    detail={"reason": "rvc model directory not configured"})
            ledger = self._run_with_stages(
                root, self._lines([("L1", "Ez itt rendben van")]),
                {"L1": [{"stage": "drama3.raw", "status": "complete"}, stage]})
            capture = ledger["unit"]["L1"]["rvc_stage"]
            self.assertEqual(capture["status"], "skipped")
            self.assertIsNone(capture["output_sha256"])
            self.assertIsNone(capture["output_bytes"])
            self.assertIsNone(capture["model_sha256"])
            self.assertIsNone(capture["index_sha256"])
            self.assertEqual(capture["reason"], "rvc model directory not configured")

    def test_item_without_rvc_stage_has_no_invented_capture(self):
        with tempfile.TemporaryDirectory(dir=ROOT / "bin/staging") as directory:
            root = Path(directory)
            ledger = self._run_with_stages(
                root, self._lines([("L1", "Ez itt rendben van")]), {})
            self.assertIsNone(ledger["unit"]["L1"]["rvc_stage"])


class FinalStageCaptureTests(_SyntheticRuntimeTests):
    """T6.57.capture.final: actual encoded and decoded-final identities plus
    retry parent/child links; no invented historical measurements."""

    @staticmethod
    def _lines(texts):
        return [{"line_id": line_id, "rel_path": f"{line_id}.wav", "hungarian": text,
                 "tags": "", "style": "", "seconds": 1.0,
                 "target_output_path": f"sound/vo/{line_id}.wav",
                 "line_hash": hashlib.sha256(line_id.encode()).hexdigest()}
                for line_id, text in texts]

    def _run(self, root, lines, take_seconds=0.5):
        from run.generate_dub import run_dub
        from pipeline.synthesis_request import Reference
        model = root / "models" / "unit"
        model.mkdir(parents=True, exist_ok=True)
        (model / "model.pth").touch()
        (model / "provenance.txt").write_text("trained", encoding="utf-8")

        def batch(profile, pending, **kwargs):
            items = []
            for row in pending:
                output = Path(kwargs["staging_dir"]) / "drama3" / f"{row.line_id}.wav"
                output.parent.mkdir(parents=True, exist_ok=True)
                output.write_bytes(b"wav")
                items.append({"line_id": row.line_id, "final_wav_path": str(output)})
            return {"profile_hash": "profile", "items": items}

        def gate(items, *, language, min_similarity, short_line_tokens):
            reports = [{"path": path, "similarity": 1.0, "passed": True,
                        "problems": [], "transcript": expected}
                       for expected, path in items]
            return {"checked": len(items), "passed": len(items), "failed": 0,
                    "failures": [], "mean_similarity": 1.0, "reports": reports}

        def encode(source, target, **kwargs):
            return _mock_encode_target(target, seconds=take_seconds)

        with mock.patch("run.generate_dub.load_speaker_lines", return_value=lines), mock.patch(
                "mapping.reference_set.references_for",
                return_value=(Reference("ref.wav", "ref"),)), mock.patch(
                "pipeline.voice_synth.synthesize_speaker_batch", side_effect=batch), mock.patch(
                "run.generate_dub.encode_to_output", side_effect=encode):
            report = run_dub(speakers=["unit"], output_root=root / "out",
                             staging_root=root / "staging",
                             ledger_path=root / "ledger.json",
                             model_store=root / "models", skip_gpu_check=True,
                             batch_size=10, gate=gate, allow_unvalidated=True,
                             input_root=root / "input")
            ledger_path = root / "ledger.json"
            ledger = (json.loads(ledger_path.read_text(encoding="utf-8"))
                      if ledger_path.exists() else {})
            return report, ledger

    def test_ledger_persists_encoded_and_decoded_final_identities(self):
        with tempfile.TemporaryDirectory(dir=ROOT / "bin/staging") as directory:
            root = Path(directory)
            _report, ledger = self._run(
                root, self._lines([("L1", "Ez itt rendben van")]))
            final = ledger["unit"]["L1"]["final"]
            delivered = (root / "out/sound/vo/L1.wav").read_bytes()
            self.assertEqual(final["encoded"]["sha256"],
                             hashlib.sha256(delivered).hexdigest())
            self.assertEqual(final["encoded"]["bytes"], len(delivered))
            self.assertEqual(final["encoded"]["container"], "wav")
            self.assertEqual(final["decoded"]["sha256"],
                             hashlib.sha256(delivered).hexdigest())
            self.assertIsInstance(final["decoded"]["measurements"], dict)
            self.assertIsNone(final["parent_sha256"])

    def test_replaced_take_records_the_retry_parent_link(self):
        with tempfile.TemporaryDirectory(dir=ROOT / "bin/staging") as directory:
            root = Path(directory)
            lines = self._lines([("L1", "Ez itt rendben van")])
            _first, first_ledger = self._run(root, lines, take_seconds=0.5)
            parent_sha = first_ledger["unit"]["L1"]["output_sha256"]
            # Drift the delivered bytes so the resume re-renders the line.
            (root / "out/sound/vo/L1.wav").write_bytes(b"drifted after a crash")
            _second, second_ledger = self._run(root, lines, take_seconds=0.6)
            entry = second_ledger["unit"]["L1"]
            self.assertNotEqual(entry["output_sha256"], parent_sha)
            self.assertEqual(entry["final"]["parent_sha256"], parent_sha)
            self.assertEqual(entry["final"]["encoded"]["sha256"],
                             entry["output_sha256"])


class DspStageCaptureTests(_SyntheticRuntimeTests):
    """T6.57.capture.dsp: the ledger persists processed DSP bytes/hash and the
    effective effect profile; a failed stage is never an accepted processing."""

    @staticmethod
    def _lines(texts):
        return [{"line_id": line_id, "rel_path": f"{line_id}.wav", "hungarian": text,
                 "tags": "", "style": "", "seconds": 1.0,
                 "target_output_path": f"sound/vo/{line_id}.wav",
                 "line_hash": hashlib.sha256(line_id.encode()).hexdigest()}
                for line_id, text in texts]

    def _run_with_dsp(self, root, lines, dsp, *, speaker="unit", input_root=None):
        from run.generate_dub import run_dub
        model = root / "models" / speaker
        model.mkdir(parents=True, exist_ok=True)
        (model / "model.pth").touch()
        (model / "provenance.txt").write_text("trained", encoding="utf-8")

        def batch(profile, pending, **kwargs):
            items = []
            for row in pending:
                output = Path(kwargs["staging_dir"]) / "drama3" / f"{row.line_id}.wav"
                output.parent.mkdir(parents=True, exist_ok=True)
                output.write_bytes(b"wav")
                items.append({"line_id": row.line_id, "final_wav_path": str(output)})
            return {"profile_hash": "profile", "items": items}

        def gate(items, *, language, min_similarity, short_line_tokens):
            reports = [{"path": path, "similarity": 1.0, "passed": True,
                        "problems": [], "transcript": expected}
                       for expected, path in items]
            return {"checked": len(items), "passed": len(items), "failed": 0,
                    "failures": [], "mean_similarity": 1.0, "reports": reports}

        def encode(source, target, **kwargs):
            return _mock_encode_target(target)

        with mock.patch("run.generate_dub.load_speaker_lines", return_value=lines), mock.patch(
                "mapping.reference_set.references_for",
                return_value=(Reference("ref.wav", "ref"),)), mock.patch(
                "pipeline.voice_synth.synthesize_speaker_batch", side_effect=batch), mock.patch(
                "run.generate_dub.encode_to_output", side_effect=encode), mock.patch(
                "mapping.variant_profiles.apply_variant_dsp", side_effect=dsp):
            report = run_dub(speakers=[speaker], output_root=root / "out",
                             staging_root=root / "staging",
                             ledger_path=root / "ledger.json",
                             model_store=root / "models", skip_gpu_check=True,
                             batch_size=10, gate=gate, allow_unvalidated=True,
                             input_root=input_root or root / "input")
            ledger_path = root / "ledger.json"
            ledger = (json.loads(ledger_path.read_text(encoding="utf-8"))
                      if ledger_path.exists() else {})
            return report, ledger

    def test_applied_dsp_persists_processed_bytes_hash_and_effective_profile(self):
        from mapping.variant_profiles import build_mvm_ffmpeg_filter
        lines = self._lines([("SOLDI-TEST", "Ez itt rendben van")])
        lines[0]["rel_path"] = "mvm/norm/vo/soldier_test.mp3"
        lines[0]["variant"] = "mvm_normal"
        with tempfile.TemporaryDirectory(dir=ROOT / "bin/staging") as directory:
            root = Path(directory)
            english = root / "input/sound/vo" / lines[0]["rel_path"]
            english.parent.mkdir(parents=True)
            english.write_bytes(b"English source")
            processed = b"processed dsp bytes"
            def dsp(source, target, variant, *, english_reference_path, speaker):
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(processed)
                return {"output_path": target, "pitch_ratio": .52,
                        "english_f0_hz": 151.0}
            _report, ledger = self._run_with_dsp(root, lines, dsp, speaker="soldier",
                                                 input_root=root / "input")
            capture = ledger["soldier"]["SOLDI-TEST"]["dsp_stage"]
            self.assertTrue(capture["applied"])
            self.assertEqual(capture["variant"], "mvm_normal")
            self.assertEqual(capture["output_sha256"],
                             hashlib.sha256(processed).hexdigest())
            self.assertEqual(capture["output_bytes"], len(processed))
            self.assertEqual(capture["profile"]["pitch_ratio"], .52)
            self.assertEqual(capture["profile"]["english_f0_hz"], 151.0)
            self.assertEqual(capture["profile"]["ffmpeg_filter"],
                             build_mvm_ffmpeg_filter(.52))

    def test_non_dsp_variant_is_recorded_as_not_applied(self):
        lines = self._lines([("L1", "Ez itt rendben van")])
        with tempfile.TemporaryDirectory(dir=ROOT / "bin/staging") as directory:
            root = Path(directory)
            _report, ledger = self._run_with_dsp(
                root, lines, lambda *args, **kwargs: args[0])
            capture = ledger["unit"]["L1"]["dsp_stage"]
            self.assertEqual(capture["variant"], "base")
            self.assertFalse(capture["applied"])
            self.assertIsNone(capture["output_sha256"])
            self.assertIsNone(capture["output_bytes"])
            self.assertIsNone(capture["profile"])

    def test_failed_dsp_stage_is_never_an_accepted_processing(self):
        lines = self._lines([("SOLDI-TEST", "Ez itt rendben van")])
        lines[0]["rel_path"] = "mvm/norm/vo/soldier_test.mp3"
        lines[0]["variant"] = "mvm_normal"
        with tempfile.TemporaryDirectory(dir=ROOT / "bin/staging") as directory:
            root = Path(directory)
            english = root / "input/sound/vo" / lines[0]["rel_path"]
            english.parent.mkdir(parents=True)
            english.write_bytes(b"English source")
            def dsp(source, target, variant, *, english_reference_path, speaker):
                raise RuntimeError("ffmpeg filter chain failed")
            report, ledger = self._run_with_dsp(root, lines, dsp, speaker="soldier",
                                                input_root=root / "input")
            self.assertEqual((report["completed_lines"], report["failed_lines"]),
                             (0, 1))
            self.assertTrue(report["failed_batches"])
            self.assertIn("ffmpeg filter chain failed",
                          report["failed_batches"][0]["error"])
            self.assertFalse((root / "out/sound/vo" / lines[0]["rel_path"]).exists())
            entry = ledger.get("soldier", {}).get("SOLDI-TEST")
            accepted = (isinstance(entry, dict)
                        and isinstance(entry.get("dsp_stage"), dict)
                        and entry["dsp_stage"].get("applied"))
            self.assertFalse(accepted,
                             "a failed DSP stage must not be an accepted processing")


if __name__ == "__main__":
    unittest.main()
