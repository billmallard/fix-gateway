"""The glass ND button (pyEfis buttons/map-nd.yaml) in each look NDNUP1
gives it, drawn offscreen by pyEfis's own Button class on pyEfis's
in-memory test database.  The configurator's map tab has no ND button (it
is on the map-controls test screen), so this is the button file under
test, not a bench frame.  Run with a pyEfis checkout of the NDNUP1 branch:

    QT_QPA_PLATFORM=offscreen PYTHONPATH=<pyEfis>:<pyEfis>/src \\
        python3 button_looks.py <pyEfis> <out.png>
"""

import os
import sys
from unittest import mock

import tests.mock_db.client
import tests.mock_db.scheduler

sys.modules["pyavtools.fix.client"] = tests.mock_db.client
sys.modules["pyavtools.scheduler"] = tests.mock_db.scheduler

from PyQt6.QtCore import Qt  # noqa: E402
from PyQt6.QtGui import QColor, QFont, QImage, QPainter  # noqa: E402
from PyQt6.QtWidgets import QApplication, QWidget  # noqa: E402

import pyavtools.fix as fix  # noqa: E402
import pyefis.hmi as hmi  # noqa: E402
from pyefis.instruments import button  # noqa: E402

root, out = sys.argv[1], sys.argv[2]
app = QApplication([])
fix.initialize({"main": {"FixServer": "localhost", "FixPort": "3490"}})
fix.db.define_item("TSBTN167", "Touch Button", "bool", None, None, "", 0, "")
for key, hi in (("MAPNDMODE", 3), ("MAPORIENT", 2)):
    fix.db.define_item(key, key, "int", 0, hi, "index", 0, "")
for key, v in (("TSBTN167", False), ("MAPNDMODE", 0), ("MAPORIENT", 0)):
    fix.db.set_value(key, v)
    fix.db.get_item(key).bad = fix.db.get_item(key).fail = False
hmi.initialize({"main": {"nodeID": 1}})

parent = QWidget()
parent.screenName = "MAP"
parent.parent = mock.Mock()
parent.parent.nodeID = 1
w = button.Button(parent, config_file=os.path.join(
    root, "src/pyefis/config/buttons/map-nd.yaml"))
parent.resize(180, 100)
w.setGeometry(10, 10, 160, 80)
parent.show()
w.show()

looks = [(0, 1, "TRK UP"), (0, 2, "TRK UP"), (0, 0, "TRK UP"),
         (1, 1, "N UP"), (1, 2, "N UP"), (1, 0, "N UP")]
cell_w, cell_h, cap = 180, 100, 24
sheet = QImage(cell_w * 3, (cell_h + cap) * 2, QImage.Format.Format_RGB32)
sheet.fill(QColor("#000000"))
p = QPainter(sheet)
p.setFont(QFont("DejaVu Sans", 11))
for i, (orient, mode, word) in enumerate(looks):
    for key, v in (("MAPORIENT", orient), ("MAPNDMODE", mode)):
        item = fix.db.get_item(key)
        item.value = v
        item.output_value()
    app.processEvents()
    x, y = (i % 3) * cell_w, (i // 3) * (cell_h + cap)
    p.setPen(QColor("#ffffff"))
    p.drawText(x + 8, y + 17, "{}, ND {}".format(word, mode))
    p.drawImage(x, y + cap, parent.grab().toImage())
    print(word, mode, w._button.text(), w._style["fg"].name())
p.end()
sheet.save(out)
