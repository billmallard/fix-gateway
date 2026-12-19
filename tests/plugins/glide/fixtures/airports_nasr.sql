-- GLIDE3 golden-file fixture (fix-gateway tests/plugins/glide/fixtures;
-- its twin is in pyEfis). A NASR airports pack as makerplane-data builds it,
-- cut to the columns the two readers query: an icao_id column, site_type
-- and state, and a pack_meta kind. Both repos load this file into SQLite and
-- assert their reader against golden.json. Change it in both or neither.
CREATE TABLE pack_meta (key TEXT PRIMARY KEY, value TEXT);
INSERT INTO pack_meta VALUES ('kind', 'navdata'), ('id', 'nasr-airports'), ('cycle', '2612');
CREATE TABLE airports (site_no TEXT PRIMARY KEY, icao TEXT NOT NULL, name TEXT,
    lat REAL, lon REAL, elev_ft REAL, state TEXT, icao_id TEXT, site_type TEXT);
CREATE TABLE runways (site_no TEXT, rwy_id TEXT, length_ft INTEGER);
-- An ICAO ident: the canonical ident is icao_id, the FAA ident an alias.
INSERT INTO airports VALUES ('02095.*A', 'SBA', 'SANTA BARBARA MUNI', 34.4262, -119.8404, 13.0, 'CA', 'KSBA', 'A');
INSERT INTO runways VALUES ('02095.*A', '07/25', 6052), ('02095.*A', '15L/33R', 4184), ('02095.*A', '15R/33L', 4179);
-- Alaska: icao_id PANC, never the K form.
INSERT INTO airports VALUES ('50017.*A', 'ANC', 'TED STEVENS ANCHORAGE INTL', 61.1744, -149.9982, 151.0, 'AK', 'PANC', 'A');
INSERT INTO runways VALUES ('50017.*A', '07L/25R', 10600), ('50017.*A', '15/33', 10960);
-- No ICAO ident: the FAA ident stands.
INSERT INTO airports VALUES ('03303.*A', '06C', 'SCHAUMBURG RGNL', 41.9893, -88.1012, 801.0, 'IL', '', 'A');
INSERT INTO runways VALUES ('03303.*A', '11/29', 3800);
-- A heliport: both readers leave it out (pyEfis's exclude_site_types {"H"}).
INSERT INTO airports VALUES ('02100.*H', 'CA01', 'A HELIPORT', 34.40, -119.80, 60.0, 'CA', NULL, 'H');
-- A seaplane base: listed, with no runway.
INSERT INTO airports VALUES ('17001.*C', 'W55', 'KENMORE AIR HARBOR', 47.6290, -122.3390, 14.0, 'WA', NULL, 'C');
-- No facility type (a pack built before the column filled it): listed.
INSERT INTO airports VALUES ('02200.*A', 'L52', 'OCEANO COUNTY', 35.1013, -120.6224, 14.0, 'CA', NULL, NULL);
INSERT INTO runways VALUES ('02200.*A', '11/29', 2325);
-- No elevation: loaded, never in a glide list (no arrival height to test).
INSERT INTO airports VALUES ('02300.*A', 'XYZ', 'NO ELEVATION', 35.0, -120.0, NULL, 'CA', 'KXYZ', 'A');
-- No ident: skipped by both.
INSERT INTO airports VALUES ('02400.*A', '', 'NO IDENT', 35.5, -120.5, 100.0, 'CA', NULL, 'A');
