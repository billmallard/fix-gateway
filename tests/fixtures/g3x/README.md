# G3X Touch reference header

`g3x_touch_header.csv` is rows 2 and 3 of a published Garmin G3X Touch data
log, verbatim: the display names with units, and the short column keys. The
G3X CSV export (`fixgw/plugins/data_recorder/g3x.py`, BRF55) is tested
against it.

- Source: `example_logs/log_20240314_112415_EDLD.csv` in
  [moonymango/enmovito](https://github.com/moonymango/enmovito) at commit
  `a7aa31dd504a8c0611c293ffa7f82d3ae6f4df98`, Apache License 2.0.
- The log's first line, left out here because it names a real airframe,
  reads `#airframe_info,log_version="1.00",log_content_version="1.02",product="GDU 460",...`
  with the fields `log_version`, `log_content_version`, `product`,
  `aircraft_ident`, `unit_software_part_number`, `software_version`,
  `system_id`, `unit`, `airframe_hours`, `engine_hours` and `engine_cycles`.
  The data rows are left out too.
- The repository's other logs from the same airframe carry the same two
  rows, byte for byte.

To fetch it again:

    gh api repos/moonymango/enmovito/contents/example_logs/log_20240314_112415_EDLD.csv?ref=a7aa31dd504a8c0611c293ffa7f82d3ae6f4df98 \
        -H "Accept: application/vnd.github.raw" | sed -n 2,3p
