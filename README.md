# Repository Coverage

[Full report](https://htmlpreview.github.io/?https://github.com/billmallard/fix-gateway/blob/python-coverage-comment-action-data/htmlcov/index.html)

| Name                                                             |    Stmts |     Miss |   Branch |   BrPart |   Cover |   Missing |
|----------------------------------------------------------------- | -------: | -------: | -------: | -------: | ------: | --------: |
| src/fixgw/\_\_init\_\_.py                                        |        1 |        0 |        0 |        0 |    100% |           |
| src/fixgw/airdata.py                                             |       24 |        0 |        6 |        0 |    100% |           |
| src/fixgw/autopilot.py                                           |      138 |        0 |       26 |        1 |     99% |247-\>exit |
| src/fixgw/autopilot\_names.py                                    |       24 |        0 |        8 |        0 |    100% |           |
| src/fixgw/build.py                                               |       49 |        3 |       12 |        1 |     93% | 55, 74-75 |
| src/fixgw/cfg.py                                                 |      262 |        1 |      142 |        2 |     99% |181-\>183, 203 |
| src/fixgw/client/\_\_init\_\_.py                                 |       52 |        6 |       22 |        5 |     85% |35, 82, 94, 95-\>98, 99-101, 109 |
| src/fixgw/client/command.py                                      |      167 |      118 |       52 |        4 |     27% |26-38, 52-83, 89, 93-98, 102-113, 121-148, 174-186, 191-204, 208-215, 219, 223, 226 |
| src/fixgw/client/common.py                                       |       49 |       36 |       24 |        4 |     26% |28-52, 54-60, 63-\>75, 68-72 |
| src/fixgw/client/connection.py                                   |        6 |        2 |        0 |        0 |     67% |     29-30 |
| src/fixgw/client/dbItemDialog.py                                 |      149 |       75 |        6 |        2 |     49% |34-37, 47-58, 61-72, 92-108, 158-196 |
| src/fixgw/client/gui.py                                          |       24 |        8 |        2 |        1 |     65% | 36-44, 51 |
| src/fixgw/client/simulate.py                                     |        0 |        0 |        0 |        0 |    100% |           |
| src/fixgw/client/statusModel.py                                  |       44 |        9 |        4 |        1 |     79% |45-\>exit, 51-57, 70, 73 |
| src/fixgw/client/table.py                                        |       66 |       56 |        4 |        0 |     14% |28-32, 37-96, 99-102 |
| src/fixgw/client/ui/\_\_init\_\_.py                              |        0 |        0 |        0 |        0 |    100% |           |
| src/fixgw/client/ui/itemDialog\_ui.py                            |       40 |        0 |        0 |        0 |    100% |           |
| src/fixgw/client/ui/main\_ui.py                                  |       53 |       49 |        0 |        0 |      8% |14-60, 63-75 |
| src/fixgw/command\_line.py                                       |       19 |        0 |        2 |        0 |    100% |           |
| src/fixgw/data\_root.py                                          |       26 |        1 |        6 |        1 |     94% |        50 |
| src/fixgw/database.py                                            |      589 |        3 |      190 |        3 |     99% |99-\>102, 709-710, 825-\>828, 862 |
| src/fixgw/fuel\_tanks.py                                         |       80 |        2 |       28 |        2 |     96% |   51, 116 |
| src/fixgw/geo.py                                                 |      133 |        1 |       16 |        2 |     98% |120, 222-\>231 |
| src/fixgw/ilbox/\_\_init\_\_.py                                  |        0 |        0 |        0 |        0 |    100% |           |
| src/fixgw/ilbox/\_\_main\_\_.py                                  |      194 |       91 |       58 |       10 |     50% |76-\>97, 79, 83-84, 90-91, 116-\>147, 121-125, 130-131, 132-\>135, 154, 171-250, 254 |
| src/fixgw/ilbox/core.py                                          |       95 |        3 |       18 |        3 |     95% |113, 130, 146 |
| src/fixgw/ilbox/host.py                                          |      256 |       69 |       80 |        5 |     71% |104-110, 113-116, 119-122, 125-144, 149-162, 170-178, 181, 184, 187-188, 243-244, 250-251, 260-261, 263, 365 |
| src/fixgw/ilbox/netfix\_parent.py                                |      108 |       10 |       34 |        4 |     89% |53, 118-121, 125-\>127, 135, 141-142, 150, 183 |
| src/fixgw/ilbox/tune.py                                          |      539 |       29 |      130 |       21 |     93% |131, 171-173, 243-244, 395, 422, 442, 459, 462, 590, 614, 616, 620-621, 678, 680, 682, 694, 728, 760, 767, 769, 772, 785-786, 793, 807 |
| src/fixgw/inner\_loop.py                                         |      631 |       14 |      204 |       10 |     97% |162-163, 208, 397, 646-\>652, 684, 721, 967, 976, 986-987, 989-992, 1092, 1095-\>exit, 1155, 1166-\>exit |
| src/fixgw/lanserver.py                                           |       64 |        6 |       12 |        1 |     88% |73-74, 80-84 |
| src/fixgw/logfilter.py                                           |      101 |        2 |       40 |        1 |     98% |148-149, 177-\>176 |
| src/fixgw/logring.py                                             |       48 |        2 |       14 |        2 |     94% |    47, 57 |
| src/fixgw/magmodel/\_\_init\_\_.py                               |      179 |        0 |       52 |        1 |     99% |   73-\>82 |
| src/fixgw/netfix/QtDb.py                                         |      147 |        0 |       10 |        0 |    100% |           |
| src/fixgw/netfix/\_\_init\_\_.py                                 |      217 |        0 |       48 |        0 |    100% |           |
| src/fixgw/netfix/db.py                                           |      429 |        0 |      110 |        0 |    100% |           |
| src/fixgw/netfix/wire.py                                         |       38 |        0 |        8 |        1 |     98% |   97-\>93 |
| src/fixgw/nmea\_fix.py                                           |       61 |        2 |       30 |        1 |     97% |87-88, 143-\>148 |
| src/fixgw/plugin.py                                              |       98 |        1 |       18 |        0 |     99% |       157 |
| src/fixgw/plugins/X728/\_\_init\_\_.py                           |       71 |       71 |       18 |        0 |      0% |    21-109 |
| src/fixgw/plugins/\_\_init\_\_.py                                |        0 |        0 |        0 |        0 |    100% |           |
| src/fixgw/plugins/aircraft\_page/\_\_init\_\_.py                 |      561 |       33 |      178 |       17 |     93% |100-102, 110-\>109, 226, 229, 247, 267-268, 291-\>299, 312-\>310, 319-321, 337-338, 354-356, 379-380, 390-391, 426-\>424, 517, 523, 572-\>exit, 660, 663-\>exit, 697-698, 702, 715, 733-736, 742-743, 753-754, 855-\>exit |
| src/fixgw/plugins/aircraft\_page/diagram.py                      |      209 |        9 |       78 |       10 |     93% |47, 49, 57, 105-\>exit, 220, 232-233, 238-239, 250-\>286, 280, 304-\>306 |
| src/fixgw/plugins/aircraft\_page/graph.py                        |      163 |        9 |       96 |        9 |     93% |54, 66, 73, 80, 83-\>85, 91, 95, 98-\>93, 170-171, 186 |
| src/fixgw/plugins/annunciate.py                                  |      287 |        8 |      130 |        2 |     97% |125-126, 169-170, 172-176, 395 |
| src/fixgw/plugins/audio/\_\_init\_\_.py                          |      217 |        8 |       60 |        2 |     96% |182-183, 252-253, 284, 290-\>exit, 349-351 |
| src/fixgw/plugins/audio/panel.py                                 |      273 |       16 |      102 |        6 |     93% |179-187, 329, 331, 335-336, 339, 363-\>365, 374-375, 418-\>417 |
| src/fixgw/plugins/avionicsduino/\_\_init\_\_.py                  |      129 |        7 |       34 |        3 |     94% |68, 82-84, 169-\>176, 178, 189-190 |
| src/fixgw/plugins/avionicsduino/mapping.py                       |      180 |       10 |      100 |        5 |     94% |132, 144, 182, 310-\>338, 342, 390-391, 425-428 |
| src/fixgw/plugins/avionicsduino/protocol.py                      |       22 |        1 |        4 |        0 |     96% |       124 |
| src/fixgw/plugins/canaerospace/\_\_init\_\_.py                   |      127 |        9 |       24 |        2 |     91% |48-52, 65-67, 101-\>109, 169-\>176, 174-175 |
| src/fixgw/plugins/canaerospace/mapping.py                        |      176 |       15 |      102 |       10 |     90% |119, 121, 141, 189, 237, 240, 254, 274, 285, 324-\>333, 362-365, 383-384 |
| src/fixgw/plugins/canaerospace/protocol.py                       |       98 |        1 |       18 |        1 |     98% |       237 |
| src/fixgw/plugins/canfix/\_\_init\_\_.py                         |      127 |        0 |       36 |        0 |    100% |           |
| src/fixgw/plugins/canfix/mapping.py                              |      282 |        0 |      136 |        0 |    100% |           |
| src/fixgw/plugins/canfix/xpdr.py                                 |      217 |       14 |       78 |        3 |     94% |186-189, 265-266, 294, 319-320, 323-326, 336-337 |
| src/fixgw/plugins/cas.py                                         |      613 |       26 |      268 |       22 |     95% |166, 183-184, 186, 195, 198, 209, 219, 253, 258, 264-265, 272, 291, 314-\>321, 317-318, 323, 365, 415, 442-\>444, 564, 658-\>exit, 664-665, 710, 823, 862-\>867, 934-\>936, 970, 973 |
| src/fixgw/plugins/command.py                                     |      125 |        0 |       30 |        0 |    100% |           |
| src/fixgw/plugins/compute.py                                     |     1137 |       29 |      656 |       27 |     97% |401, 882, 919, 921, 1007, 1009, 1093, 1095, 1133, 1135, 1167, 1169, 1186, 1188, 1207, 1275, 1279, 1282-1287, 1291-\>exit, 1310-\>1314, 1328, 1330, 1368, 1374-\>1379, 1398-\>1401, 1402-\>1404, 1492-1493, 1684-1685 |
| src/fixgw/plugins/data\_playback/\_\_init\_\_.py                 |       79 |        0 |       24 |        0 |    100% |           |
| src/fixgw/plugins/data\_recorder/\_\_init\_\_.py                 |      255 |        8 |       82 |        4 |     96% |29, 73-74, 116-\>exit, 121, 136-\>141, 259-262, 376-\>378 |
| src/fixgw/plugins/data\_recorder/frames.py                       |       24 |        0 |        2 |        0 |    100% |           |
| src/fixgw/plugins/data\_recorder/g3x.py                          |      166 |       42 |       62 |        7 |     73% |72, 182, 184, 209, 258, 277-278, 283, 294, 346-355, 359-387, 391 |
| src/fixgw/plugins/data\_recorder/segments.py                     |       84 |        0 |       32 |        0 |    100% |           |
| src/fixgw/plugins/db\_persister/\_\_init\_\_.py                  |       59 |        0 |        8 |        0 |    100% |           |
| src/fixgw/plugins/demo/\_\_init\_\_.py                           |      316 |       21 |      114 |       12 |     92% |97-98, 137-138, 179, 184, 186-187, 262-263, 283, 286, 333-334, 347-\>349, 354, 393, 436-437, 463, 465, 468 |
| src/fixgw/plugins/demo/engine.py                                 |      135 |        0 |       48 |        0 |    100% |           |
| src/fixgw/plugins/demo/traffic.py                                |      110 |        2 |       16 |        0 |     98% |  158, 161 |
| src/fixgw/plugins/dimmer.py                                      |       10 |        0 |        0 |        0 |    100% |           |
| src/fixgw/plugins/dronecan/\_\_init\_\_.py                       |      179 |        7 |       40 |        1 |     96% |119-122, 186-\>188, 203-204, 251-252 |
| src/fixgw/plugins/dronecan/driver.py                             |       33 |        1 |       10 |        1 |     95% |        46 |
| src/fixgw/plugins/dronecan/mapping.py                            |      248 |        3 |      120 |        4 |     98% |182, 184, 371, 477-\>exit |
| src/fixgw/plugins/dynon/\_\_init\_\_.py                          |       55 |        0 |       12 |        0 |    100% |           |
| src/fixgw/plugins/fgfs/\_\_init\_\_.py                           |      277 |       20 |       92 |       10 |     92% |111, 149, 180, 190-191, 289-\>287, 292-294, 302-\>308, 318-319, 328-\>330, 332-333, 341-342, 354-355, 359-361, 362-\>365, 448-\>450, 451, 458 |
| src/fixgw/plugins/flightplan/\_\_init\_\_.py                     |      657 |       40 |      194 |       23 |     93% |151-152, 167-168, 176-177, 210, 215, 220, 385-\>exit, 516-\>509, 522-\>exit, 531, 578-579, 587, 618-621, 650-\>654, 669-\>673, 674-\>678, 686, 717, 799, 802-804, 832, 837-839, 848, 912, 950, 970, 993, 1036-1037, 1044, 1075-1077, 1145-1146, 1162, 1180-\>1182 |
| src/fixgw/plugins/flightplan/engine.py                           |     1578 |       20 |      606 |       18 |     98% |336, 338-341, 348, 770, 772, 1188-\>1183, 1656-1657, 1801-\>1794, 1819, 2024, 2060, 2065-\>2068, 2176-\>2179, 2245, 2415, 2480-2481, 2506-2507, 2512-\>2514, 2579 |
| src/fixgw/plugins/flightplan/fas.py                              |       52 |        0 |       20 |        0 |    100% |           |
| src/fixgw/plugins/flightplan/procedures\_pack.py                 |      144 |        7 |       60 |        3 |     95% |140-141, 144-145, 191, 220, 237 |
| src/fixgw/plugins/flightplan/raim\_predict.py                    |      202 |        2 |       62 |        2 |     98% |  160, 349 |
| src/fixgw/plugins/flightplan/vertical.py                         |      175 |        1 |       60 |        1 |     99% |       369 |
| src/fixgw/plugins/fpl\_exchange/\_\_init\_\_.py                  |      281 |       13 |       76 |        9 |     93% |101-102, 239-\>exit, 274, 282, 304, 307-308, 310, 315, 348, 404-\>407, 408-410 |
| src/fixgw/plugins/fpl\_exchange/fpl.py                           |      394 |       21 |      166 |       16 |     93% |158, 173-\>exit, 177, 215, 273-276, 287, 331-\>exit, 333, 383-\>exit, 395, 402, 441-\>444, 516-517, 529-530, 555-556, 582, 601, 603, 608 |
| src/fixgw/plugins/fuel/\_\_init\_\_.py                           |      300 |       32 |       82 |        7 |     89% |143-144, 146-148, 155-\>157, 160-\>exit, 164-167, 199-202, 244-245, 251, 277, 286, 316-317, 380-381, 399-400, 408-409, 420-421, 438-441, 451-452 |
| src/fixgw/plugins/fuel/basis.py                                  |       74 |        1 |       24 |        1 |     98% |       112 |
| src/fixgw/plugins/fuel/computer.py                               |      292 |        1 |      116 |        1 |     99% |       274 |
| src/fixgw/plugins/garmin\_gnx375/\_\_init\_\_.py                 |        9 |        0 |        0 |        0 |    100% |           |
| src/fixgw/plugins/gdl90\_out/\_\_init\_\_.py                     |      361 |       21 |      124 |       12 |     92% |133-\>136, 148-\>147, 168-172, 245-246, 264, 330-\>334, 340, 379, 410-\>412, 428, 478, 493-494, 520-524, 541-\>543, 544, 547 |
| src/fixgw/plugins/gdl90\_out/messages.py                         |      115 |        2 |       32 |        1 |     98% |   180-181 |
| src/fixgw/plugins/glide/\_\_init\_\_.py                          |      172 |        8 |       52 |        1 |     96% |114, 184-185, 202-203, 217-218, 268 |
| src/fixgw/plugins/glide/packs.py                                 |      177 |        3 |       46 |        2 |     98% |218-\>235, 232-233, 237 |
| src/fixgw/plugins/glide/reach.py                                 |      117 |        3 |       22 |        3 |     96% |158, 183, 202 |
| src/fixgw/plugins/gpsd/\_\_init\_\_.py                           |       69 |        1 |       16 |        1 |     98% |        49 |
| src/fixgw/plugins/grand\_rapids\_eis/\_\_init\_\_.py             |      172 |        0 |       24 |        1 |     99% |  102-\>51 |
| src/fixgw/plugins/guidance/\_\_init\_\_.py                       |       31 |       12 |        6 |        1 |     54% |56, 61-63, 66-70, 73-76 |
| src/fixgw/plugins/guidance/computer.py                           |     1741 |       45 |      760 |       42 |     97% |327-328, 502-503, 511-512, 514, 521, 529, 552, 560, 590, 616, 619, 651, 653, 680-681, 714, 793-\>exit, 826, 908-909, 941-\>946, 943, 951, 958, 977-\>exit, 1135-1136, 1352-\>1357, 1386-\>1388, 1394, 1398-\>1402, 1412-1413, 1449, 1503, 1570-1571, 1648-\>1650, 1682-\>1690, 1713-\>1715, 1776, 1779, 1781, 1792, 1872, 1971-1972, 2032, 2181, 2297, 2557-\>exit, 2611 |
| src/fixgw/plugins/guidance/laws.py                               |      296 |        1 |       66 |        1 |     99% |       206 |
| src/fixgw/plugins/guidance/monitor.py                            |      396 |        2 |      140 |        3 |     99% |269, 382-\>384, 458 |
| src/fixgw/plugins/guidance/speed.py                              |      165 |        1 |       56 |        4 |     98% |115-\>118, 149-\>151, 204-\>210, 245 |
| src/fixgw/plugins/guidance/station.py                            |       80 |        0 |       32 |        0 |    100% |           |
| src/fixgw/plugins/guidance/tiers.py                              |       63 |        1 |       30 |        1 |     98% |       109 |
| src/fixgw/plugins/guidance/trim.py                               |       60 |        0 |       24 |        0 |    100% |           |
| src/fixgw/plugins/hidmap/\_\_init\_\_.py                         |      137 |       13 |       26 |        3 |     90% |59-60, 64-65, 106, 114-117, 125-126, 135, 211 |
| src/fixgw/plugins/hidmap/dump.py                                 |       82 |       45 |       26 |        2 |     44% |63-75, 96-131, 135 |
| src/fixgw/plugins/hidmap/profile.py                              |      267 |       26 |      128 |       25 |     87% |148, 163-164, 166, 174, 182, 183-\>185, 187, 191, 196, 199, 201, 205, 208, 221, 233, 241, 248, 254, 256, 267, 269, 274, 276, 280, 283, 287 |
| src/fixgw/plugins/host\_health/\_\_init\_\_.py                   |      127 |        5 |       38 |        2 |     96% |100, 164, 206-207, 211 |
| src/fixgw/plugins/host\_health/sensors.py                        |      112 |        7 |       50 |        7 |     91% |62-63, 105, 110-\>107, 126-\>124, 128-\>126, 140, 173-\>171, 187, 190-191 |
| src/fixgw/plugins/ifly/\_\_init\_\_.py                           |       64 |        0 |       24 |        0 |    100% |           |
| src/fixgw/plugins/knobster/\_\_init\_\_.py                       |      213 |       46 |       62 |        6 |     79% |53-54, 59-86, 89-92, 95-102, 105-112, 149-\>151, 159-\>161, 170-\>exit, 250-\>254, 256-\>248, 291 |
| src/fixgw/plugins/knobster/protocol.py                           |       57 |        1 |       10 |        1 |     97% |       106 |
| src/fixgw/plugins/mavlink/Mav.py                                 |      394 |        8 |      212 |       20 |     95% |172-\>176, 254-\>exit, 280-\>exit, 288-\>296, 297, 375, 469, 483-484, 487-488, 491-\>exit, 507, 616-\>618, 618-\>628, 625-\>628, 631-\>636, 645-\>exit, 687-\>exit, 718-\>721, 726-\>733, 739-\>exit |
| src/fixgw/plugins/mavlink/\_\_init\_\_.py                        |      101 |        0 |       20 |        0 |    100% |           |
| src/fixgw/plugins/mavlink/inner\_loop.py                         |      410 |       12 |      170 |       13 |     96% |172, 178, 186, 325, 331, 367, 378, 390, 403-\>exit, 432-\>434, 476-477, 484-\>486, 493-\>498, 544-\>548, 564, 613 |
| src/fixgw/plugins/megasquirt/\_\_init\_\_.py                     |       35 |        0 |        6 |        0 |    100% |           |
| src/fixgw/plugins/megasquirt/megasquirt.py                       |       49 |        0 |       18 |        1 |     99% |   18-\>20 |
| src/fixgw/plugins/megasquirt/tables.py                           |        1 |        0 |        0 |        0 |    100% |           |
| src/fixgw/plugins/mgl/\_\_init\_\_.py                            |       39 |        0 |       18 |        2 |     96% |45-\>47, 49-\>53 |
| src/fixgw/plugins/mgl/rdac.py                                    |      134 |        0 |       64 |        2 |     99% |91-\>100, 169-\>175 |
| src/fixgw/plugins/mgl/tables.py                                  |        1 |        0 |        0 |        0 |    100% |           |
| src/fixgw/plugins/mgl\_serial/\_\_init\_\_.py                    |       89 |        0 |       28 |        0 |    100% |           |
| src/fixgw/plugins/navigator\_adapter/\_\_init\_\_.py             |       81 |        2 |       18 |        1 |     97% |96-\>exit, 105-106 |
| src/fixgw/plugins/navigator\_adapter/adapters/\_\_init\_\_.py    |        0 |        0 |        0 |        0 |    100% |           |
| src/fixgw/plugins/navigator\_adapter/adapters/garmin\_nmea.py    |       80 |        6 |       18 |        2 |     92% |23-24, 48, 73-75, 98-\>100 |
| src/fixgw/plugins/navigator\_adapter/base.py                     |       46 |        2 |        0 |        0 |     96% |    77, 80 |
| src/fixgw/plugins/navigator\_adapter/fix\_map.py                 |       42 |        0 |       28 |        0 |    100% |           |
| src/fixgw/plugins/netfix/\_\_init\_\_.py                         |      461 |        8 |      158 |        6 |     98% |106, 114-\>116, 119-120, 260-\>262, 363-365, 561-563, 692, 696-\>exit, 697-\>exit |
| src/fixgw/plugins/onspeed/\_\_init\_\_.py                        |      209 |        7 |       64 |        4 |     96% |147-148, 159-160, 224-225, 230, 281-\>274, 320-\>322, 351-\>353 |
| src/fixgw/plugins/onspeed/sentence.py                            |       45 |        0 |       14 |        0 |    100% |           |
| src/fixgw/plugins/quorum/\_\_init\_\_.py                         |       52 |        0 |       14 |        0 |    100% |           |
| src/fixgw/plugins/rais/\_\_init\_\_.py                           |       47 |        0 |        8 |        0 |    100% |           |
| src/fixgw/plugins/rpi\_bmp085/Adafruit\_BMP/BMP085.py            |      139 |      139 |       12 |        0 |      0% |    22-215 |
| src/fixgw/plugins/rpi\_bmp085/Adafruit\_BMP/\_\_init\_\_.py      |        0 |        0 |        0 |        0 |    100% |           |
| src/fixgw/plugins/rpi\_bmp085/\_\_init\_\_.py                    |       56 |        2 |        8 |        2 |     94% |114-\>116, 117, 123 |
| src/fixgw/plugins/rpi\_bno055/Adafruit\_BNO055/BNO055.py         |      351 |      351 |       48 |        0 |      0% |    23-726 |
| src/fixgw/plugins/rpi\_bno055/Adafruit\_BNO055/\_\_init\_\_.py   |        0 |        0 |        0 |        0 |    100% |           |
| src/fixgw/plugins/rpi\_bno055/\_\_init\_\_.py                    |       95 |       15 |       22 |        7 |     79% |53-56, 66-71, 76, 80, 122-123, 126-127, 131-\>135, 170-\>172, 173, 179 |
| src/fixgw/plugins/rpi\_button/\_\_init\_\_.py                    |       50 |        5 |       10 |        4 |     85% |69, 74-75, 109-\>111, 112, 118 |
| src/fixgw/plugins/rpi\_mcp3008/Adafruit\_MCP3008/MCP3008.py      |       33 |       33 |        6 |        0 |      0% |     22-96 |
| src/fixgw/plugins/rpi\_mcp3008/Adafruit\_MCP3008/\_\_init\_\_.py |        1 |        1 |        0 |        0 |      0% |         1 |
| src/fixgw/plugins/rpi\_mcp3008/\_\_init\_\_.py                   |       71 |        3 |        8 |        3 |     92% |110, 171-\>173, 174, 180 |
| src/fixgw/plugins/rpi\_rotary\_encoder/\_\_init\_\_.py           |       67 |        4 |       18 |        4 |     91% |110, 117, 154-\>156, 157, 163 |
| src/fixgw/plugins/rpi\_virtualwire/\_\_init\_\_.py               |       73 |        5 |       14 |        3 |     91% |71-72, 105, 140-\>142, 143, 149 |
| src/fixgw/plugins/rpi\_virtualwire/virtualwire/\_\_init\_\_.py   |        0 |        0 |        0 |        0 |    100% |           |
| src/fixgw/plugins/rpi\_virtualwire/virtualwire/virtualwire.py    |      184 |      184 |       78 |        0 |      0% |    14-376 |
| src/fixgw/plugins/rtl\_433/\_\_init\_\_.py                       |      166 |        0 |       80 |        0 |    100% |           |
| src/fixgw/plugins/sdr\_vor/\_\_init\_\_.py                       |      300 |       22 |       82 |       11 |     90% |87-89, 124, 129-\>136, 133-135, 153-157, 160-161, 163, 256-\>exit, 344-348, 353, 471-\>473, 475 |
| src/fixgw/plugins/sdr\_vor/dsp.py                                |      191 |        2 |       22 |        1 |     99% |   227-228 |
| src/fixgw/plugins/shadin/\_\_init\_\_.py                         |       54 |        0 |       14 |        0 |    100% |           |
| src/fixgw/plugins/skel.py                                        |       35 |        0 |        6 |        0 |    100% |           |
| src/fixgw/plugins/state\_persist/\_\_init\_\_.py                 |       90 |       11 |       22 |        6 |     85% |75-77, 83, 87-\>exit, 102-103, 110-111, 122, 123-\>125, 144-\>146, 147, 150 |
| src/fixgw/plugins/stratux/\_\_init\_\_.py                        |      232 |        6 |       86 |        3 |     97% |148-151, 254, 277, 311-\>316 |
| src/fixgw/plugins/stratux/category.py                            |      104 |        1 |       62 |        2 |     98% |113, 123-\>133 |
| src/fixgw/plugins/stratux/fisb.py                                |      165 |        9 |       62 |       11 |     91% |125, 155, 180, 187, 189-\>191, 194-\>210, 207-\>209, 242, 251, 254, 290-291 |
| src/fixgw/plugins/stratux/gdl90.py                               |      115 |        3 |       38 |        3 |     96% |76, 262, 279 |
| src/fixgw/plugins/stratux/nexrad.py                              |      290 |        8 |      114 |       11 |     95% |116, 151, 274-\>276, 277-278, 317-318, 320, 327, 330-\>334, 377-\>exit, 383-\>exit, 506-\>508 |
| src/fixgw/plugins/stratux/ownship.py                             |       69 |        2 |       34 |        4 |     94% |80, 133, 136-\>exit, 144-\>exit |
| src/fixgw/plugins/stratux/status.py                              |       89 |        0 |       26 |        1 |     99% | 167-\>170 |
| src/fixgw/plugins/stratux/traffic.py                             |      228 |        5 |       92 |        4 |     97% |238-239, 246-\>255, 274, 283-\>exit, 375-376, 428-\>exit |
| src/fixgw/plugins/stratux/weather.py                             |      316 |       17 |      134 |       20 |     92% |98, 108-109, 162, 165, 173-174, 228, 237, 242, 248, 255, 284, 289-\>304, 293-\>304, 303, 362, 374, 385, 399-\>402, 461-\>463, 468-\>exit, 599-\>595 |
| src/fixgw/plugins/strom\_pi/\_\_init\_\_.py                      |      116 |        0 |       16 |        3 |     98% |113-\>117, 117-\>131, 118-\>131 |
| src/fixgw/plugins/system.py                                      |       93 |        0 |       48 |        0 |    100% |           |
| src/fixgw/plugins/tessera/\_\_init\_\_.py                        |      447 |       18 |      170 |        9 |     96% |148, 158-159, 169-170, 176-177, 495-496, 499-500, 516-\>exit, 529, 588-589, 624-625, 658, 733-\>735, 736 |
| src/fixgw/plugins/tessera/autopilot.py                           |       35 |        1 |       12 |        1 |     96% |        71 |
| src/fixgw/plugins/tessera/page.py                                |      666 |       33 |      312 |       18 |     95% |235, 267, 277, 412, 449, 496-497, 506, 590, 612-613, 640-641, 658-659, 681, 726-727, 756, 836, 884, 886, 919, 947-948, 983, 991, 1050, 1068, 1095, 1105, 1308-1309 |
| src/fixgw/plugins/tessera/protocol.py                            |       87 |        2 |       16 |        0 |     98% |   212-213 |
| src/fixgw/plugins/test.py                                        |       27 |        0 |        2 |        0 |    100% |           |
| src/fixgw/plugins/tfcnet/\_\_init\_\_.py                         |      254 |       12 |       56 |        3 |     95% |92-93, 125-127, 129-130, 273, 359, 382-383, 392 |
| src/fixgw/plugins/tfcnet/readsb.py                               |       88 |        0 |       40 |        0 |    100% |           |
| src/fixgw/plugins/wx\_online/\_\_init\_\_.py                     |      307 |       22 |       92 |       14 |     91% |97-\>99, 100, 102, 104-\>106, 144-\>146, 147, 154, 169, 175-176, 212-\>216, 215, 243-245, 271, 284, 303-\>exit, 405-406, 419-421, 423-425, 428-430 |
| src/fixgw/plugins/wx\_online/awc.py                              |      109 |       13 |       42 |        8 |     86% |34, 50-51, 54, 87, 114-115, 117, 131, 136-137, 155-156 |
| src/fixgw/plugins/wx\_online/radar.py                            |      144 |        4 |       46 |        7 |     94% |86-\>101, 91, 102, 108, 189, 219-\>213, 233-\>229 |
| src/fixgw/plugins/xplane/\_\_init\_\_.py                         |      553 |       42 |      250 |       15 |     93% |273, 300, 317, 331, 336-\>340, 340-\>332, 543, 570-\>569, 677-678, 702-703, 722-723, 760-761, 772-773, 783-784, 824-825, 855-858, 864-865, 875-881, 899-900, 909-\>912, 931, 934-\>936, 939, 945-\>947, 959-960, 965-966, 1020, 1022 |
| src/fixgw/plugins/xplane/adapter.py                              |       55 |        4 |        2 |        0 |     93% |58, 88, 91, 94 |
| src/fixgw/plugins/xplane/adf.py                                  |      124 |        1 |       38 |        1 |     99% |       146 |
| src/fixgw/plugins/xplane/apoff.py                                |       76 |        0 |       20 |        0 |    100% |           |
| src/fixgw/plugins/xplane/audio.py                                |      135 |        5 |       48 |        3 |     96% |146-147, 149-152, 166, 221-\>226 |
| src/fixgw/plugins/xplane/autopilot.py                            |      440 |       17 |      186 |       10 |     95% |377, 453, 515-\>exit, 525-532, 650, 653-\>655, 686-688, 712-\>715, 786-789, 791-792 |
| src/fixgw/plugins/xplane/com.py                                  |      163 |        4 |       62 |        2 |     97% |108-\>103, 186-187, 189-192 |
| src/fixgw/plugins/xplane/crossfill.py                            |     1115 |       94 |      464 |       64 |     90% |274-\>276, 277-\>279, 284-\>286, 288-\>290, 391, 401, 430, 482, 495, 530, 599, 620, 629-\>617, 642, 650, 741, 764, 787, 802-\>804, 817, 825-\>827, 847-848, 852, 869, 880, 898-\>exit, 952-\>954, 958-\>exit, 970-971, 973-976, 994-995, 997-999, 1040-1041, 1055-1056, 1078-\>1081, 1102-1104, 1128-1129, 1131-\>1134, 1144, 1149-1151, 1153, 1182-\>exit, 1187, 1195, 1204-\>1206, 1236-1238, 1295, 1298-1299, 1308-\>exit, 1326-1327, 1345-\>1348, 1372, 1382, 1388, 1424, 1437-\>1439, 1449, 1450-\>1452, 1465-\>1467, 1477, 1483-1485, 1489, 1501-\>1494, 1510, 1522-1523, 1542-\>1547, 1575, 1580-1581, 1591-1592, 1603, 1618, 1627-1634, 1641-\>1643, 1647-1649, 1650-\>1664, 1653-1657, 1662-\>1664, 1666-1670, 1674-\>exit, 1681-1682 |
| src/fixgw/plugins/xplane/inner.py                                |      244 |       61 |       78 |        4 |     74% |126-130, 133-136, 139-142, 146-163, 166, 169, 172-173, 247-248, 264-265, 290, 379-\>383, 394-401, 405-407, 410-416, 419-422 |
| src/fixgw/plugins/xplane/nav.py                                  |      189 |        6 |       58 |        5 |     96% |189-190, 192-195, 201-\>exit, 283, 313, 354-\>358 |
| src/fixgw/plugins/xplane/steer.py                                |      109 |        0 |       34 |        0 |    100% |           |
| src/fixgw/plugins/xplane/trim.py                                 |       85 |        6 |       28 |        3 |     92% |67, 96-97, 99-101, 140 |
| src/fixgw/plugins/xplane/xpdr.py                                 |      187 |        4 |       52 |        3 |     97% |180-181, 183-186, 190-\>exit, 219-\>224 |
| src/fixgw/position.py                                            |       38 |        0 |        8 |        0 |    100% |           |
| src/fixgw/quorum.py                                              |        5 |        0 |        0 |        0 |    100% |           |
| src/fixgw/raim/\_\_init\_\_.py                                   |        3 |        0 |        0 |        0 |    100% |           |
| src/fixgw/raim/almanac.py                                        |       91 |        1 |       22 |        1 |     98% |       106 |
| src/fixgw/raim/availability.py                                   |      100 |        0 |       34 |        0 |    100% |           |
| src/fixgw/raim/fd.py                                             |      110 |        4 |       38 |        5 |     94% |51-\>57, 64-\>78, 69, 72, 118-\>127, 166-167 |
| src/fixgw/raim/pack.py                                           |       72 |       11 |       18 |        3 |     84% |73, 78-79, 83, 89-90, 95, 108-109, 127-128 |
| src/fixgw/request\_channel.py                                    |       23 |        2 |        4 |        0 |     93% |     54-55 |
| src/fixgw/roll\_rate.py                                          |       29 |        0 |       14 |        0 |    100% |           |
| src/fixgw/server.py                                              |      284 |        0 |      112 |        0 |    100% |           |
| src/fixgw/sim/\_\_init\_\_.py                                    |        0 |        0 |        0 |        0 |    100% |           |
| src/fixgw/sim/\_\_main\_\_.py                                    |       87 |       87 |       16 |        0 |      0% |     4-116 |
| src/fixgw/sim/aircraft.py                                        |       75 |        1 |       12 |        2 |     97% |92, 112-\>exit |
| src/fixgw/sim/checks.py                                          |      396 |       28 |      202 |        6 |     92% |85, 253, 313, 374, 430, 471-\>476, 481-508 |
| src/fixgw/sim/cifp.py                                            |      165 |       15 |       94 |       16 |     88% |37, 46, 54, 57, 123-\>118, 126, 164, 177, 192, 194, 196, 214, 233, 251, 266, 287 |
| src/fixgw/sim/fplroute.py                                        |      144 |       12 |       78 |        5 |     90% |79, 82-89, 128, 146, 218 |
| src/fixgw/sim/generator.py                                       |      227 |        7 |      102 |        6 |     96% |122-123, 242-243, 275, 286, 304-\>306, 322, 324-\>327 |
| src/fixgw/sim/live.py                                            |      119 |        4 |       32 |        5 |     94% |64, 157-158, 162-\>164, 172-\>174, 184, 190-\>exit |
| src/fixgw/sim/profile.py                                         |      172 |       14 |      104 |       14 |     90% |70, 82, 91, 100, 111, 143, 146, 166, 181, 187, 189, 199, 208, 210 |
| src/fixgw/sim/refnav.py                                          |      490 |       12 |      178 |       16 |     96% |188-\>195, 228, 247, 251, 253, 447, 486, 516, 526, 531, 549-\>exit, 551-\>exit, 569, 625-\>628, 632-633, 706-\>709 |
| src/fixgw/statefile.py                                           |       24 |        2 |        0 |        0 |     92% |     37-38 |
| src/fixgw/status.py                                              |       66 |        0 |       16 |        0 |    100% |           |
| src/fixgw/tools/\_\_init\_\_.py                                  |        0 |        0 |        0 |        0 |    100% |           |
| src/fixgw/tools/avionicsduino\_sim.py                            |       68 |       32 |       16 |        2 |     52% |59-\>63, 135-180, 184 |
| src/fixgw/tools/canas\_sim.py                                    |       67 |       41 |       12 |        1 |     37% |74-79, 89-90, 118-170, 174 |
| src/fixgw/tools/dronecan\_sim.py                                 |      113 |        4 |       28 |        7 |     92% |138-\>148, 148-\>158, 158-\>168, 168-\>178, 178-\>188, 284, 302-303, 310 |
| src/fixgw/tools/export\_param\_schema.py                         |       73 |       16 |       32 |        6 |     77% |113-\>112, 132, 138-\>137, 153-154, 176, 193-205, 209 |
| src/fixgw/tools/fuel\_report.py                                  |      164 |       12 |       56 |       10 |     89% |61, 88, 97-98, 113-\>116, 128-129, 131, 196, 209-210, 212-\>215, 227, 259 |
| src/fixgw/tools/lanesim/\_\_init\_\_.py                          |        0 |        0 |        0 |        0 |    100% |           |
| src/fixgw/tools/lanesim/\_\_main\_\_.py                          |       30 |       30 |        2 |        0 |      0% |     19-54 |
| src/fixgw/tools/lanesim/faults.py                                |      119 |        7 |       54 |        7 |     92% |106, 114, 128, 162, 167, 171, 173 |
| src/fixgw/tools/lanesim/lane.py                                  |      105 |       20 |       18 |        5 |     78% |48, 51-52, 61, 70-71, 78-83, 86-90, 93, 96, 109, 134, 158-\>exit |
| src/fixgw/tools/lanesim/scenario.py                              |      165 |       22 |       52 |        9 |     84% |88, 104, 111-112, 150-160, 182, 197-198, 254, 257, 285-\>291, 296-\>293, 299, 307-314 |
| src/fixgw/tools/lanesim/truth.py                                 |      106 |       16 |       24 |        6 |     80% |78, 81, 86, 89, 186-187, 196, 200-\>198, 207, 212, 218-229 |
| src/fixgw/tools/lanesim/wire.py                                  |       70 |        1 |       18 |        5 |     93% |94-\>105, 105-\>115, 115-\>121, 121-\>135, 161 |
| src/fixgw/version.py                                             |        2 |        0 |        0 |        0 |    100% |           |
| **TOTAL**                                                        | **37006** | **2973** | **13010** |  **908** | **91%** |           |


## Setup coverage badge

Below are examples of the badges you can use in your main branch `README` file.

### Direct image

[![Coverage badge](https://raw.githubusercontent.com/billmallard/fix-gateway/python-coverage-comment-action-data/badge.svg)](https://htmlpreview.github.io/?https://github.com/billmallard/fix-gateway/blob/python-coverage-comment-action-data/htmlcov/index.html)

This is the one to use if your repository is private or if you don't want to customize anything.

### [Shields.io](https://shields.io) Json Endpoint

[![Coverage badge](https://img.shields.io/endpoint?url=https://raw.githubusercontent.com/billmallard/fix-gateway/python-coverage-comment-action-data/endpoint.json)](https://htmlpreview.github.io/?https://github.com/billmallard/fix-gateway/blob/python-coverage-comment-action-data/htmlcov/index.html)

Using this one will allow you to [customize](https://shields.io/endpoint) the look of your badge.
It won't work with private repositories. It won't be refreshed more than once per five minutes.

### [Shields.io](https://shields.io) Dynamic Badge

[![Coverage badge](https://img.shields.io/badge/dynamic/json?color=brightgreen&label=coverage&query=%24.message&url=https%3A%2F%2Fraw.githubusercontent.com%2Fbillmallard%2Ffix-gateway%2Fpython-coverage-comment-action-data%2Fendpoint.json)](https://htmlpreview.github.io/?https://github.com/billmallard/fix-gateway/blob/python-coverage-comment-action-data/htmlcov/index.html)

This one will always be the same color. It won't work for private repos. I'm not even sure why we included it.

## What is that?

This branch is part of the
[python-coverage-comment-action](https://github.com/marketplace/actions/python-coverage-comment)
GitHub Action. All the files in this branch are automatically generated and may be
overwritten at any moment.