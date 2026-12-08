"""Pipeline v3 entry: pilot selection and pilot metrics (pure parts)."""
import json

from run import v3_main


def test_main_module_imports_and_exposes_the_cli():
    assert callable(v3_main.main) and callable(v3_main.build_actions)
