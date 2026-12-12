#!/usr/bin/env python

#  Copyright (c) 2016 Phil Birkelbach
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
#  Foundation, Inc., 59 Temple Place - Suite 330, Boston, MA 02111-1307,
#  USA.import plugin

# This plugin is the implementation of the Net-FIX protocol.  Right now
# The ASCII version of the protocol is the only one that is implemented

import threading
import socket
import queue
from collections import OrderedDict
from collections import defaultdict
from collections import deque
import json
import re
import fixgw.plugin as plugin
import fixgw.status as status
import fixgw.netfix as netfix
from fixgw.netfix import wire
from fixgw.plugins.stratux import nexrad, weather
import time

# Track where data came from to prevent loops
client_block = defaultdict(set)

# The station a weather request may name: an identifier as FIS-B text carries
# it (KSCK, SCK, PHNL).  It is echoed in the reply, so nothing else is let in.
WEATHER_STATION_RE = re.compile(r"^[0-9A-Z]{2,5}$")

# Messages a client's send queue holds before the client is dropped, unless
# the config sets send_queue_size. A value sentence is under 100 bytes, so a
# full queue of them is under 1 MB.
DEFAULT_SEND_QUEUE_SIZE = 10000


# This holds the data and functions that are needed by both connection threads.
class Connection(object):

    def __init__(self, parent, conn, addr, on_drop=None):
        self.parent = parent  # This should point to the plugin object
        self.conn = conn
        self.addr = addr
        self.log = parent.log
        # Bounded, so a client that stops reading cannot grow the gateway's
        # memory without limit (BRF35). The queue is filled from every
        # subscribed key's writer thread, so nothing may block on it: send()
        # never waits, and a full queue drops the client instead.
        self.queue_size = (
            int(parent.config["send_queue_size"])
            if ("send_queue_size" in parent.config)
            and parent.config["send_queue_size"]
            else DEFAULT_SEND_QUEUE_SIZE
        )
        self.queue = queue.Queue(maxsize=self.queue_size)
        self.on_drop = on_drop
        self.dropped = False
        self.closing = threading.Event()
        self._drop_lock = threading.Lock()
        self.buffer_size = (
            int(parent.config["buffer_size"])
            if ("buffer_size" in parent.config) and parent.config["buffer_size"]
            else 1024
        )
        self.subscriptions = set()
        # The key this connection is writing right now, or None. Its own
        # write must not echo back to it, but only that key: a plugin can
        # answer synchronously inside the same db_write (the flightplan
        # engine writes FPLCMDACK from its FPLCMD callback), and a boolean
        # here was consumed by that answer instead of the echo, so the
        # writer never saw its own ack (AER-812). Held only for the
        # duration of the synchronous write -- see _write_inhibited.
        self.output_inhibit = None

    def send(self, data):
        """Queue *data* for the send thread. Never blocks: a full queue
        means the client has stopped reading, and it is dropped."""
        if self.dropped:
            return
        try:
            self.queue.put_nowait(data)
        except queue.Full:
            self.drop()

    def drop(self):
        """Disconnect a client that has stopped reading. Shutting the
        socket down ends the receive thread's recv(), which cleans up as
        for any disconnect, and fails a send thread stuck in sendall(). The
        client sees an orderly close."""
        with self._drop_lock:
            if self.dropped:
                return
            self.dropped = True
        self.log.warning(
            "Dropping client {0} port {1}: it stopped reading and its send "
            "queue is full ({2} messages)".format(
                self.addr[0], self.addr[1], self.queue_size
            )
        )
        if self.on_drop is not None:
            self.on_drop()
        self.signal_exit()
        try:
            self.conn.shutdown(socket.SHUT_RDWR)
        except Exception as e:
            self.log.debug("Problem shutting down connection - {0}".format(e))

    def signal_exit(self):
        """Tell the send thread to exit, without blocking on a full queue.
        What is queued ahead of the sentinel is still sent. If the sentinel
        does not fit, the send thread sees `closing` after the next message
        it takes instead."""
        try:
            self.queue.put_nowait("exit")
        except queue.Full:
            self.closing.set()

    # This sends a standard Net-FIX value update message to the queue.
    def __send_value(self, id, value):
        self.send(wire.server_sentence(id, value).encode())

    def __send_report(self, id):
        try:
            x = self.parent.db_get_item(id)
            if not x:
                raise KeyError
            a = ""
            for each in x.aux:
                if len(a) > 0:
                    a = a + ","
                a = a + each
            s = "@q{0};{1};{2};{3};{4};{5};{6};{7}\n".format(
                id, x.description, x.typestring, x.min, x.max, x.units, x.tol, a
            )
            self.send(s.encode())
        except KeyError:
            self.send("@q{0}!001\n".format(id).encode())

    def __send_list(self):
        keys = self.parent.db_list()
        msgs = []
        index = 0
        s = ""

        for each in keys:
            # TODO Use Buffer size
            if len(s) + len(each) > self.buffer_size - 20:
                msgs.append(s)
                s = ""
            if len(s) > 0:
                s = s + ","
            s = s + each
        msgs.append(s)

        count = len(keys)
        current = 0
        for message in msgs:
            self.send("@l{0};{1};{2}\n".format(count, current, message).encode())
            current += len(message.split(","))

    def __server_specific(self, d):
        if d == "status":
            s = json.dumps(status.get_dict())
            self.send("@xstatus;{}\n".format(s).encode())
        elif d == "kill":
            self.send("@xkill\n".encode())
            self.parent.quit()
        elif d == "weather" or d.startswith("weather;"):
            self.__weather(d[len("weather;"):])
        elif d == "nexrad" or d.startswith("nexrad;"):
            self.__nexrad(d[len("nexrad;"):])
        elif d == "stations" or d.startswith("stations;"):
            self.__stations(d[len("stations"):])
        else:
            self.send("@x{}!001\n".format(d).encode())

    # FIS-B text weather for one station (AER-5936).  The reply is JSON on one
    # line: json.dumps escapes the line breaks in a TAF or a TFR, and a ';' in
    # the text is inside the JSON, after the last field separator, so the
    # line protocol carries both unchanged (AER-5626 was a ';' in a value).
    def __weather(self, station):
        station = station.strip().upper()
        if not WEATHER_STATION_RE.match(station):
            self.send("@xweather;{}!003\n".format(station).encode())
            return
        reply = weather.station_reply(station, time.time())
        if reply is None:
            # No stratux plugin with fisb: true is running: say so, rather
            # than answer an empty list that reads as "no weather here".
            self.send("@xweather;{}!005\n".format(station).encode())
            return
        s = json.dumps(reply, separators=(",", ":"))
        self.send("@xweather;{};{}\n".format(station, s).encode())

    # The NEXRAD mosaic blocks in a box (AER-7012), JSON on one line as for
    # weather.  The box is echoed as it was sent, in the reply and in an
    # error, so a client matches either to its request.
    def __nexrad(self, box):
        parsed = nexrad.parse_box(box)
        if parsed is None:
            self.send("@xnexrad;{}!003\n".format(box).encode())
            return
        reply = nexrad.box_reply(parsed, time.time())
        if reply is None:
            self.send("@xnexrad;{}!005\n".format(box).encode())
            return
        s = json.dumps(reply, separators=(",", ":"))
        self.send("@xnexrad;{};{}\n".format(box, s).encode())

    # Every station with a current METAR and its flight category (WXD5,
    # AER-7106), JSON on one line as for weather.  It takes no argument: FIS-B
    # METARs carry no position, so there is no box to filter by.
    def __stations(self, arg):
        if arg:
            self.send("@xstations!003\n".encode())
            return
        reply = weather.station_list_reply(time.time())
        if reply is None:
            self.send("@xstations!005\n".encode())
            return
        s = json.dumps(reply, separators=(",", ":"))
        self.send("@xstations;{}\n".format(s).encode())

    def __flag(self, d):
        a = d.split(";")
        try:
            item = self.parent.db_get_item(a[0])
        except KeyError:
            self.send("@f{0}!001\n".format(d[0]).encode())
            return
        if a[1] not in ["a", "f", "b", "s", "o"]:
            self.send("@f{0}!002\n".format(d[0]).encode())
            return
        if a[2] not in ["1", "0"]:
            self.send("@f{0}!003\n".format(d[0]).encode())
            return
        bit = a[2] == "1"
        if a[1] == "a":
            item.annunciate = bit
        elif a[1] == "o":
            item.old = bit
        elif a[1] == "b":
            item.bad = bit
        elif a[1] == "f":
            item.fail = bit
        elif a[1] == "s":
            item.secfail = bit
        self.send("@f{0}\n".format(d).encode())

    # This is a command that simply writes the value.  It does not change the
    # flags like the normal data write sentence would.  It also has a return
    # value.
    def __writeValue(self, d):
        a = d.split(";")
        if len(a) < 2:
            self.send("@w{0}!003\n".format(a[0]).encode())
            return
        try:
            # Track inputs so we do not send back to same client
            client_block[self.addr[0]].add(a[0])
            self._write_inhibited(a[0], a[1])
        except KeyError:
            self.send("@w{0}!001\n".format(a[0]).encode())
            return
        except ValueError:
            self.send("@w{0}!003\n".format(a[0]).encode())
            return

        # An aux read is a bare value, and its reply carries no flags.
        val = self.parent.db_read(a[0])
        self.send(wire.server_sentence(a[0], val, "@w").encode())

    def handle_request(self, d):
        if not d:  # Empty line, nothing to do
            return
        if d[0] == "@":  # It's a command frame
            if len(d) < 2:  # Bare '@' with no command
                self.send("{}!004\n".format(d).encode())
                return
            if d[1] == "l":
                self.__send_list()
                return
            else:
                id = d[2:].strip()
            if d[1] == "r":
                try:
                    val = self.parent.db_read(id)
                    self.send(wire.server_sentence(id, val, "@r").encode())
                except KeyError:
                    self.send("@r{0}!001\n".format(id).encode())
            elif d[1] == "s":
                if id not in self.subscriptions:
                    try:
                        self.parent.db_callback_add(id, self.subscription_handler)
                        self.send("@s{0}\n".format(id).encode())
                        self.subscriptions.add(id)
                    except KeyError:
                        self.send("@s{0}!001\n".format(id).encode())
                else:  # Duplicate subscription
                    self.send("@s{0}!002\n".format(id).encode())

            elif d[1] == "u":
                try:
                    self.parent.db_callback_del(id, self.subscription_handler)
                    self.send("@u{0}\n".format(id).encode())
                    self.subscriptions.remove(id)
                except KeyError:
                    self.send("@u{0}!001\n".format(id).encode())
            elif d[1] == "q":
                self.__send_report(id)
            elif d[1] == "x":
                self.__server_specific(d[2:])
            elif d[1] == "f":
                self.__flag(d[2:])
            elif d[1] == "w":
                self.__writeValue(d[2:])
            else:  # Unknown command given
                self.send("{}!004\n".format(d).encode())

        else:  # If no '@' then it must be a value update
            try:
                try:
                    x = wire.split_data(d)
                except ValueError as e:
                    self.log.debug("{0} from {1}".format(e, self.addr[0]))
                    return
                # Omitted flags are assumed 0, as the spec says: `IAS;122.4`
                # writes with every flag clear (fix-gateway #128).
                item = self.parent.db_get_item(x[0])
                # A flag other than 0 or 1 leaves that flag as it is.
                sent = tuple(
                    bool(getattr(item, name)) if bit is None else bit
                    for bit, name in zip(
                        wire.client_flags(x[2] if len(x) > 2 else ""),
                        ("annunciate", "bad", "fail", "secfail"),
                    )
                )
                # Track inputs so we do not send back to same client
                client_block[self.addr[0]].add(x[0])
                # The value and its flags are one update, inside the echo
                # inhibit (AER-6386). Set one flag at a time, before the
                # value, and each change fires the callbacks outside the
                # inhibit: a plugin that reacts to the flag (the altitude
                # alerter on ALTSEL) gets the key published back to this
                # client with its PREVIOUS value, and the client takes that
                # as its copy, so its next step repeats this one.
                self._write_inhibited(x[0], (x[1],) + sent)
                self._send_changed_flags(x[0], sent)
            except Exception as e:
                # We pretty much ignore this stuff for now
                self.log.debug("Problem with input {0}: {1}".format(d.strip(), e))

    def _send_changed_flags(self, key, sent):
        """The write left *key*'s flags other than this client sent them: a
        plugin changed one inside the write (a new ALTSEL disarms the
        altitude alerter), and the inhibit kept that from this client. Send
        the key as it now is, once, so the client does not keep a flag the
        gateway has already changed. A client that is not subscribed to the
        key gets nothing, as before."""
        if key not in self.subscriptions:
            return
        now = self.parent.db_read(key)
        if (now[1], now[3], now[4], now[5]) != sent:
            self.__send_value(key, now)

    def _write_inhibited(self, key, value):
        """Write *key* for this client without echoing it back. Database
        callbacks run synchronously inside db_write, so the echo -- if the
        write produces one at all -- happens before this returns; clearing
        afterwards means a write that fires no callback cannot leave the
        inhibit armed to swallow a later, unrelated update."""
        self.output_inhibit = key
        try:
            self.parent.db_write(key, value)
        finally:
            self.output_inhibit = None

    # Callback function used for subscriptions
    def subscription_handler(self, id, value, udata):
        if id == self.output_inhibit:
            return
        self.__send_value(id, value)


