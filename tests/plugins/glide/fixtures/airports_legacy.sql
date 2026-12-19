-- GLIDE3 golden-file fixture, the legacy shape: a pack built before
-- icao_id and site_type (and with no pack_meta), as an old device may hold.
-- Both readers fall back to the K form of an all-letter three-character
-- FAA ident (wrong for ANC, which is PANC, the same way in both). Change it
-- in both repos or neither.
CREATE TABLE airports (site_no TEXT PRIMARY KEY, icao TEXT NOT NULL, name TEXT,
    lat REAL, lon REAL, elev_ft REAL);
CREATE TABLE runways (site_no TEXT, rwy_id TEXT, length_ft INTEGER);
INSERT INTO airports VALUES ('02095.*A', 'SBA', 'SANTA BARBARA MUNI', 34.4262, -119.8404, 13.0);
INSERT INTO runways VALUES ('02095.*A', '07/25', 6052), ('02095.*A', '15L/33R', 4184);
INSERT INTO airports VALUES ('50017.*A', 'ANC', 'TED STEVENS ANCHORAGE INTL', 61.1744, -149.9982, 151.0);
INSERT INTO runways VALUES ('50017.*A', '15/33', 10960);
INSERT INTO airports VALUES ('03303.*A', '06C', 'SCHAUMBURG RGNL', 41.9893, -88.1012, 801.0);
INSERT INTO runways VALUES ('03303.*A', '11/29', 3800);
INSERT INTO airports VALUES ('09999.*A', 'KXAB', 'A FOUR-LETTER K IDENT', 36.0, -119.0, 300.0);
INSERT INTO airports VALUES ('08888.*A', 'CA01', 'A FOUR-CHARACTER IDENT', 36.5, -119.5, 400.0);
INSERT INTO runways VALUES ('08888.*A', '01/19', 1800);
