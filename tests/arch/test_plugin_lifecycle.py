# BUS1 (AER-6931): the plugin worker ratchet.  PluginBase owns a plugin's
# worker thread through its template method; a plugin that still starts,
# stops and joins its own worker is on tests/arch/plugin_lifecycle_baseline.yaml,
# which only shrinks.  Static: nothing under plugins/ is imported.

import ast
import os

import yaml

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
PLUGINS = os.path.join(ROOT, "src", "fixgw", "plugins")
BASELINE = os.path.join(os.path.dirname(__file__), "plugin_lifecycle_baseline.yaml")


def joins_in_stop(cls):
    for node in cls.body:
        if isinstance(node, ast.FunctionDef) and node.name == "stop":
            return any(
                isinstance(n, ast.Call)
                and isinstance(n.func, ast.Attribute)
                and n.func.attr == "join"
                for n in ast.walk(node)
            )
    return False


def own_lifecycle(plugins_dir=PLUGINS):
    """Plugin modules whose PluginBase subclass joins a worker in its own stop()."""
    found = set()
    for dirpath, _dirs, files in os.walk(plugins_dir):
        for name in files:
            if not name.endswith(".py"):
                continue
            path = os.path.join(dirpath, name)
            with open(path) as f:
                tree = ast.parse(f.read(), path)
            for cls in tree.body:
                if (
                    isinstance(cls, ast.ClassDef)
                    and any(ast.unparse(b).endswith("PluginBase") for b in cls.bases)
                    and joins_in_stop(cls)
                ):
                    found.add(os.path.relpath(path, plugins_dir).replace(os.sep, "/"))
    return found


def baseline():
    with open(BASELINE) as f:
        return set(yaml.safe_load(f)["own_lifecycle"])


def test_no_new_plugin_owns_its_worker_lifecycle():
    new = sorted(own_lifecycle() - baseline())
    assert not new, (
        "\nThese plugins start, stop and join their own worker. Override "
        "loop_body() (and worker_setup()) on PluginBase instead, as dynon, "
        "gpsd and shadin do:\n" + "\n".join(new)
    )


def test_the_baseline_only_shrinks():
    gone = sorted(baseline() - own_lifecycle())
    assert not gone, (
        "\nThese plugins no longer join their own worker; take them off "
        "tests/arch/plugin_lifecycle_baseline.yaml:\n" + "\n".join(gone)
    )


def test_the_scanner_sees_a_hand_rolled_worker(tmp_path):
    (tmp_path / "rolled.py").write_text(
        "import fixgw.plugin as plugin\n"
        "class Plugin(plugin.PluginBase):\n"
        "    def stop(self):\n"
        "        self.thread.join(1.0)\n"
    )
    (tmp_path / "templated.py").write_text(
        "import fixgw.plugin as plugin\n"
        "class Plugin(plugin.PluginBase):\n"
        "    def loop_body(self):\n"
        "        pass\n"
    )
    assert own_lifecycle(str(tmp_path)) == {"rolled.py"}


def test_the_migrated_plugins_are_off_the_list():
    assert not {"dynon/__init__.py", "gpsd/__init__.py", "shadin/__init__.py"} & baseline()