# Two threads are started for each connection.  This one is for receiving the data
class ReceiveThread(threading.Thread):
    def __init__(self, co):
        super(ReceiveThread, self).__init__()
        self.co = co
        self.conn = co.conn
        self.addr = co.addr
        self.parent = co.parent  # This should point up to the Plugin Object
        self.running = True
        self.log = self.parent.log
        self.getout = False
        self.bsize = self.parent.thread.buffer_size
        self.msg_recv = 0

    def run(self):
        data = b""
        try:
            self.log.info(
                "Client connection from {0} port {1}".format(
                    str(self.addr[0]), str(self.addr[1])
                )
            )
            reader = wire.LineReader(
                lambda raw: self.log.debug("Bad Message from {0}".format(self.addr[0]))
            )
            while True:
                try:
                    data = self.conn.recv(self.bsize)
                except:
                    break  # Major error we'll just bail
                if not data:
                    break
                for d in reader.feed(data):
                    self.co.handle_request(d)
                    self.msg_recv += 1

            self.co.signal_exit()  # Signals the send thread to exit.
            self.parent.db_callback_del("*", self.co.subscription_handler, None)
            self.log.info(
                "Disconnected by {0} port {1}".format(
                    str(self.addr[0]), str(self.addr[1])
                )
            )
            self.running = False
        finally:
            self.conn.close()

    def stop(self):
        self.getout = True
        try:
            self.conn.shutdown(socket.SHUT_RDWR)
        except Exception as e:
            self.log.debug("Problem shutting down connection - {0}".format(e))


