"""Test that every text the code refers to exists in all languages."""

import ast
import json
from pathlib import Path
import re
from typing import Any

import pytest
import yaml

ROOT = Path(__file__).parents[1]
COMPONENT = ROOT / "custom_components" / "easytron"
LANGUAGES = sorted((COMPONENT / "translations").glob("*.json"))
ENGLISH = json.loads((COMPONENT / "translations" / "en.json").read_text("utf-8"))


def flatten(node: Any, path: str = "") -> dict[str, str]:
    if isinstance(node, str):
        return {path: node}
    return {
        k: v for key in node for k, v in flatten(node[key], f"{path}/{key}").items()
    }


def keywords(name: str, *files: str) -> set[str]:
    """Return all constant values of a keyword argument."""
    found = set()
    for file in files:
        tree = ast.parse((COMPONENT / file).read_text("utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.keyword) and node.arg == name:
                found |= {
                    n.value
                    for n in ast.walk(node.value)
                    if isinstance(n, ast.Constant) and isinstance(n.value, str)
                }
    return found


@pytest.mark.parametrize("path", LANGUAGES, ids=lambda path: path.stem)
def test_languages_are_complete(path: Path) -> None:
    english = flatten(ENGLISH)
    texts = flatten(json.loads(path.read_text("utf-8")))
    assert texts.keys() == english.keys()
    for key, text in texts.items():
        names = re.findall(r"{(\w+)}", text)
        assert sorted(names) == sorted(re.findall(r"{(\w+)}", english[key])), key


@pytest.mark.parametrize("platform", ["binary_sensor", "button", "number", "sensor"])
def test_entity_names(platform: str) -> None:
    used = keywords("translation_key", f"{platform}.py")
    assert used == ENGLISH["entity"][platform].keys()


def test_exceptions_and_issues() -> None:
    files = [path.name for path in COMPONENT.glob("*.py")]
    platforms = [f"{p}.py" for p in ("binary_sensor", "button", "number", "sensor")]
    used = keywords("translation_key", *(set(files) - set(platforms)))
    assert used == ENGLISH["exceptions"].keys() | ENGLISH["issues"].keys()


def test_actions() -> None:
    actions = yaml.safe_load((COMPONENT / "services.yaml").read_text("utf-8"))
    actions = {name: a for name, a in actions.items() if not name.startswith(".")}
    icons = json.loads((COMPONENT / "icons.json").read_text("utf-8"))
    assert actions.keys() == ENGLISH["services"].keys() == icons["services"].keys()
    for name, action in actions.items():
        assert (
            action.get("fields", {}).keys()
            == ENGLISH["services"][name].get("fields", {}).keys()
        )


def test_icons_belong_to_entities() -> None:
    icons = json.loads((COMPONENT / "icons.json").read_text("utf-8"))["entity"]
    for platform, entities in icons.items():
        assert entities.keys() <= ENGLISH["entity"][platform].keys()
