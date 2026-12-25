"""THEA has one version number, and the changelog says what's in it (docs/development.md#releases)."""

import importlib.util
import shutil
from pathlib import Path
from types import ModuleType

import pytest

ROOT = Path(__file__).resolve().parents[3]


@pytest.fixture(scope="module")
def release() -> ModuleType:
    spec = importlib.util.spec_from_file_location("thea_release", ROOT / "infra" / "release.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_every_part_has_the_version_the_changelog_ends_on(release: ModuleType) -> None:
    found = release.versions()
    assert len(set(found.values())) == 1, found


def test_a_new_version_reaches_every_part_and_nothing_else(release: ModuleType, tmp_path: Path) -> None:
    for name in (*release.PARTS, release.CHANGELOG):
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(ROOT / name, tmp_path / name)
    release.write("9.8.7", tmp_path)
    found = release.versions(tmp_path)
    assert {v for name, v in found.items() if name != release.CHANGELOG} == {"9.8.7"}
    for name in release.PARTS:
        before, after = ((r / name).read_text(encoding="utf-8").splitlines() for r in (ROOT, tmp_path))
        assert sum(a != b for a, b in zip(before, after, strict=True)) == 1, name