class SendThread(threading.Thread):
    def __init__(self, co):
        super(SendThread, self).__init__()
        self.co = co
        self.conn = co.conn
        self.addr = co.addr
        self.parent = co.parent  # This should point up to the Plugin Object
        self.running = True
        self.log = self.parent.log
        self.msg_sent = 0

    # All this does is watch the queue in the connection object and
    # send anything that it finds there to the socket connection
    def run(self):
        try:
            while True:
                data = self.co.queue.get()
                if data == "exit" or self.co.closing.is_set():
                    break
                try:
                    self.conn.sendall(data)
                except OSError as e:
                    # The client went away, or was dropped while this
                    # thread was blocked here.
                    self.log.debug("Send failed to {0}: {1}".format(self.addr[0], e))
                    break
                self.msg_sent += 1
            self.running = False
        finally:
            self.conn.close()

    def stop(self):
        self.co.signal_exit()


# This thread is responsible for starting and stopping the thread pairs that
#  represent connections.
class ServerThread(threading.Thread):
    def __init__(self, parent):
        super(ServerThread, self).__init__()
        self.getout = False  # indicator for when to stop
        self.parent = parent  # parent plugin object
        self.log = parent.log  # simplifies logging
        self.host = (
            parent.config["host"]
            if ("host" in parent.config) and parent.config["host"]
            else ""
        )
        self.port = (
            int(parent.config["port"])
            if ("port" in parent.config) and parent.config["port"]
            else 3490
        )
        self.timeout = (
            float(parent.config["timeout"])
            if ("timeout" in parent.config) and parent.config["timeout"]
            else 1.0
        )
        self.buffer_size = (
            int(parent.config["buffer_size"])
            if ("buffer_size" in parent.config) and parent.config["buffer_size"]
            else 1024
        )

        self.threads = []
        self.getout = False
        self.clients_dropped = 0
        self._dropped_lock = threading.Lock()

    def client_dropped(self):
        with self._dropped_lock:
            self.clients_dropped += 1

    def run(self):
        # Bind and listen once.  The socket used to be re-created after every
        # accept(), so a client connecting in the gap before the next bind()
        # was refused (fix-gateway #43).  The timeout only paces the getout
        # check and the thread maintenance below.
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        s.settimeout(self.timeout)
        try:
            s.bind((self.host, self.port))
            s.listen(5)
            while not self.getout:
                try:
                    conn, addr = s.accept()
                except socket.timeout:
                    # General thread maintainance
                    for each in list(self.threads):
                        # The receive thread will stop running when the client closes
                        # This shoudl stop the send thread and clean it all up.
                        if not each[0].running:
                            each[0].join()
                            each[1].stop()
                            each[1].join()
                            self.threads.remove(each)
                else:
                    co = Connection(self.parent, conn, addr, self.client_dropped)
                    receivethread = ReceiveThread(co)
                    sendthread = SendThread(co)

                    self.threads.append((receivethread, sendthread))
                    receivethread.start()
                    sendthread.start()
            try:
                s.shutdown(socket.SHUT_RDWR)
            except Exception as e:
                # For now just log the exception
                self.log.debug(e)
            for each in self.threads:
                each[0].stop()
                each[0].join()
                each[1].stop()
                each[1].join()
        finally:
            s.close()

    def stop(self):
        self.getout = True

    def get_status(self):
        d = OrderedDict({"Current Connections": len(self.threads)})
        d["Clients Dropped"] = self.clients_dropped
        for i, t in enumerate(self.threads):
            c = OrderedDict()
            c["Client"] = t[0].addr
            c["Messages Received"] = t[0].msg_recv
            c["Messages Sent"] = t[1].msg_sent
            # "Subscriptions":','.join(t[0].co.subscriptions)}
            c["Subscriptions"] = len(t[0].co.subscriptions)
            d["Connection {0}".format(i)] = c
        return d


