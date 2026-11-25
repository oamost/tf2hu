"""Tests for run.install_dub (README VI.3): fake game dir under tmp_path, nothing real is touched."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

from run import install_dub  # noqa: E402


@pytest.fixture()
def env(tmp_path, monkeypatch):
    game = tmp_path / "game"
    (game / "tf" / "custom").mkdir(parents=True)
    stock = game / "tf" / "stock.vpk"
    stock.write_bytes(b"stock")
    custom_other = game / "tf" / "custom" / "other_mod" / "sound" / "vo" / "x.mp3"
    custom_other.parent.mkdir(parents=True)
    custom_other.write_bytes(b"other")
    pack = tmp_path / "pack"
    for rel, data in {"sound/vo/heavy_no01.mp3": b"aaa", "sound/vo/heavy/deep/x.wav": b"bbbb",
                      "sound/vo/announcer_alert.mp3": b"c"}.items():
        (pack / rel).parent.mkdir(parents=True, exist_ok=True)
        (pack / rel).write_bytes(data)
    monkeypatch.setattr(install_dub, "game_running", lambda: False)
    return {"game": game, "pack": pack, "stock": stock, "other": custom_other,
            "overlay": game / "tf" / "custom" / "tf2hu_hungarian_vo"}


def cli(env, *flags) -> int:
    return install_dub.main([*flags, "--game", str(env["game"]), "--pack-root", str(env["pack"])])


def snapshot(root: Path) -> dict:
    return {p.relative_to(root).as_posix(): p.read_bytes() for p in root.rglob("*") if p.is_file()}


def test_install_copies_pack_and_writes_manifest(env):
    assert cli(env, "--install") == 0
    overlay = env["overlay"]
    assert (overlay / "sound/vo/heavy_no01.mp3").read_bytes() == b"aaa"
    assert (overlay / "sound/vo/heavy/deep/x.wav").read_bytes() == b"bbbb"
    manifest = json.loads((overlay / "tf2hu_manifest.json").read_text())
    assert set(manifest["files"]) == {"sound/vo/heavy_no01.mp3", "sound/vo/heavy/deep/x.wav",
                                      "sound/vo/announcer_alert.mp3"}
    assert manifest["pack_hash"] and manifest["date"]
    assert all(len(v["sha256"]) == 64 for v in manifest["files"].values())
    assert env["stock"].read_bytes() == b"stock"
    assert env["other"].read_bytes() == b"other"


def test_install_remove_symmetry(env):
    before = snapshot(env["game"])
    assert cli(env, "--install") == 0
    assert snapshot(env["game"]) != before
    assert cli(env, "--remove") == 0
    assert snapshot(env["game"]) == before
    assert not env["overlay"].exists()


def test_install_is_idempotent_and_updates_changed_files(env):
    assert cli(env, "--install") == 0
    first = snapshot(env["overlay"])
    assert cli(env, "--install") == 0
    assert snapshot(env["overlay"]) == first
    (env["pack"] / "sound/vo/heavy_no01.mp3").write_bytes(b"new")
    (env["pack"] / "sound/vo/announcer_alert.mp3").unlink()
    assert cli(env, "--install") == 0
    after = snapshot(env["overlay"])
    assert after["sound/vo/heavy_no01.mp3"] == b"new"
    assert "sound/vo/announcer_alert.mp3" not in after  # stale manifest file removed


def test_remove_keeps_foreign_files_in_the_overlay(env):
    cli(env, "--install")
    foreign = env["overlay"] / "readme_by_user.txt"
    foreign.write_text("mine")
    assert cli(env, "--remove") == 0
    assert foreign.read_text() == "mine"
    assert not (env["overlay"] / "sound").exists()
    assert not (env["overlay"] / "tf2hu_manifest.json").exists()


def test_dry_run_writes_nothing(env, capsys):
    before = snapshot(env["game"])
    dirs_before = sorted(p for p in env["game"].rglob("*"))
    assert cli(env, "--install", "--dry-run") == 0
    assert "copy 3" in capsys.readouterr().out
    assert snapshot(env["game"]) == before
    assert sorted(env["game"].rglob("*")) == dirs_before
    assert cli(env, "--install") == 0
    installed = snapshot(env["game"])
    assert cli(env, "--remove", "--dry-run") == 0
    assert snapshot(env["game"]) == installed


def test_running_game_refuses_unless_forced(env, monkeypatch, capsys):
    monkeypatch.setattr(install_dub, "game_running", lambda: True)
    before = snapshot(env["game"])
    assert cli(env, "--install") == 2
    assert "running" in capsys.readouterr().err
    assert snapshot(env["game"]) == before
    assert cli(env, "--install", "--dry-run") == 0  # plan only: allowed
    assert cli(env, "--install", "--force") == 0
    assert (env["overlay"] / "sound/vo/heavy_no01.mp3").is_file()


def test_empty_pack_refuses_install_but_not_dry_run(env):
    for path in sorted(env["pack"].rglob("*"), reverse=True):
        path.unlink() if path.is_file() else path.rmdir()
    assert cli(env, "--install", "--dry-run") == 0
    assert cli(env, "--install") == 2
    assert not env["overlay"].exists()


def test_status(env, capsys):
    assert cli(env, "--status") == 0
    assert "installed: no" in capsys.readouterr().out
    cli(env, "--install")
    capsys.readouterr()
    assert cli(env, "--status") == 0
    out = capsys.readouterr().out
    assert "installed: yes (3/3" in out and "matches" in out
    (env["pack"] / "sound/vo/heavy_no01.mp3").write_bytes(b"changed")
    cli(env, "--status")
    assert "differs" in capsys.readouterr().out


def test_output_carries_no_server_warning(env, capsys):
    cli(env, "--install")
    cli(env, "--status")
    captured = capsys.readouterr()
    assert "sv_pure" not in captured.out + captured.err


@pytest.mark.parametrize("rel", ["sound/vo/../../../evil.mp3", "/etc/passwd", "sound/vo/a/../../b.mp3",
                                 "other/x.mp3", "sound\\vo\\x.mp3"])
def test_safe_target_refuses_outside_paths(env, rel):
    with pytest.raises(install_dub.InstallError):
        install_dub.safe_target(env["overlay"], rel)


def test_tampered_manifest_cannot_delete_outside_the_overlay(env):
    cli(env, "--install")
    manifest_path = env["overlay"] / "tf2hu_manifest.json"
    manifest = json.loads(manifest_path.read_text())
    manifest["files"]["sound/vo/../../../../stock.vpk"] = {"sha256": "0" * 64, "bytes": 5}
    manifest_path.write_text(json.dumps(manifest))
    assert cli(env, "--remove") == 2
    assert env["stock"].read_bytes() == b"stock"
    assert (env["overlay"] / "sound/vo/heavy_no01.mp3").is_file()


def test_symlink_escape_is_refused(env, tmp_path):
    outside = tmp_path / "outside"
    outside.mkdir()
    env["overlay"].mkdir(parents=True)
    (env["overlay"] / "sound").symlink_to(outside, target_is_directory=True)
    assert cli(env, "--install") == 2
    assert list(outside.iterdir()) == []
