# Repository Coverage

[Full report](https://htmlpreview.github.io/?https://github.com/billmallard/fix-gateway/blob/python-coverage-comment-action-data/htmlcov/index.html)

| Name                                                             |    Stmts |     Miss |   Branch |   BrPart |   Cover |   Missing |
|----------------------------------------------------------------- | -------: | -------: | -------: | -------: | ------: | --------: |
| src/fixgw/\_\_init\_\_.py                                        |        1 |        0 |        0 |        0 |    100% |           |
| src/fixgw/airdata.py                                             |        8 |        0 |        0 |        0 |    100% |           |
| src/fixgw/autopilot.py                                           |       48 |        2 |       10 |        1 |     95% |92-\>exit, 95-96 |
| src/fixgw/autopilot\_names.py                                    |        3 |        0 |        0 |        0 |    100% |           |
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
| src/fixgw/database.py                                            |      404 |        1 |      112 |        1 |     99% |        90 |
| src/fixgw/geo.py                                                 |      114 |        1 |       16 |        2 |     98% |120, 187-\>196 |
| src/fixgw/netfix/QtDb.py                                         |      147 |        0 |       10 |        0 |    100% |           |
| src/fixgw/netfix/\_\_init\_\_.py                                 |      217 |        0 |       48 |        0 |    100% |           |
| src/fixgw/netfix/db.py                                           |      429 |        0 |      110 |        0 |    100% |           |
| src/fixgw/netfix/wire.py                                         |       38 |        0 |        8 |        1 |     98% |   97-\>93 |
| src/fixgw/nmea\_fix.py                                           |       61 |        2 |       30 |        1 |     97% |87-88, 143-\>148 |
| src/fixgw/plugin.py                                              |       98 |        2 |       18 |        0 |     98% |  154, 157 |
| src/fixgw/plugins/X728/\_\_init\_\_.py                           |       71 |       71 |       18 |        0 |      0% |    21-109 |
| src/fixgw/plugins/\_\_init\_\_.py                                |        0 |        0 |        0 |        0 |    100% |           |
| src/fixgw/plugins/annunciate.py                                  |      268 |        6 |      108 |        2 |     97% |156-157, 159-163, 374 |
| src/fixgw/plugins/avionicsduino/\_\_init\_\_.py                  |      116 |        7 |       28 |        2 |     94% |62, 76-78, 160, 171-172 |
| src/fixgw/plugins/avionicsduino/mapping.py                       |      132 |        8 |       72 |        4 |     93% |100, 112, 150, 249, 299-302 |
| src/fixgw/plugins/avionicsduino/protocol.py                      |       22 |        1 |        4 |        0 |     96% |       124 |
| src/fixgw/plugins/canaerospace/\_\_init\_\_.py                   |      127 |        9 |       24 |        2 |     91% |48-52, 65-67, 101-\>109, 169-\>176, 174-175 |
| src/fixgw/plugins/canaerospace/mapping.py                        |      176 |       15 |      102 |       10 |     90% |119, 121, 141, 189, 237, 240, 254, 274, 285, 324-\>333, 362-365, 383-384 |
| src/fixgw/plugins/canaerospace/protocol.py                       |       98 |        1 |       18 |        1 |     98% |       237 |
| src/fixgw/plugins/canfix/\_\_init\_\_.py                         |      117 |        0 |       32 |        0 |    100% |           |
| src/fixgw/plugins/canfix/mapping.py                              |      282 |        0 |      136 |        0 |    100% |           |
| src/fixgw/plugins/cas.py                                         |      472 |       24 |      192 |       19 |     94% |137, 154-155, 157, 166, 169, 180, 189, 194, 213, 216, 220-223, 230, 249, 264, 392, 484-\>exit, 490-491, 536, 644-\>649, 716-\>718, 753, 756 |
| src/fixgw/plugins/command.py                                     |      125 |        0 |       30 |        0 |    100% |           |
| src/fixgw/plugins/compute.py                                     |      741 |        7 |      424 |        7 |     99% |868, 870, 913, 915, 933, 935, 954 |
| src/fixgw/plugins/data\_playback/\_\_init\_\_.py                 |       75 |        0 |       24 |        0 |    100% |           |
| src/fixgw/plugins/data\_recorder/\_\_init\_\_.py                 |       95 |        0 |       30 |        0 |    100% |           |
| src/fixgw/plugins/db\_persister/\_\_init\_\_.py                  |       59 |        0 |        8 |        0 |    100% |           |
| src/fixgw/plugins/demo/\_\_init\_\_.py                           |      299 |       19 |      112 |       12 |     92% |88-89, 128-129, 170, 175, 177-178, 251-252, 272, 275, 321-322, 335-\>337, 342, 377, 434, 436, 439 |
| src/fixgw/plugins/demo/engine.py                                 |      135 |        0 |       48 |        0 |    100% |           |
| src/fixgw/plugins/demo/traffic.py                                |      110 |        2 |       16 |        0 |     98% |  158, 161 |
| src/fixgw/plugins/dimmer.py                                      |       10 |        0 |        0 |        0 |    100% |           |
| src/fixgw/plugins/dronecan/\_\_init\_\_.py                       |      179 |        7 |       40 |        1 |     96% |119-122, 186-\>188, 203-204, 251-252 |
| src/fixgw/plugins/dronecan/driver.py                             |       33 |        1 |       10 |        1 |     95% |        46 |
| src/fixgw/plugins/dronecan/mapping.py                            |      248 |        3 |      120 |        4 |     98% |182, 184, 371, 477-\>exit |
| src/fixgw/plugins/dynon/\_\_init\_\_.py                          |       53 |        0 |       10 |        0 |    100% |           |
| src/fixgw/plugins/fgfs/\_\_init\_\_.py                           |      254 |       20 |       80 |       10 |     91% |103, 141, 172, 182-183, 278-\>276, 281-283, 291-\>297, 306-307, 316-\>318, 320-321, 329-330, 342-343, 347-349, 350-\>353, 409-\>411, 412, 419 |
| src/fixgw/plugins/flightplan/\_\_init\_\_.py                     |      342 |       19 |       76 |       10 |     93% |79-80, 202, 302-\>exit, 311, 314, 344-345, 353, 387-\>391, 398, 458, 461-463, 532-534, 586-587, 602, 619-\>621 |
| src/fixgw/plugins/flightplan/engine.py                           |     1323 |       25 |      510 |       22 |     97% |280, 282, 284-287, 294, 669, 671, 1045, 1280-\>1282, 1329, 1366-1367, 1449, 1511-\>1504, 1529, 1535, 1591, 1758-\>1761, 1947, 2012-2013, 2036-2037, 2042-\>2044, 2046, 2108, 2138 |
| src/fixgw/plugins/fpl\_exchange/\_\_init\_\_.py                  |      342 |       22 |      100 |       11 |     92% |94-95, 146, 157-158, 291-\>exit, 325, 333, 355, 358-359, 361, 366, 399, 424-425, 431-435, 488-\>491, 492-494 |
| src/fixgw/plugins/fpl\_exchange/fpl.py                           |      343 |       14 |      152 |       15 |     94% |143, 158-\>exit, 162, 200, 258-261, 272, 316-\>exit, 318, 368-\>exit, 380, 387, 426-\>429, 506, 508, 513 |
| src/fixgw/plugins/garmin\_gnx375/\_\_init\_\_.py                 |        9 |        0 |        0 |        0 |    100% |           |
| src/fixgw/plugins/gdl90\_out/\_\_init\_\_.py                     |      370 |       21 |      128 |       12 |     93% |145-\>148, 160-\>159, 180-184, 257-258, 276, 342-\>346, 352, 391, 422-\>424, 440, 490, 505-506, 532-536, 553-\>555, 556, 559 |
| src/fixgw/plugins/gdl90\_out/messages.py                         |      115 |        2 |       32 |        1 |     98% |   180-181 |
| src/fixgw/plugins/gpsd/\_\_init\_\_.py                           |       60 |        1 |       14 |        1 |     97% |        48 |
| src/fixgw/plugins/grand\_rapids\_eis/\_\_init\_\_.py             |      154 |        0 |       20 |        1 |     99% |   94-\>43 |
| src/fixgw/plugins/ifly/\_\_init\_\_.py                           |       64 |        0 |       24 |        0 |    100% |           |
| src/fixgw/plugins/knobster/\_\_init\_\_.py                       |      213 |       46 |       62 |        6 |     79% |53-54, 59-86, 89-92, 95-102, 105-112, 149-\>151, 159-\>161, 170-\>exit, 250-\>254, 256-\>248, 291 |
| src/fixgw/plugins/knobster/protocol.py                           |       57 |        1 |       10 |        1 |     97% |       106 |
| src/fixgw/plugins/mavlink/Mav.py                                 |      343 |        0 |      180 |       15 |     97% |223-\>exit, 240-\>exit, 245-\>exit, 265-\>275, 275-\>exit, 419-\>exit, 440-\>exit, 539-\>541, 541-\>551, 548-\>551, 554-\>559, 568-\>exit, 610-\>exit, 641-\>644, 662-\>exit |
| src/fixgw/plugins/mavlink/\_\_init\_\_.py                        |       90 |        0 |       16 |        0 |    100% |           |
| src/fixgw/plugins/mavlink/autopilot.py                           |      147 |        4 |       54 |        4 |     96% |166, 234-\>236, 259-260, 268 |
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
| src/fixgw/plugins/netfix/\_\_init\_\_.py                         |      420 |        5 |      152 |        4 |     98% |198-\>200, 301-303, 487-489, 617, 621-\>exit, 622-\>exit |
| src/fixgw/plugins/onspeed/\_\_init\_\_.py                        |      209 |        7 |       64 |        4 |     96% |147-148, 159-160, 224-225, 230, 281-\>274, 320-\>322, 351-\>353 |
| src/fixgw/plugins/onspeed/sentence.py                            |       45 |        0 |       14 |        0 |    100% |           |
| src/fixgw/plugins/quorum/\_\_init\_\_.py                         |       52 |        0 |       14 |        0 |    100% |           |
| src/fixgw/plugins/rais/\_\_init\_\_.py                           |       47 |        0 |        8 |        0 |    100% |           |
| src/fixgw/plugins/rpi\_bmp085/Adafruit\_BMP/BMP085.py            |      139 |      139 |       12 |        0 |      0% |    22-215 |
| src/fixgw/plugins/rpi\_bmp085/Adafruit\_BMP/\_\_init\_\_.py      |        0 |        0 |        0 |        0 |    100% |           |
| src/fixgw/plugins/rpi\_bmp085/\_\_init\_\_.py                    |       55 |       55 |        6 |        0 |      0% |    24-116 |
| src/fixgw/plugins/rpi\_bno055/Adafruit\_BNO055/BNO055.py         |      351 |      351 |       48 |        0 |      0% |    23-726 |
| src/fixgw/plugins/rpi\_bno055/Adafruit\_BNO055/\_\_init\_\_.py   |        0 |        0 |        0 |        0 |    100% |           |
| src/fixgw/plugins/rpi\_bno055/\_\_init\_\_.py                    |       79 |       79 |       16 |        0 |      0% |    24-138 |
| src/fixgw/plugins/rpi\_button/\_\_init\_\_.py                    |       51 |       51 |       10 |        0 |      0% |    24-116 |
| src/fixgw/plugins/rpi\_mcp3008/Adafruit\_MCP3008/MCP3008.py      |       33 |       33 |        6 |        0 |      0% |     22-96 |
| src/fixgw/plugins/rpi\_mcp3008/Adafruit\_MCP3008/\_\_init\_\_.py |        1 |        1 |        0 |        0 |      0% |         1 |
| src/fixgw/plugins/rpi\_mcp3008/\_\_init\_\_.py                   |       72 |       72 |        8 |        0 |      0% |    24-178 |
| src/fixgw/plugins/rpi\_rotary\_encoder/\_\_init\_\_.py           |       67 |       14 |       16 |        2 |     76% |109, 116, 123, 135-136, 143-144, 150-155, 160 |
| src/fixgw/plugins/rpi\_virtualwire/\_\_init\_\_.py               |       72 |       17 |       12 |        1 |     74% |71-72, 99, 102-104, 116-117, 124-125, 131-136, 141 |
| src/fixgw/plugins/rpi\_virtualwire/virtualwire/\_\_init\_\_.py   |        0 |        0 |        0 |        0 |    100% |           |
| src/fixgw/plugins/rpi\_virtualwire/virtualwire/virtualwire.py    |      184 |      184 |       78 |        0 |      0% |    14-376 |
| src/fixgw/plugins/rtl\_433/\_\_init\_\_.py                       |      166 |        0 |       80 |        0 |    100% |           |
| src/fixgw/plugins/sdr\_vor/\_\_init\_\_.py                       |      235 |       22 |       56 |       10 |     87% |54-56, 91, 96-\>103, 100-102, 120-124, 127-128, 130, 262-266, 271, 342-\>344, 345 |
| src/fixgw/plugins/sdr\_vor/dsp.py                                |      191 |        2 |       22 |        1 |     99% |   227-228 |
| src/fixgw/plugins/shadin/\_\_init\_\_.py                         |       54 |        0 |       14 |        0 |    100% |           |
| src/fixgw/plugins/skel.py                                        |       35 |        0 |        6 |        0 |    100% |           |
| src/fixgw/plugins/state\_persist/\_\_init\_\_.py                 |       90 |       13 |       22 |        6 |     83% |73-77, 83, 87-\>exit, 102-103, 110-111, 122, 123-\>125, 144-\>146, 147, 150 |
| src/fixgw/plugins/stratux/\_\_init\_\_.py                        |      189 |        2 |       66 |        3 |     98% |200, 223, 253-\>258 |
| src/fixgw/plugins/stratux/category.py                            |      104 |        1 |       62 |        2 |     98% |113, 123-\>133 |
| src/fixgw/plugins/stratux/fisb.py                                |      165 |        9 |       62 |       11 |     91% |125, 155, 180, 187, 189-\>191, 194-\>210, 207-\>209, 242, 251, 254, 290-291 |
| src/fixgw/plugins/stratux/gdl90.py                               |      107 |        2 |       36 |        2 |     97% |   76, 260 |
| src/fixgw/plugins/stratux/nexrad.py                              |      265 |        4 |      106 |        7 |     97% |108, 143, 260-\>262, 263-264, 333-\>exit, 339-\>exit, 460-\>462 |
| src/fixgw/plugins/stratux/ownship.py                             |       28 |        1 |       12 |        1 |     95% |        78 |
| src/fixgw/plugins/stratux/status.py                              |       89 |        0 |       26 |        1 |     99% | 167-\>170 |
| src/fixgw/plugins/stratux/traffic.py                             |      185 |        3 |       82 |        3 |     98% |139-\>146, 160, 169-\>exit, 264-265 |
| src/fixgw/plugins/stratux/weather.py                             |      283 |       15 |      124 |       19 |     92% |94, 158, 161, 169-170, 185, 198, 203, 213, 225, 254, 259-\>274, 263-\>274, 273, 316, 328, 339, 353-\>356, 401-\>exit, 407-\>exit, 506-\>502 |
| src/fixgw/plugins/strom\_pi/\_\_init\_\_.py                      |      116 |        0 |       16 |        3 |     98% |113-\>117, 117-\>131, 118-\>131 |
| src/fixgw/plugins/system.py                                      |       93 |        0 |       48 |        0 |    100% |           |
| src/fixgw/plugins/tessera/\_\_init\_\_.py                        |      388 |       20 |      142 |        9 |     95% |115-117, 125-126, 136-137, 143-144, 399-400, 403-404, 420-\>exit, 433, 480-481, 511-512, 545, 588-\>590, 591 |
| src/fixgw/plugins/tessera/autopilot.py                           |       83 |        4 |       34 |        2 |     95% |85, 138, 167-168 |
| src/fixgw/plugins/tessera/page.py                                |      177 |       11 |       80 |        9 |     92% |108, 184, 192, 218-219, 233, 297, 301, 310, 328, 333 |
| src/fixgw/plugins/tessera/protocol.py                            |       85 |        2 |       16 |        0 |     98% |   208-209 |
| src/fixgw/plugins/test.py                                        |       27 |        0 |        2 |        0 |    100% |           |
| src/fixgw/plugins/xplane/\_\_init\_\_.py                         |      328 |       42 |      130 |       13 |     88% |162, 184, 199, 271-\>276, 373-374, 388-391, 425-426, 448-451, 457-458, 468-474, 482-483, 503-505, 512, 513-\>515, 516, 520, 522, 533-536, 539-540, 544, 577, 579 |
| src/fixgw/plugins/xplane/adf.py                                  |      123 |        2 |       38 |        2 |     98% |  131, 144 |
| src/fixgw/plugins/xplane/autopilot.py                            |      338 |       13 |      140 |        6 |     95% |325, 365, 409-\>exit, 419-426, 519, 562-\>564, 612-615 |
| src/fixgw/quorum.py                                              |        5 |        0 |        0 |        0 |    100% |           |
| src/fixgw/raim/\_\_init\_\_.py                                   |        3 |        0 |        0 |        0 |    100% |           |
| src/fixgw/raim/almanac.py                                        |       91 |        1 |       22 |        1 |     98% |       106 |
| src/fixgw/raim/availability.py                                   |      100 |        0 |       34 |        0 |    100% |           |
| src/fixgw/raim/fd.py                                             |      110 |        4 |       38 |        5 |     94% |51-\>57, 64-\>78, 69, 72, 118-\>127, 166-167 |
| src/fixgw/server.py                                              |      269 |        0 |      104 |        0 |    100% |           |
| src/fixgw/sim/\_\_init\_\_.py                                    |        0 |        0 |        0 |        0 |    100% |           |
| src/fixgw/sim/\_\_main\_\_.py                                    |       87 |       87 |       16 |        0 |      0% |     4-116 |
| src/fixgw/sim/aircraft.py                                        |       75 |        4 |       12 |        3 |     92% |68-70, 92, 112-\>exit |
| src/fixgw/sim/checks.py                                          |      396 |       28 |      202 |        6 |     92% |85, 253, 313, 374, 430, 471-\>476, 481-508 |
| src/fixgw/sim/cifp.py                                            |      165 |       15 |       94 |       16 |     88% |37, 46, 54, 57, 123-\>118, 126, 164, 177, 192, 194, 196, 214, 233, 251, 266, 287 |
| src/fixgw/sim/fplroute.py                                        |      144 |       12 |       78 |        5 |     90% |79, 82-89, 128, 146, 214 |
| src/fixgw/sim/generator.py                                       |      220 |        7 |       98 |        6 |     96% |122-123, 239-240, 265, 276, 294-\>296, 312, 314-\>317 |
| src/fixgw/sim/live.py                                            |      119 |        4 |       32 |        5 |     94% |64, 157-158, 162-\>164, 172-\>174, 184, 190-\>exit |
| src/fixgw/sim/profile.py                                         |      172 |       14 |      104 |       14 |     90% |70, 82, 91, 100, 111, 143, 146, 166, 181, 187, 189, 199, 208, 210 |
| src/fixgw/sim/refnav.py                                          |      480 |       14 |      174 |       18 |     95% |168-\>175, 208, 227, 231, 233, 427, 466, 495, 505, 510, 528-\>exit, 530-\>exit, 548, 604-\>607, 611-612, 682-\>685, 745, 767 |
| src/fixgw/status.py                                              |       66 |        0 |       16 |        0 |    100% |           |
| src/fixgw/tools/\_\_init\_\_.py                                  |        0 |        0 |        0 |        0 |    100% |           |
| src/fixgw/tools/avionicsduino\_sim.py                            |       68 |       32 |       16 |        2 |     52% |59-\>63, 135-180, 184 |
| src/fixgw/tools/canas\_sim.py                                    |       67 |       41 |       12 |        1 |     37% |74-79, 89-90, 118-170, 174 |
| src/fixgw/tools/dronecan\_sim.py                                 |       95 |        4 |       18 |        2 |     95% |215, 233-234, 241 |
| src/fixgw/tools/export\_param\_schema.py                         |       73 |       16 |       32 |        6 |     77% |110-\>109, 129, 135-\>134, 150-151, 173, 190-202, 206 |
| src/fixgw/version.py                                             |        2 |        0 |        0 |        0 |    100% |           |
| **TOTAL**                                                        | **19906** | **2195** | **6834** |  **419** | **89%** |           |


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