class ClientThread(threading.Thread):

    def __init__(self, parent):
        super(ClientThread, self).__init__()
        self.getout = False  # indicator for when to stop
        self.parent = parent  # parent plugin object
        self.log = parent.log  # simplifies logging
        self.config = parent.config
        self.queue = deque()

        # Connect to each client here
        self.clients = []

        for c in self.config["clients"]:
            self.clients.append(netfix.Client(c["host"], c.get("port", 3490)))
            self.clients[-1].connect()

        for o in self.config["outputs"]:
            self.parent.db_callback_add(o.upper(), self.getOutputFunction(o.upper()))

    def run(self):
        while True:
            if self.getout:
                break
            # Do stuff here
            while len(self.queue) > 0:
                # Maybe a pause when exception?
                key = self.queue.popleft()
                for c in self.clients:
                    try:
                        # Block sending back to self
                        if key not in client_block[c.cthread.host]:
                            c.writeValue(key, self.parent.db_read(key)[0])
                        else:
                            # Remove the block since we just blocked it
                            client_block[c.cthread.host].discard(key)
                    except Exception as e:
                        if key not in self.queue:
                            self.queue.append(key)
                time.sleep(0.0001)
            # Limit how often we send data to other nodes
            time.sleep(0.2)

    def getOutputFunction(self, key):
        def outputCallback(fixkey, value, udata):
            if True in value[1:]:
                # This callback is likely only for old/fail etc we only care about the value itself
                # Maybe this could be improved in the future
                # But currently the goal is just sending the value and
                # preventing loops
                return
            if key not in self.queue:
                self.queue.append(key)

        return outputCallback

    def stop(self):
        self.getout = True
        for c in self.clients:
            c.disconnect()

    def get_status(self):
        connected = 0
        disconnected = 0
        for c in self.clients:
            if c.isConnected:
                connected += 1
            else:
                disconnected += 1
        d = OrderedDict({"Current Clients": connected + disconnected})
        d["Connected"] = connected
        d["Disonnected"] = disconnected

        return d


