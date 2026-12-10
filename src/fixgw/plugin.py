#!/usr/bin/env python

#  Copyright (c) 2014 Phil Birkelbach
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

#  This class is the base class that should be used for all plugins in the
#  system


import fixgw.database as database
import logging
import fixgw.quorum as quorum
import queue
import threading
import weakref

jobQueue = queue.Queue()

# The merged preferences.yaml and preferences.yaml.custom, set by the server
# before any plugin loads, for a plugin that reads a top-level preference.
preferences = {}


class PluginFail(Exception):
    pass


# The plugins start() has run on, so the thread excepthook can name the plugin
# whose worker died.  Without the hook the traceback reaches stderr only, with
# no plugin name, and nothing in the log (BUS1, AER-6931).
_started = weakref.WeakSet()
# start() adds on the main thread while a worker's hook may be reading.
_started_lock = threading.Lock()
_default_excepthook = None


def _thread_owner(thread):
    with _started_lock:
        started = list(_started)
    for each in started:
        if getattr(each, "thread", None) is thread:
            return each
    return None


def _excepthook(args):
    owner = _thread_owner(args.thread)
    if owner is None or args.exc_type is SystemExit:
        _default_excepthook(args)
        return
    owner.log.error(
        "Plugin {0}: worker thread died: {1!r}".format(owner.name, args.exc_value),
        exc_info=(args.exc_type, args.exc_value, args.exc_traceback),
    )


def _install_excepthook():
    # Again at each start(), in case something replaced the hook since.
    global _default_excepthook
    if threading.excepthook is not _excepthook:
        _default_excepthook = threading.excepthook
        threading.excepthook = _excepthook


# This is the base class for all plugin objects.  Every plugin should
# inherit this class and override at least the run function.  See the
# skel.py file in the plugins directory for a basic example.
#
# A plugin with one worker loop can leave run() and stop() to the base
# instead: it overrides loop_body(), which the worker calls until shutdown,
# and worker_setup() if it has work to do before the first pass.  The base
# starts the worker as self.thread, and stop() sets self.stopping, joins the
# worker and raises PluginFail if it outlives join_timeout.  A PluginFail
# raised in either hook logs its message and ends the worker; any other
# exception ends it through the thread excepthook.  Either way is_running()
# turns False.  dynon, gpsd and shadin are the pattern (BUS1, AER-6931).
class PluginBase(object):
    join_timeout = 1.0

    def __init__(self, name, config, config_meta):
        self.name = name
        self.log = logging.getLogger("fixgw." + name)
        self.log.info("Initializing")
        self.config = config
        self.config_meta = config_meta
        self.log.debug("Config: " + str(self.config))

        self.running = False
        self.quorum = quorum
        self.stopping = threading.Event()

    def start(self):
        self.log.info("Starting")
        _install_excepthook()
        with _started_lock:
            _started.add(self)
        self.run()
        self.running = True

    def shutdown(self):
        self.stop()
        self.log.info("Stopping")
        self.running = False

    def quit(self):
        """Sends a job back to the main program to quit program"""
        jobQueue.put("QUIT")

    def is_running(self):
        # A plugin's worker can die while the plugin is still marked running,
        # so the worker's liveness is the answer when there is one.  44
        # plugins name their worker self.thread.
        if not self.running:
            return False
        is_alive = getattr(getattr(self, "thread", None), "is_alive", None)
        return bool(is_alive()) if callable(is_alive) else True

    def run(self):
        # Only a plugin on the template method gets a worker.  A plugin
        # that overrides run() starts its own thread and does not call this
        # one: the rpi_* plugins did, and so never started (RPIRUN1, PSET2).
        if type(self).loop_body is PluginBase.loop_body:
            raise NotImplementedError(
                "{0}: override run() or loop_body()".format(type(self).__module__)
            )
        self.thread = threading.Thread(
            target=self._work, name="fixgw." + self.name
        )
        self.thread.start()

    def stop(self):
        self.stopping.set()
        thread = getattr(self, "thread", None)
        if thread is None or not thread.is_alive():
            return
        thread.join(self.join_timeout)
        if thread.is_alive():
            raise PluginFail

    def worker_setup(self):
        pass

    def loop_body(self):
        raise NotImplementedError

    def _work(self):
        try:
            self.worker_setup()
            while not self.stopping.is_set():
                self.loop_body()
        except PluginFail as e:
            self.log.error(str(e))

    def db_read(self, key):
        return database.read(key)

    def db_write(self, key, value):
        database.plugin_write(key, value)

    def db_list(self):
        return database.listkeys()

    # TODO: Get rid of this.  Bad form to access the item directly
    def db_get_item(self, key):
        return database.get_raw_item(key)

    def db_callback_add(self, key, function, udata=None):
        database.callback_add(self.name, key, function, udata)

    def db_callback_del(self, key, function, udata=None):
        database.callback_del(self.name, key, function, udata)

    # This method should be reimplemented in the child class
    # It should return a dictionary of status information
    def get_status(self):
        return None
