"""The server stays in parts a person can read: create_app only wires them, and no function in web/ grows past a page or
two."""

import ast
import unittest
from pathlib import Path

WEB = Path(__file__).resolve().parents[1] / "web"
LONGEST = 100  # lines of one function
WIRING = 120  # lines of create_app


def functions():
    """(file, name, lines) of every function in web/."""
    for path in sorted(WEB.rglob("*.py")):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                yield path.name, node.name, node.end_lineno - node.lineno + 1


class TestServerSize(unittest.TestCase):
    def test_create_app_only_wires_the_parts(self):
        self.assertLessEqual([lines for _, name, lines in functions() if name == "create_app"][0], WIRING)

    def test_no_function_is_longer_than_a_reader_can_hold(self):
        self.assertEqual([entry for entry in functions() if entry[2] > LONGEST and entry[1] != "create_app"], [])


if __name__ == "__main__":
    unittest.main()
