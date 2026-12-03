#  Copyright (c) 2018 Phil Birkelbach
#
#  This program is free software; you can redistribute it and/or modify
#  it under the terms of the GNU General Public License as published by
#  the Free Software Foundation; either version 2 of the License, or
#  (at your option) any later version.
#
#  This program is distributed in the hope that it will be useful,
#  but WITHOUT ANY WARRANTY; without even the implied warranty of
#  MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
#  GNU General Public License for more details.
#
#  You should have received a copy of the GNU General Public License
#  along with this program; if not, write to the Free Software
#  Foundation, Inc., 59 Temple Place - Suite 330, Boston, MA 02111-1307, USA.

import unittest

# import string
# import io
import os
import subprocess
import sys
import threading

# import fixgw
# import fixgw.server
from tests.waiting import wait_until


class TestProcess(unittest.TestCase):

    def setUp(self):
        pass

    def test_MinimalSuccess(self):
        """Minimal Process start/stop test"""
        p = subprocess.Popen(
            [
                sys.executable,
                "fixGw.py",
                "--debug",
                "--config-file",
                "tests/config/minimal.yaml",
            ],
            stderr=subprocess.PIPE,
            text=True,
            # main_setup() exits 0 at once when INVOCATION_ID says systemd
            # started it without "auto start"; a CI runner under systemd
            # sets it, and then nothing here would be tested.
            env={k: v for k, v in os.environ.items() if k != "INVOCATION_ID"},
        )
        log = []

        def drain():
            for line in p.stderr:
                log.append(line)

        reader = threading.Thread(target=drain, daemon=True)
        reader.start()
        # main_setup() installs the SIGTERM handler, then run() logs this
        # (--debug) before it starts the plugins.  A SIGTERM before the
        # handler kills the process with -15 instead of a clean exit.
        try:
            wait_until(
                lambda: p.poll() is not None
                or any("Attempting to start plugin" in line for line in log),
                timeout=30,
                message="the gateway to start its plugins",
            )
            early_exit = p.poll()
        finally:
            p.terminate()
            x = p.wait()
            reader.join(5)
            p.stderr.close()
        self.assertIsNone(early_exit, "the gateway exited before starting its plugins:\n" + "".join(log))
        self.assertEqual(x, 0, "".join(log))

    def tearDown(self):
        pass


if __name__ == "__main__":
    unittest.main()
