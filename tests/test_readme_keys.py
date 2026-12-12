# BRF50 (fix-gateway#467): the README's Parameter Database table names keys a
# builder will type into a configuration, so every key in it must be one the
# shipped database defines. The `database` fixture loads the shipped
# database.yaml, which expands templated keys (TACHe, CHTec) as the gateway does.
import re
from pathlib import Path

README = Path("README.md")


def readme_table_keys():
    text = README.read_text()
    section = text.split("## Parameter Database", 1)[1].split("\n## ", 1)[0]
    rows = [line for line in section.splitlines() if line.startswith("|")]
    return [key for row in rows for key in re.findall(r"`([^`]+)`", row)]


def test_readme_table_has_keys():
    assert len(readme_table_keys()) > 20


def test_readme_names_only_catalog_keys(database):
    known = set(database.listkeys())
    missing = [key for key in readme_table_keys() if key not in known]
    assert not missing, "README.md names keys the database does not define: {}".format(
        ", ".join(missing))
