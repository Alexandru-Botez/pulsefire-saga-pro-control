"""Our Tk widget subclasses must not overwrite tkinter's own attributes.

Assigning e.g. `self._w` or `self._root` in a tk.Canvas subclass silently replaces what Tk
uses internally; the app then breaks on the first event (both crashes of the Lighting page
were this). The check reads every class that derives from a tkinter widget and fails on any
`self.<name> = ...` whose name tkinter already uses.
"""

import ast
import glob
import importlib
import inspect
import os
import tkinter as tk
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# Set on every widget instance by tkinter itself (not visible on the classes).
TK_INSTANCE_ATTRS = {"_w", "_name", "_tclCommands", "_last_child_ids", "_tkloaded", "children", "master", "tk",
                     "widgetName"}


def tk_names(cls: type) -> set:
    """Names tkinter defines anywhere in `cls`'s ancestry."""
    names = set(TK_INSTANCE_ATTRS)
    for base in cls.__mro__:
        if base.__module__.startswith("tkinter"):
            names.update(vars(base))
    return names


def project_modules():
    """(dotted module name, file) for every module of the app's package."""
    for path in sorted(glob.glob(os.path.join(ROOT, "saga_pro", "**", "*.py"), recursive=True)):
        rel = os.path.relpath(path, ROOT)[:-3].replace(os.sep, ".")
        if not rel.endswith("__init__"):
            yield rel, path


class TkNameTests(unittest.TestCase):
    def test_widget_subclasses_do_not_shadow_tkinter_attributes(self):
        problems, checked = [], 0
        for name, path in project_modules():
            module = importlib.import_module(name)
            with open(path, encoding="utf-8") as f:
                tree = ast.parse(f.read(), path)
            class_nodes = {n.name: n for n in tree.body if isinstance(n, ast.ClassDef)}
            for cls_name, cls in inspect.getmembers(module, inspect.isclass):
                if cls.__module__ != name or not issubclass(cls, tk.Misc) or cls_name not in class_nodes:
                    continue
                checked += 1
                reserved = tk_names(cls)
                for node in ast.walk(class_nodes[cls_name]):
                    if (isinstance(node, ast.Attribute) and isinstance(node.ctx, ast.Store)
                            and isinstance(node.value, ast.Name) and node.value.id == "self"
                            and node.attr in reserved):
                        problems.append(f"{name}.py:{node.lineno} {cls_name} sets self.{node.attr}")
        self.assertGreater(checked, 10, "found too few widget classes: is the scan still working?")
        self.assertEqual(problems, [], "these overwrite tkinter internals; rename them:\n" + "\n".join(problems))

    def test_the_scan_catches_the_old_bugs(self):
        class Broken(tk.Canvas):
            pass
        reserved = tk_names(Broken)
        for attr in ("_w", "_root", "_name", "bind", "children", "master", "_configure"):
            self.assertIn(attr, reserved)
        self.assertNotIn("_width", reserved)
        self.assertNotIn("_dialog_parent", reserved)


if __name__ == "__main__":
    unittest.main()
