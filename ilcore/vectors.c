/* SPDX-License-Identifier: GPL-2.0-or-later
 *
 * The core's own vectors (ILOOP2): what must hold on any target, with no
 * host and no airplane. The closed-loop tests fly it on a model through
 * ctypes (fix-gateway tests/ilcore/); these travel with the source.
 */
#include <math.h>
#include <stdio.h>

#include "ilcore.h"

static int failures;

static void expect(int ok, const char *what)
{
    if (!ok) {
        printf("FAIL: %s\n", what);
        failures++;
    }
}

static ilc_inputs level(void)
{
    ilc_inputs in = {0};
    in.dt = 0.02f;
    in.engage = 1;
    in.theta = 2.0f;
    in.pitch_cmd = 2.0f;
    in.ias_kt = 140.0f;
    in.tas_kt = 157.0f;
    in.alt_ft = 8000.0f;
    in.aoa_age = -1.0f;
    in.de_now = 0.05f;
    return in;
}

int main(void)
{
    ilc_params p;
    ilc_state s;
    ilc_outputs out;
    ilc_inputs in;
    float de0;
    int i;

    ilc_default_params(&p);

    /* Engage: the elevator does not move, and ILENG is true on the first step. */
    ilc_reset(&s);
    in = level();
    in.q = 0.8f;
    ilc_step(&s, &in, &p, &out);
    expect(out.engaged == 1, "engaged on the first step with good sensors");
    expect(fabsf(out.de - 0.05f) < 1e-6f, "no elevator step at the engage");
    expect(fabsf(out.pitch_flown - 2.0f) < 1e-6f, "the pitch command starts at the pitch");

    /* An engage beyond the authority starts clamped inside it. */
    ilc_reset(&s);
    in = level();
    in.de_now = 0.9f;
    ilc_step(&s, &in, &p, &out);
    expect(out.de <= p.de_max + 1e-6f, "the engage is clamped to the authority");

    /* A sim pause (dt 0) moves nothing. */
    ilc_reset(&s);
    in = level();
    ilc_step(&s, &in, &p, &out);
    de0 = out.de;
    in.dt = 0.0f;
    in.pitch_cmd = 10.0f;
    for (i = 0; i < 100; i++)
        ilc_step(&s, &in, &p, &out);
    expect(out.de == de0 && out.pitch_flown == 2.0f, "a pause moves nothing");

    /* The pitch command is clipped to +15 deg and slewed. */
    ilc_reset(&s);
    in = level();
    in.pitch_cmd = 25.0f;
    for (i = 0; i < 2000; i++)
        ilc_step(&s, &in, &p, &out);
    expect(fabsf(out.pitch_flown - 15.0f) < 1e-3f, "the pitch command stops at +15");
    expect((out.flags & ILC_F_PITCH_CLIP) != 0u, "the clip is flagged");

    /* 9.11 item 2 (ILBOUND1): a 1 deg step, the law's lead at a rate
     * change, is flown at once; a 12 deg step leads the 0.2 g slew by
     * pitch_step and no more. */
    ilc_reset(&s);
    in = level();
    ilc_step(&s, &in, &p, &out);
    in.pitch_cmd = 3.0f;
    ilc_step(&s, &in, &p, &out);
    expect(fabsf(out.pitch_flown - 3.0f) < 1e-5f, "a 1 deg step is flown at once");
    ilc_reset(&s);
    in = level();
    ilc_step(&s, &in, &p, &out);
    in.pitch_cmd = 14.0f;
    for (i = 0; i < 50; i++)        /* 1 s */
        ilc_step(&s, &in, &p, &out);
    /* 0.2 g at 157 KTAS is 0.2 * 32.174 / (157 * 1.6878) rad/s, 1.39 deg/s */
    expect(fabsf(out.pitch_flown - (2.0f + 1.39f + p.pitch_step)) < 0.05f,
           "a 12 deg step leads the slew by pitch_step");

    /* Old attitude: the core lets go, and says why. */
    ilc_reset(&s);
    in = level();
    ilc_step(&s, &in, &p, &out);
    in.att_age = 0.5f;
    ilc_step(&s, &in, &p, &out);
    expect(out.engaged == 0 && out.reason == ILC_PITCH_SENSOR_LOST, "a lost attitude lets go");
    expect(out.de == in.de_now, "let go, the surface is the servo's own");

    /* Old air data likewise. */
    ilc_reset(&s);
    in = level();
    ilc_step(&s, &in, &p, &out);
    in.air_age = -1.0f;
    ilc_step(&s, &in, &p, &out);
    expect(out.engaged == 0 && out.reason == ILC_AIR_DATA_LOST, "lost air data lets go");

    /* A frozen static: the pitch moves 5 deg, the vertical speed stays 0. */
    ilc_reset(&s);
    in = level();
    for (i = 0; i < 400 && (i == 0 || out.engaged); i++) {
        in.theta = 2.0f + (i < 100 ? 0.0f : (i < 200 ? 0.05f * (float)(i - 100) : 5.0f));
        ilc_step(&s, &in, &p, &out);
    }
    expect(out.engaged == 0 && out.reason == ILC_AIR_DATA_LOST, "a frozen static fails the response check");

    /* No airspeed ever heard: no engage. */
    ilc_reset(&s);
    in = level();
    in.airspeed_age = -1.0f;
    ilc_step(&s, &in, &p, &out);
    expect(out.engaged == 0 && out.reason == ILC_NO_AIRSPEED, "no airspeed, no engage");

    if (failures) {
        printf("%d failed\n", failures);
        return 1;
    }
    printf("ilcore vectors: all passed\n");
    return 0;
}
