"""One version number for all of THEA (docs/development.md#releases).

uv run python infra/release.py          which version this is, and whether every part agrees
uv run python infra/release.py 0.3.0    write it everywhere, once CHANGELOG.md has a section for it
"""

from __future__ import annotations

import re
import subprocess  # noqa: S404 -- fixed commands, no input from outside
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CHANGELOG = "CHANGELOG.md"
_NUMBER = r"\d+\.\d+\.\d+"
# file -> what comes right before its own version (the first match is the one)
_TOML, _JSON = r'^version = "', r'^  "version": "'
PARTS = {
    "services/agent/pyproject.toml": _TOML,
    "services/voice/pyproject.toml": _TOML,
    "services/home/pyproject.toml": _TOML,
    "services/vision/pyproject.toml": _TOML,
    "packages/thea-db/pyproject.toml": _TOML,
    "packages/thea-contracts/pyproject.toml": _TOML,
    "apps/web/package.json": _JSON,
    "apps/browser/manifest.json": _JSON,
    "apps/desktop/package.json": _JSON,
    "apps/desktop/src-tauri/tauri.conf.json": _JSON,
    "apps/desktop/src-tauri/Cargo.toml": _TOML,
    "apps/desktop/bridge/Cargo.toml": _TOML,
}


def _find(root: Path, part: str) -> re.Match[str]:
    match = re.search(f"({PARTS[part]})({_NUMBER})", (root / part).read_text(encoding="utf-8"), re.MULTILINE)
    if match is None:
        raise SystemExit(f"{part} has no version")
    return match


def versions(root: Path = ROOT) -> dict[str, str]:
    """Every part's version, and the newest one in the changelog."""
    found = {part: _find(root, part).group(2) for part in PARTS}
    newest = re.search(rf"(?m)^## ({_NUMBER})\b", (root / CHANGELOG).read_text(encoding="utf-8"))
    return {**found, CHANGELOG: newest.group(1) if newest else "none"}


def write(version: str, root: Path = ROOT) -> None:
    for part in PARTS:
        path, match = root / part, _find(root, part)
        text = path.read_text(encoding="utf-8")
        path.write_text(text[: match.start(2)] + version + text[match.end(2) :], encoding="utf-8", newline="\n")


def main(args: list[str]) -> int:
    if args:
        if not re.fullmatch(_NUMBER, args[0]):
            print("A version looks like 0.3.0.")
            return 2
        if versions()[CHANGELOG] != args[0]:
            print(f"Write what's new in {CHANGELOG} first, under: ## {args[0]} (date)")
            return 1
        write(args[0])
        subprocess.run(["uv", "lock", "--quiet"], cwd=ROOT, check=True)  # noqa: S607
        try:
            lock = ["cargo", "update", "--workspace", "--offline", "--quiet"]
            subprocess.run(lock, cwd=ROOT / "apps/desktop", check=True)  # noqa: S603
        except FileNotFoundError:
            print("Rust isn't here, so apps/desktop/Cargo.lock still has to be updated: cargo update --workspace")
    found = versions()
    for part, version in found.items():
        print(f"{version:8} {part}")
    return 0 if len(set(found.values())) == 1 else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
