"""Verify that core/ remains framework-independent and decoupled from Django apps."""
import ast
import unittest
from pathlib import Path

CORE_DIR = Path(__file__).resolve().parents[2] / "core"

FORBIDDEN_TOP_LEVEL_PACKAGES = {
    "django",
    "psycopg",
    "config",
    "audit",
    "accounts",
    "roads",
    "works",
    "coordination",
    "notifications",
    "complaints_public",
    "protection",
    "reports",
}


class CoreImportRestrictionTest(unittest.TestCase):
    """Ensure no Python module under core/ imports Django, psycopg, config, or apps."""

    def test_core_has_no_forbidden_imports(self) -> None:
        py_files = sorted(CORE_DIR.rglob("*.py"))
        self.assertTrue(py_files, "Expected at least core/__init__.py to exist.")

        violations: list[str] = []
        for path in py_files:
            tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    for alias in node.names:
                        top = alias.name.split(".", 1)[0]
                        if top in FORBIDDEN_TOP_LEVEL_PACKAGES:
                            violations.append(f"{path}:{node.lineno}: import {alias.name}")
                elif isinstance(node, ast.ImportFrom) and node.level == 0:
                    mod = node.module or ""
                    top = mod.split(".", 1)[0]
                    if top in FORBIDDEN_TOP_LEVEL_PACKAGES:
                        violations.append(f"{path}:{node.lineno}: from {mod} import ...")

        self.assertEqual(
            violations,
            [],
            f"Disallowed framework/app imports in core/: {violations}",
        )


if __name__ == "__main__":
    unittest.main()
