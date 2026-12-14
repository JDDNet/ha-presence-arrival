"""The logic package stays plain Python: no Home Assistant import anywhere in it."""

import ast
from pathlib import Path

LOGIC = Path(__file__).parent.parent / "custom_components" / "presence_arrival" / "logic"


def _imports(path: Path) -> set[str]:
    names: set[str] = set()
    for node in ast.walk(ast.parse(path.read_text(), filename=str(path))):
        if isinstance(node, ast.Import):
            names.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            names.add(node.module)
    return names


def test_logic_package_exists() -> None:
    assert (LOGIC / "__init__.py").is_file()


def test_logic_imports_nothing_from_home_assistant() -> None:
    offenders = {
        f"{path.relative_to(LOGIC)}: {name}"
        for path in LOGIC.rglob("*.py")
        for name in _imports(path)
        if name == "homeassistant" or name.startswith("homeassistant.")
    }
    assert not offenders, f"logic/ must not import Home Assistant: {sorted(offenders)}"
