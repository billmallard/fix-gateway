# AUD0 evidence: X-Plane's audio-panel datarefs

For `doc/audio_panel_keys.md` section 7 (AUD0, fix-gateway#391, board AER-7292).

`audio_datarefs.txt` is every audio-panel row in Laminar's dataref master list,
the file behind https://developer.x-plane.com/datarefs/. It was fetched on
2026-12-04 (3,553,727 bytes, sha256
`041fba76805a40ed2a11c90fbda528750c205a9179dfbe232fe88647d841d91b`): 6216
datarefs, newest `version_min` 12.4.4.

To regenerate:

    curl -sS -o datarefs.json \
      https://developer.x-plane.com/wp-content/plugins/datarefs-app/datarefs.json
    python3 extract_audio_datarefs.py datarefs.json > audio_datarefs.txt

The list changes as Laminar ships versions, so a later fetch may add rows. The
brief's claim that X-Plane has no intercom, isolation, passenger station,
squelch or VOX dataref came from a search of the whole list for those words
(and headset, mic and PTT). The only rows that search found that bear on audio
are `sim/cockpit/switches/PTT_ATC_or_intercom` and
`sim/operation/sound/radios_are_copilot`, both in the file.

Nothing here was read from the bench sim. AUD1's bench session checks the
datarefs on the running X-Plane.
