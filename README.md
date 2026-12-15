# Repository Coverage

[Full report](https://htmlpreview.github.io/?https://github.com/billmallard/fix-gateway/blob/python-coverage-comment-action-data/htmlcov/index.html)

| Name                                                             |    Stmts |     Miss |   Branch |   BrPart |   Cover |   Missing |
|----------------------------------------------------------------- | -------: | -------: | -------: | -------: | ------: | --------: |
| src/fixgw/\_\_init\_\_.py                                        |        1 |        0 |        0 |        0 |    100% |           |
| src/fixgw/airdata.py                                             |       14 |        0 |        0 |        0 |    100% |           |
| src/fixgw/autopilot.py                                           |       48 |        2 |       10 |        1 |     95% |92-\>exit, 95-96 |
| src/fixgw/autopilot\_names.py                                    |       23 |        0 |        8 |        0 |    100% |           |
| src/fixgw/build.py                                               |       49 |        3 |       12 |        1 |     93% | 55, 74-75 |
| src/fixgw/cfg.py                                                 |      205 |        0 |      112 |        0 |    100% |           |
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
| src/fixgw/database.py                                            |      468 |        2 |      140 |        3 |     99% |95, 588-\>591, 625 |
| src/fixgw/geo.py                                                 |      114 |        1 |       16 |        2 |     98% |120, 187-\>196 |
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
| src/fixgw/plugins/aircraft\_page/\_\_init\_\_.py                 |      503 |       27 |      158 |       14 |     93% |95-97, 105-\>104, 220, 223, 241, 261-262, 285-\>293, 305-307, 318-319, 335-337, 360-361, 396-\>394, 487, 493, 542-\>exit, 637-638, 642, 655, 662-663, 673-674, 768-\>exit |
| src/fixgw/plugins/aircraft\_page/diagram.py                      |      209 |        9 |       78 |       10 |     93% |47, 49, 57, 105-\>exit, 220, 232-233, 238-239, 250-\>286, 280, 304-\>306 |
| src/fixgw/plugins/aircraft\_page/graph.py                        |      163 |        9 |       96 |        9 |     93% |54, 66, 73, 80, 83-\>85, 91, 95, 98-\>93, 170-171, 186 |
| src/fixgw/plugins/annunciate.py                                  |      268 |        6 |      108 |        2 |     97% |156-157, 159-163, 374 |
| src/fixgw/plugins/audio/\_\_init\_\_.py                          |      189 |        8 |       52 |        2 |     95% |159-160, 206-207, 237, 243-\>exit, 302-304 |
| src/fixgw/plugins/audio/panel.py                                 |      245 |       16 |       92 |        6 |     92% |132-140, 277, 279, 283-284, 287, 311-\>313, 322-323, 355-\>354 |
| src/fixgw/plugins/avionicsduino/\_\_init\_\_.py                  |      116 |        7 |       28 |        2 |     94% |62, 76-78, 160, 171-172 |
| src/fixgw/plugins/avionicsduino/mapping.py                       |      132 |        8 |       72 |        4 |     93% |100, 112, 150, 249, 299-302 |
| src/fixgw/plugins/avionicsduino/protocol.py                      |       22 |        1 |        4 |        0 |     96% |       124 |
| src/fixgw/plugins/canaerospace/\_\_init\_\_.py                   |      127 |        9 |       24 |        2 |     91% |48-52, 65-67, 101-\>109, 169-\>176, 174-175 |
| src/fixgw/plugins/canaerospace/mapping.py                        |      176 |       15 |      102 |       10 |     90% |119, 121, 141, 189, 237, 240, 254, 274, 285, 324-\>333, 362-365, 383-384 |
| src/fixgw/plugins/canaerospace/protocol.py                       |       98 |        1 |       18 |        1 |     98% |       237 |
| src/fixgw/plugins/canfix/\_\_init\_\_.py                         |      121 |        0 |       34 |        0 |    100% |           |
| src/fixgw/plugins/canfix/mapping.py                              |      282 |        0 |      136 |        0 |    100% |           |
| src/fixgw/plugins/cas.py                                         |      472 |       24 |      192 |       19 |     94% |137, 154-155, 157, 166, 169, 180, 189, 194, 213, 216, 220-223, 230, 249, 264, 392, 484-\>exit, 490-491, 536, 644-\>649, 716-\>718, 753, 756 |
| src/fixgw/plugins/command.py                                     |      125 |        0 |       30 |        0 |    100% |           |
| src/fixgw/plugins/compute.py                                     |      869 |       18 |      488 |       18 |     97% |870, 872, 915, 917, 935, 937, 956, 1022, 1026, 1029-1034, 1038-\>exit, 1057-\>1061, 1075, 1077, 1107, 1111, 1117-\>1122, 1141-\>1144, 1145-\>1147 |
| src/fixgw/plugins/data\_playback/\_\_init\_\_.py                 |       79 |        0 |       24 |        0 |    100% |           |
| src/fixgw/plugins/data\_recorder/\_\_init\_\_.py                 |      255 |        8 |       82 |        4 |     96% |29, 73-74, 116-\>exit, 121, 136-\>141, 259-262, 376-\>378 |
| src/fixgw/plugins/data\_recorder/frames.py                       |       24 |        0 |        2 |        0 |    100% |           |
| src/fixgw/plugins/data\_recorder/segments.py                     |       77 |        0 |       28 |        0 |    100% |           |
| src/fixgw/plugins/db\_persister/\_\_init\_\_.py                  |       59 |        0 |        8 |        0 |    100% |           |
| src/fixgw/plugins/demo/\_\_init\_\_.py                           |      299 |       19 |      112 |       12 |     92% |89-90, 129-130, 171, 176, 178-179, 252-253, 273, 276, 322-323, 336-\>338, 343, 378, 435, 437, 440 |
| src/fixgw/plugins/demo/engine.py                                 |      135 |        0 |       48 |        0 |    100% |           |
| src/fixgw/plugins/demo/traffic.py                                |      110 |        2 |       16 |        0 |     98% |  158, 161 |
| src/fixgw/plugins/dimmer.py                                      |       10 |        0 |        0 |        0 |    100% |           |
| src/fixgw/plugins/dronecan/\_\_init\_\_.py                       |      179 |        7 |       40 |        1 |     96% |119-122, 186-\>188, 203-204, 251-252 |
| src/fixgw/plugins/dronecan/driver.py                             |       33 |        1 |       10 |        1 |     95% |        46 |
| src/fixgw/plugins/dronecan/mapping.py                            |      248 |        3 |      120 |        4 |     98% |182, 184, 371, 477-\>exit |
| src/fixgw/plugins/dynon/\_\_init\_\_.py                          |       53 |        0 |       10 |        0 |    100% |           |
| src/fixgw/plugins/fgfs/\_\_init\_\_.py                           |      254 |       20 |       80 |       10 |     91% |103, 141, 172, 182-183, 278-\>276, 281-283, 291-\>297, 306-307, 316-\>318, 320-321, 329-330, 342-343, 347-349, 350-\>353, 409-\>411, 412, 419 |
| src/fixgw/plugins/flightplan/\_\_init\_\_.py                     |      569 |       36 |      156 |       17 |     93% |121-122, 137-138, 146-147, 180, 341, 449-\>442, 455-\>exit, 464, 507-508, 516, 549-552, 581-\>585, 592, 663, 666-668, 696, 701-703, 722-\>724, 777, 797, 820, 863-864, 871, 902-904, 971-972, 988, 1006-\>1008 |
| src/fixgw/plugins/flightplan/engine.py                           |     1398 |       22 |      540 |       21 |     98% |292, 294, 296-299, 306, 694, 696, 1059-\>1054, 1334-\>1336, 1419-1420, 1564-\>1557, 1582, 1787, 1823, 1828-\>1831, 1872-\>1875, 2065, 2130-2131, 2154-2155, 2160-\>2162, 2164, 2226, 2256 |
| src/fixgw/plugins/flightplan/raim\_predict.py                    |      202 |        2 |       62 |        2 |     98% |  160, 349 |
| src/fixgw/plugins/fpl\_exchange/\_\_init\_\_.py                  |      281 |       13 |       76 |        9 |     93% |101-102, 239-\>exit, 274, 282, 304, 307-308, 310, 315, 348, 404-\>407, 408-410 |
| src/fixgw/plugins/fpl\_exchange/fpl.py                           |      392 |       21 |      168 |       16 |     93% |152, 167-\>exit, 171, 209, 267-270, 281, 325-\>exit, 327, 377-\>exit, 389, 396, 435-\>438, 510-511, 523-524, 549-550, 575, 594, 596, 601 |
| src/fixgw/plugins/garmin\_gnx375/\_\_init\_\_.py                 |        9 |        0 |        0 |        0 |    100% |           |
| src/fixgw/plugins/gdl90\_out/\_\_init\_\_.py                     |      361 |       21 |      124 |       12 |     92% |133-\>136, 148-\>147, 168-172, 245-246, 264, 330-\>334, 340, 379, 410-\>412, 428, 478, 493-494, 520-524, 541-\>543, 544, 547 |
| src/fixgw/plugins/gdl90\_out/messages.py                         |      115 |        2 |       32 |        1 |     98% |   180-181 |
| src/fixgw/plugins/gpsd/\_\_init\_\_.py                           |       60 |        1 |       14 |        1 |     97% |        48 |
| src/fixgw/plugins/grand\_rapids\_eis/\_\_init\_\_.py             |      164 |        0 |       24 |        1 |     99% |  101-\>50 |
| src/fixgw/plugins/ifly/\_\_init\_\_.py                           |       64 |        0 |       24 |        0 |    100% |           |
| src/fixgw/plugins/knobster/\_\_init\_\_.py                       |      213 |       46 |       62 |        6 |     79% |53-54, 59-86, 89-92, 95-102, 105-112, 149-\>151, 159-\>161, 170-\>exit, 250-\>254, 256-\>248, 291 |
| src/fixgw/plugins/knobster/protocol.py                           |       57 |        1 |       10 |        1 |     97% |       106 |
| src/fixgw/plugins/mavlink/Mav.py                                 |      351 |        0 |      182 |       13 |     98% |228-\>exit, 254-\>exit, 259-\>exit, 279-\>289, 289-\>exit, 539-\>541, 541-\>551, 548-\>551, 554-\>559, 568-\>exit, 610-\>exit, 641-\>644, 662-\>exit |
| src/fixgw/plugins/mavlink/\_\_init\_\_.py                        |       90 |        0 |       16 |        0 |    100% |           |
| src/fixgw/plugins/mavlink/autopilot.py                           |      147 |        2 |       54 |        3 |     98% |166, 234-\>236, 268 |
| src/fixgw/plugins/megasquirt/\_\_init\_\_.py                     |       35 |        0 |        6 |        0 |    100% |           |
| src/fixgw/plugins/megasquirt/megasquirt.py                       |       49 |        0 |       18 |        1 |     99% |   18-\>20 |
| src/fixgw/plugins/megasquirt/tables.py                           |        1 |        0 |        0 |        0 |    100% |           |
| src/fixgw/plugins/mgl/\_\_init\_\_.py                            |       39 |        0 |       18 |        2 |     96% |45-\>47, 49-\>53 |
| src/fixgw/plugins/mgl/rdac.py                                    |      134 |        0 |       64 |        2 |     99% |91-\>100, 169-\>175 |
| src/fixgw/plugins/mgl/tables.py                                  |        1 |        0 |        0 |        0 |    100% |           |
| src/fixgw/plugins/mgl\_serial/\_\_init\_\_.py                    |       89 |        0 |       28 |        0 |    100% |           |
| src/fixgw/plugins/navigator\_adapter/\_\_init\_\_.py             |       73 |        2 |       16 |        1 |     97% |91-\>exit, 100-101 |
| src/fixgw/plugins/navigator\_adapter/adapters/\_\_init\_\_.py    |        0 |        0 |        0 |        0 |    100% |           |
| src/fixgw/plugins/navigator\_adapter/adapters/garmin\_nmea.py    |       80 |        6 |       18 |        2 |     92% |23-24, 48, 73-75, 98-\>100 |
| src/fixgw/plugins/navigator\_adapter/base.py                     |       46 |        2 |        0 |        0 |     96% |    77, 80 |
| src/fixgw/plugins/navigator\_adapter/fix\_map.py                 |       39 |        3 |       26 |        3 |     91% |76, 78, 80 |
| src/fixgw/plugins/netfix/\_\_init\_\_.py                         |      461 |        8 |      158 |        6 |     98% |106, 114-\>116, 119-120, 260-\>262, 363-365, 561-563, 692, 696-\>exit, 697-\>exit |
| src/fixgw/plugins/onspeed/\_\_init\_\_.py                        |      209 |        7 |       64 |        4 |     96% |147-148, 159-160, 224-225, 230, 281-\>274, 320-\>322, 351-\>353 |
| src/fixgw/plugins/onspeed/sentence.py                            |       45 |        0 |       14 |        0 |    100% |           |
| src/fixgw/plugins/quorum/\_\_init\_\_.py                         |       52 |        0 |       14 |        0 |    100% |           |
| src/fixgw/plugins/rais/\_\_init\_\_.py                           |       47 |        0 |        8 |        0 |    100% |           |
| src/fixgw/plugins/rpi\_bmp085/Adafruit\_BMP/BMP085.py            |      139 |      139 |       12 |        0 |      0% |    22-215 |
| src/fixgw/plugins/rpi\_bmp085/Adafruit\_BMP/\_\_init\_\_.py      |        0 |        0 |        0 |        0 |    100% |           |
| src/fixgw/plugins/rpi\_bmp085/\_\_init\_\_.py                    |       54 |        2 |        6 |        2 |     93% |109-\>111, 112, 118 |
| src/fixgw/plugins/rpi\_bno055/Adafruit\_BNO055/BNO055.py         |      351 |      351 |       48 |        0 |      0% |    23-726 |
| src/fixgw/plugins/rpi\_bno055/Adafruit\_BNO055/\_\_init\_\_.py   |        0 |        0 |        0 |        0 |    100% |           |
| src/fixgw/plugins/rpi\_bno055/\_\_init\_\_.py                    |       95 |       15 |       22 |        7 |     79% |53-56, 66-71, 76, 80, 121-122, 125-126, 130-\>134, 169-\>171, 172, 178 |
| src/fixgw/plugins/rpi\_button/\_\_init\_\_.py                    |       50 |        5 |       10 |        4 |     85% |69, 74-75, 109-\>111, 112, 118 |
| src/fixgw/plugins/rpi\_mcp3008/Adafruit\_MCP3008/MCP3008.py      |       33 |       33 |        6 |        0 |      0% |     22-96 |
| src/fixgw/plugins/rpi\_mcp3008/Adafruit\_MCP3008/\_\_init\_\_.py |        1 |        1 |        0 |        0 |      0% |         1 |
| src/fixgw/plugins/rpi\_mcp3008/\_\_init\_\_.py                   |       71 |        3 |        8 |        3 |     92% |110, 171-\>173, 174, 180 |
| src/fixgw/plugins/rpi\_rotary\_encoder/\_\_init\_\_.py           |       67 |        4 |       18 |        4 |     91% |110, 117, 154-\>156, 157, 163 |
| src/fixgw/plugins/rpi\_virtualwire/\_\_init\_\_.py               |       71 |        5 |       12 |        3 |     90% |71-72, 99, 134-\>136, 137, 143 |
| src/fixgw/plugins/rpi\_virtualwire/virtualwire/\_\_init\_\_.py   |        0 |        0 |        0 |        0 |    100% |           |
| src/fixgw/plugins/rpi\_virtualwire/virtualwire/virtualwire.py    |      184 |      184 |       78 |        0 |      0% |    14-376 |
| src/fixgw/plugins/rtl\_433/\_\_init\_\_.py                       |      166 |        0 |       80 |        0 |    100% |           |
| src/fixgw/plugins/sdr\_vor/\_\_init\_\_.py                       |      300 |       22 |       82 |       11 |     90% |87-89, 124, 129-\>136, 133-135, 153-157, 160-161, 163, 256-\>exit, 344-348, 353, 471-\>473, 475 |
| src/fixgw/plugins/sdr\_vor/dsp.py                                |      191 |        2 |       22 |        1 |     99% |   227-228 |
| src/fixgw/plugins/shadin/\_\_init\_\_.py                         |       54 |        0 |       14 |        0 |    100% |           |
| src/fixgw/plugins/skel.py                                        |       35 |        0 |        6 |        0 |    100% |           |
| src/fixgw/plugins/state\_persist/\_\_init\_\_.py                 |       90 |       13 |       22 |        6 |     83% |73-77, 83, 87-\>exit, 102-103, 110-111, 122, 123-\>125, 144-\>146, 147, 150 |
| src/fixgw/plugins/stratux/\_\_init\_\_.py                        |      196 |        2 |       80 |        3 |     98% |217, 240, 276-\>281 |
| src/fixgw/plugins/stratux/category.py                            |      104 |        1 |       62 |        2 |     98% |113, 123-\>133 |
| src/fixgw/plugins/stratux/fisb.py                                |      165 |        9 |       62 |       11 |     91% |125, 155, 180, 187, 189-\>191, 194-\>210, 207-\>209, 242, 251, 254, 290-291 |
| src/fixgw/plugins/stratux/gdl90.py                               |      107 |        2 |       36 |        2 |     97% |   76, 260 |
| src/fixgw/plugins/stratux/nexrad.py                              |      288 |        8 |      114 |       11 |     95% |116, 151, 274-\>276, 277-278, 317-318, 320, 327, 330-\>334, 377-\>exit, 383-\>exit, 504-\>506 |
| src/fixgw/plugins/stratux/ownship.py                             |       28 |        1 |       12 |        1 |     95% |        78 |
| src/fixgw/plugins/stratux/status.py                              |       89 |        0 |       26 |        1 |     99% | 167-\>170 |
| src/fixgw/plugins/stratux/traffic.py                             |      185 |        3 |       82 |        3 |     98% |139-\>146, 160, 169-\>exit, 264-265 |
| src/fixgw/plugins/stratux/weather.py                             |      316 |       15 |      134 |       19 |     92% |98, 162, 165, 173-174, 228, 237, 242, 248, 255, 284, 289-\>304, 293-\>304, 303, 362, 374, 385, 399-\>402, 461-\>463, 468-\>exit, 599-\>595 |
| src/fixgw/plugins/strom\_pi/\_\_init\_\_.py                      |      116 |        0 |       16 |        3 |     98% |113-\>117, 117-\>131, 118-\>131 |
| src/fixgw/plugins/system.py                                      |       93 |        0 |       48 |        0 |    100% |           |
| src/fixgw/plugins/tessera/\_\_init\_\_.py                        |      419 |       20 |      154 |        9 |     95% |127-129, 137-138, 148-149, 155-156, 425-426, 429-430, 446-\>exit, 459, 515-516, 548-549, 582, 657-\>659, 660 |
| src/fixgw/plugins/tessera/autopilot.py                           |       44 |        3 |       12 |        1 |     93% |73, 130-131 |
| src/fixgw/plugins/tessera/page.py                                |      479 |       25 |      220 |       16 |     94% |189, 221, 231, 344, 379, 413, 418-419, 428, 501, 509-510, 530, 573-574, 603, 683, 731, 739, 792, 810, 837, 842, 978-979 |
| src/fixgw/plugins/tessera/protocol.py                            |       85 |        2 |       16 |        0 |     98% |   208-209 |
| src/fixgw/plugins/test.py                                        |       27 |        0 |        2 |        0 |    100% |           |
| src/fixgw/plugins/wx\_online/\_\_init\_\_.py                     |      235 |       22 |       74 |       18 |     87% |72-\>74, 75, 82, 97, 103-104, 135-\>139, 138, 140-\>143, 144-\>146, 166-168, 188-\>190, 194, 207, 225-\>228, 228-\>exit, 244, 291-292, 305-307, 309-311, 314-316, 326, 330-\>exit |
| src/fixgw/plugins/wx\_online/awc.py                              |      109 |       13 |       42 |        8 |     86% |34, 50-51, 54, 87, 114-115, 117, 131, 136-137, 155-156 |
| src/fixgw/plugins/wx\_online/radar.py                            |      144 |        4 |       46 |        7 |     94% |86-\>101, 91, 102, 108, 189, 219-\>213, 233-\>229 |
| src/fixgw/plugins/xplane/\_\_init\_\_.py                         |      340 |       35 |      128 |        8 |     91% |208, 230, 245, 428-429, 448-449, 482-483, 504-507, 513-514, 524-530, 538-539, 560-562, 569, 570-\>572, 573, 591-592, 595-596, 638, 640 |
| src/fixgw/plugins/xplane/adapter.py                              |       47 |       11 |        2 |        0 |     78% |44, 47, 50, 53, 56, 59, 70-71, 74, 77, 80 |
| src/fixgw/plugins/xplane/adf.py                                  |      124 |        2 |       38 |        2 |     98% |  133, 146 |
| src/fixgw/plugins/xplane/audio.py                                |      136 |        5 |       48 |        3 |     96% |143-144, 146-149, 163, 219-\>224 |
| src/fixgw/plugins/xplane/autopilot.py                            |      341 |       11 |      140 |        7 |     96% |326, 366, 410-\>exit, 420-427, 520, 563-\>565, 620-621 |
| src/fixgw/plugins/xplane/com.py                                  |      163 |        5 |       62 |        3 |     96% |108-\>103, 186-187, 189-192, 223 |
| src/fixgw/plugins/xplane/crossfill.py                            |      824 |       74 |      334 |       44 |     89% |228-\>230, 231-\>233, 238-\>240, 242-\>244, 345, 355, 384, 436, 449, 484, 553, 574, 583-\>571, 596, 604, 653-\>exit, 665-666, 668-671, 713-714, 728-729, 740-\>743, 764-766, 790-791, 793-\>796, 806, 811-813, 814-\>802, 838, 846, 880-882, 939, 942-943, 952-\>exit, 970-971, 1013, 1023, 1029, 1065, 1088, 1102-\>1104, 1114, 1120-1122, 1126, 1138-\>1131, 1141, 1156-1157, 1176-\>1181, 1188, 1197-1204, 1211-\>1213, 1217-1219, 1220-\>1234, 1223-1227, 1232-\>1234, 1236-1240, 1244-\>exit, 1251-1252 |
| src/fixgw/plugins/xplane/nav.py                                  |      189 |        7 |       58 |        6 |     95% |189-190, 192-195, 201-\>exit, 225, 283, 313, 354-\>358 |
| src/fixgw/quorum.py                                              |        5 |        0 |        0 |        0 |    100% |           |
| src/fixgw/raim/\_\_init\_\_.py                                   |        3 |        0 |        0 |        0 |    100% |           |
| src/fixgw/raim/almanac.py                                        |       91 |        1 |       22 |        1 |     98% |       106 |
| src/fixgw/raim/availability.py                                   |      100 |        0 |       34 |        0 |    100% |           |
| src/fixgw/raim/fd.py                                             |      110 |        4 |       38 |        5 |     94% |51-\>57, 64-\>78, 69, 72, 118-\>127, 166-167 |
| src/fixgw/raim/pack.py                                           |       72 |       11 |       18 |        3 |     84% |73, 78-79, 83, 89-90, 95, 108-109, 127-128 |
| src/fixgw/request\_channel.py                                    |       23 |        2 |        4 |        0 |     93% |     54-55 |
| src/fixgw/server.py                                              |      283 |        0 |      108 |        0 |    100% |           |
| src/fixgw/sim/\_\_init\_\_.py                                    |        0 |        0 |        0 |        0 |    100% |           |
| src/fixgw/sim/\_\_main\_\_.py                                    |       87 |       87 |       16 |        0 |      0% |     4-116 |
| src/fixgw/sim/aircraft.py                                        |       75 |        4 |       12 |        3 |     92% |68-70, 92, 112-\>exit |
| src/fixgw/sim/checks.py                                          |      396 |       28 |      202 |        6 |     92% |85, 253, 313, 374, 430, 471-\>476, 481-508 |
| src/fixgw/sim/cifp.py                                            |      165 |       15 |       94 |       16 |     88% |37, 46, 54, 57, 123-\>118, 126, 164, 177, 192, 194, 196, 214, 233, 251, 266, 287 |
| src/fixgw/sim/fplroute.py                                        |      144 |       12 |       78 |        5 |     90% |79, 82-89, 128, 146, 218 |
| src/fixgw/sim/generator.py                                       |      220 |        7 |       98 |        6 |     96% |122-123, 239-240, 265, 276, 294-\>296, 312, 314-\>317 |
| src/fixgw/sim/live.py                                            |      119 |        4 |       32 |        5 |     94% |64, 157-158, 162-\>164, 172-\>174, 184, 190-\>exit |
| src/fixgw/sim/profile.py                                         |      172 |       14 |      104 |       14 |     90% |70, 82, 91, 100, 111, 143, 146, 166, 181, 187, 189, 199, 208, 210 |
| src/fixgw/sim/refnav.py                                          |      480 |       13 |      174 |       17 |     95% |168-\>175, 208, 227, 231, 233, 427, 466, 495, 505, 510, 528-\>exit, 530-\>exit, 548, 604-\>607, 611-612, 682-\>685, 767 |
| src/fixgw/status.py                                              |       66 |        0 |       16 |        0 |    100% |           |
| src/fixgw/tools/\_\_init\_\_.py                                  |        0 |        0 |        0 |        0 |    100% |           |
| src/fixgw/tools/avionicsduino\_sim.py                            |       68 |       32 |       16 |        2 |     52% |59-\>63, 135-180, 184 |
| src/fixgw/tools/canas\_sim.py                                    |       67 |       41 |       12 |        1 |     37% |74-79, 89-90, 118-170, 174 |
| src/fixgw/tools/dronecan\_sim.py                                 |      113 |        4 |       28 |        7 |     92% |138-\>148, 148-\>158, 158-\>168, 168-\>178, 178-\>188, 284, 302-303, 310 |
| src/fixgw/tools/export\_param\_schema.py                         |       73 |       16 |       32 |        6 |     77% |110-\>109, 129, 135-\>134, 150-151, 173, 190-202, 206 |
| src/fixgw/tools/lanesim/\_\_init\_\_.py                          |        0 |        0 |        0 |        0 |    100% |           |
| src/fixgw/tools/lanesim/\_\_main\_\_.py                          |       30 |       30 |        2 |        0 |      0% |     19-54 |
| src/fixgw/tools/lanesim/faults.py                                |      119 |        7 |       54 |        7 |     92% |106, 114, 128, 162, 167, 171, 173 |
| src/fixgw/tools/lanesim/lane.py                                  |      105 |       20 |       18 |        5 |     78% |48, 51-52, 61, 70-71, 78-83, 86-90, 93, 96, 109, 134, 158-\>exit |
| src/fixgw/tools/lanesim/scenario.py                              |      165 |       22 |       52 |        9 |     84% |88, 104, 111-112, 150-160, 182, 197-198, 254, 257, 285-\>291, 296-\>293, 299, 307-314 |
| src/fixgw/tools/lanesim/truth.py                                 |      106 |       16 |       24 |        6 |     80% |78, 81, 86, 89, 186-187, 196, 200-\>198, 207, 212, 218-229 |
| src/fixgw/tools/lanesim/wire.py                                  |       70 |        1 |       18 |        5 |     93% |94-\>105, 105-\>115, 115-\>121, 121-\>135, 161 |
| src/fixgw/version.py                                             |        2 |        0 |        0 |        0 |    100% |           |
| **TOTAL**                                                        | **25749** | **2315** | **8868** |  **645** | **90%** |           |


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