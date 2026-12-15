#  SPDX-License-Identifier: GPL-2.0-or-later
#
#  Where the device's data updater keeps its packs.
#
#  makerplane-data's updater (pyefis_data.config) installs each pack kind at
#  <data root>/<kind>/current/<file>. The data root is the updater's, read
#  from the config it keeps: `root:` in data.yaml, ~/makerplane-data when the
#  file or the key is missing, so a moved root moves every pack with it
#  (AER-7919). Readers: compute's magvar (magmodel, MAGVAR2) and flightplan's
#  RAIM prediction (gnss, RAIM3). A reader finds its file with pack_path and
#  notices a new one with pack_stamp, so every pack kind is found and
#  re-read by the same rule.

import os

DATA_CONFIG = "~/.makerplane/pyefis/data.yaml"
DATA_ROOT_DEFAULT = "~/makerplane-data"


def data_root():
    """The updater's data root, read as the updater reads it: `root:` from
    its data.yaml when that is a string, else the default.  An unreadable
    file gives the default, as it does for the updater."""
    import yaml

    root = DATA_ROOT_DEFAULT
    try:
        with open(os.path.expanduser(DATA_CONFIG), encoding="utf-8") as f:
            data = yaml.safe_load(f) or {}
        if isinstance(data, dict) and isinstance(data.get("root"), str):
            root = data["root"]
    except Exception:
        pass
    return os.path.expanduser(root)


def pack_path(relpath, override=None):
    """The pack file to read: `override` if configured, else `relpath`
    (`<kind>/current/<file>`) under the updater's data root.  The file may
    not exist; then there is no pack."""
    if override:
        return os.path.expanduser(override)
    return os.path.join(data_root(), relpath)


def pack_stamp(path):
    """What changes when the updater installs a new pack: the file `current`
    resolves to, and its mtime and size.  None when there is no file."""
    if path is None:
        return None
    try:
        st = os.stat(path)
    except OSError:
        return None
    return (os.path.realpath(path), st.st_mtime_ns, st.st_size)
