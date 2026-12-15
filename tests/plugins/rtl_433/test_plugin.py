import pytest
import fixgw.plugins.rtl_433
from collections import namedtuple
import yaml
import json
import logging

from tests.waiting import wait_until


def test_plugin_startup(plugin):
    """Test that the plugin starts correctly and assigns a PID."""
    status = plugin.pl.get_status()
    # print(plugin.pl.get_status())
    assert (
        status["rtl_433 pid"] == 99999
    )  # is not None, "rtl_433 process did not start"
    assert status["rtl_433 starts"] == 1


def test_start_rtl_called_correctly(plugin, rtl_433_config):
    """Verify that start_rtl_433 is called with correct parameters."""

    # Verify start_rtl_433 was called with expected params using default configuration
    expected_device = plugin.config["rtl_device"]
    expected_frequency = plugin.config["frequency"]
    expected_decoders = [sensor["decoder"] for sensor in plugin.config["sensors"]]

    plugin.mock_popen.assert_called_once_with(
        [
            "rtl_433",
            "-d",
            "0",
            "-f",
            "433920000",
            "-F",
            "json",
            "-M",
            "protocol",
            "-R",
            "203",
        ],
        stdout=-1,
        stderr=-1,
        text=True,
        bufsize=1,
    )


def test_data_processing(plugin, database):
    """Simulate rtl_433 JSON input and verify correct fixid values are written to the database."""
    plugin.rtl_queue.put(
        json.dumps(
            {
                "protocol": 203,
                "model": "Test",
                "id": 12345,
                "pressure_kPa": 150,
                "temperature_C": 30,
                "battery_V": 2.5,
            }
        )
        + "\n"
    )

    # TIREB1 is the last mapping the reader writes for a message
    wait_until(
        lambda: database.read("TIREB1")[0] == 1,
        message="the reader to write the first message (TIREB1 = 1, battery OK)",
    )
    # Verify database updates
    assert database.read("TIREP1")[0] == pytest.approx(150 * 0.145032632, 0.1)
    assert database.read("TIRET1")[0] == (30 - 40)  # Temperature offset applied
    assert database.read("TIREB1")[0] == 1  # Battery voltage > 2.0 should set to 1 (OK)
    plugin.rtl_queue.put(
        json.dumps(
            {
                "protocol": 203,
                "model": "Test",
                "id": 12345,
                "pressure_kPa": 250,
                "temperature_C": 20,
                "battery_V": 1.5,
            }
        )
        + "\n"
    )
    wait_until(
        lambda: database.read("TIREB1")[0] == 0,
        message="the reader to write the second message (TIREB1 = 0, battery low)",
    )
    assert database.read("TIREP1")[0] == pytest.approx(250 * 0.145032632, 0.1)
    assert database.read("TIRET1")[0] == (20 - 40)  # Temperature offset applied
    assert database.read("TIREB1")[0] == 0  # Battery voltage > 2.0 should set to 1 (OK)
    assert plugin.pl.get_status()["Devices Seen"]["203/Test/12345"] == 2

    # Verify wrong protocol is detected
    plugin.rtl_queue.put(
        json.dumps(
            {
                "protocol": 204,
                "model": "Test",
                "id": 12345,
                "pressure_kPa": 270,
                "temperature_C": 20,
                "battery_V": 1.5,
            }
        )
        + "\n"
    )

    # The reader counts the device before it rejects the protocol
    wait_until(
        lambda: "204/Test/12345" in plugin.pl.get_status()["Devices Seen"],
        message="the reader to count the protocol-204 device",
    )
    assert database.read("TIREP1")[0] == pytest.approx(250 * 0.145032632, 0.1)

    # testing a branch where json does not hav pressure_kPa
    plugin.rtl_queue.put(
        json.dumps(
            {
                "protocol": 203,
                "model": "Test",
                "id": 12345,
                "pressure_PSI": 200,
                "temperature_C": 20,
                "battery_V": 1.5,
            }
        )
        + "\n"
    )

    wait_until(
        lambda: plugin.pl.get_status()["Devices Seen"]["203/Test/12345"] == 3,
        message="the reader to count the third 203/Test/12345 message",
    )
    assert plugin.pl.get_status()["Devices Seen"]["203/Test/12345"] == 3


def test_plugin_shutdown(plugin):
    """Ensure that rtl_433 is properly terminated on shutdown."""
    plugin.pl.stop()
    wait_until(
        lambda: plugin.pl.status["rtl_433 pid"] is None,
        message="rtl_433 process to terminate (pid cleared)",
    )


def test_plugin_shutdown_failure(plugin):
    """Ensure that rtl_433 is raises exception if it takes too long to stop."""
    plugin.fail_event.set()
    with pytest.raises(Exception) as excinfo:
        plugin.pl.stop()


def test_restart_rtl_433_after_failure(plugin, database, caplog):

    assert plugin.pl.get_status()["rtl_433 pid"] == 99999
    psi = database.read("TIREP1")[0]

    with caplog.at_level(logging.WARNING):
        plugin.fail_event.set()
        plugin.rtl_queue.put(
            json.dumps(
                {
                    "protocol": 203,
                    "id": 12345,
                    "pressure_kPa": 200,
                    "temperature_C": 20,
                    "battery_V": 2.0,
                }
            )
            + "\n"
        )
        wait_until(
            lambda: "rtl_433 exited unexpectedly. Restarting..." in caplog.text,
            message="the plugin to log that rtl_433 exited and restart it",
        )

    plugin.fail_event.clear()
    # The restarted rtl_433 hands the reader the message queued above.
    wait_until(
        lambda: database.read("TIREP1")[0] != psi,
        message="the restarted rtl_433's message to land in TIREP1",
    )

    # Send extra message for a sensor we do not care about
    # To cover a branch
    plugin.rtl_queue.put(
        json.dumps(
            {"id": 88888888, "pressure_kPa": 200, "temperature_C": 20, "battery_V": 2.0}
        )
        + "\n"
    )
    wait_until(
        lambda: "None/unknown/88888888" in plugin.pl.get_status()["Devices Seen"],
        message="the reader to count the unmapped sensor's message",
    )
    assert psi != database.read("TIREP1")[0]
