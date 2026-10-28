import tempfile
import unittest
from pathlib import Path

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


if __name__ == "__main__":
    unittest.main()
