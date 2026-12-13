#  SPDX-License-Identifier: GPL-2.0-or-later
#
#  Where the device's data updater keeps its packs.
#
#  makerplane-data's updater (pyefis_data.config) installs each pack kind at
#  <data root>/<kind>/current/<file>. The data root is the updater's, read
#  from the config it keeps: `root:` in data.yaml, ~/makerplane-data when the
#  file or the key is missing, so a moved root moves every pack with it
#  (AER-7919). Readers: compute's magvar (magmodel, MAGVAR2) and flightplan's
#  RAIM prediction (gnss, RAIM3).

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
