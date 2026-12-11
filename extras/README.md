The extras folder contains systemd unit files and scripts useful to automatically start fixgateway.

`journald-aerocommons.conf` caps the systemd journal at 200 MB on disk and
50 MB in RAM, so a runaway log cannot fill the root filesystem. journald
settings are system-wide, so it is a drop-in rather than part of the service
unit; the install commands are at the top of the file. Install it on any box
that runs fixgateway or pyEfis under systemd.
