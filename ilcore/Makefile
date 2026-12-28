# SPDX-License-Identifier: GPL-2.0-or-later
#
# Our own inner loop's core (ILOOP2). Nothing outside this directory feeds
# the build. `make` builds the shared library the bench host and the tests
# load through ctypes; `make check` builds and runs the core's own vectors.
# A missing compiler fails the build: CI must not skip the core.

CC ?= cc
CFLAGS ?= -O2
WARN = -std=c99 -Wall -Wextra -Werror -pedantic
LIB = libilcore.so

all: $(LIB)

$(LIB): ilcore.c ilcore.h
	$(CC) $(WARN) $(CFLAGS) -fPIC -shared -o $@ ilcore.c -lm

vectors: vectors.c ilcore.c ilcore.h
	$(CC) $(WARN) $(CFLAGS) -o $@ vectors.c ilcore.c -lm

check: vectors
	./vectors

clean:
	rm -f $(LIB) vectors

.PHONY: all check clean