class Plugin(plugin.PluginBase):
    def __init__(self, name, config, config_meta):
        super(Plugin, self).__init__(name, config, config_meta)
        if config["type"] in ["server", "both"]:
            self.thread = ServerThread(self)
        if config["type"] in ["client", "both"]:
            self.client = ClientThread(self)
        if config["type"] not in ["server", "client", "both"]:
            raise ValueError("Must specify server. client or both")

    def run(self):
        if self.config["type"] in ["server", "both"]:
            self.thread.start()
        if self.config["type"] in ["client", "both"]:
            self.client.start()

    def stop(self):
        if self.config["type"] in ["server", "both"]:
            self.thread.stop()
            if self.thread.is_alive():
                self.thread.join(2.0)
        if self.config["type"] in ["client", "both"]:
            self.client.stop()
            if self.client.is_alive():
                self.client.join(2.0)
        if self.config["type"] == "both":
            if self.thread.is_alive() or self.client.is_alive():
                raise plugin.PluginFail
        elif self.config["type"] == "server":
            if self.thread.is_alive():
                raise plugin.PluginFail
        elif self.config["type"] == "client":
            if self.client.is_alive():
                self.client.join(2.0)

            # if self.thread.is_alive():
            #    raise plugin.PluginFail

    def get_status(self):
        return self.thread.get_status()
