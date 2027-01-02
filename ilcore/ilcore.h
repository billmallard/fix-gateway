/* SPDX-License-Identifier: GPL-2.0-or-later
 *
 * Our own inner loop's core (ILOOP2, fix-gateway#721): step 3 of
 * doc/own_inner_loop.md, in pitch and in roll, as rescoped by ATTSEAM1.
 * A commanded pitch and bank to an elevator and an aileron, with the
 * limits that trust no command (section 4; doc/flight_guidance.md 9.11
 * item 2), the state-keyed recovery, the AOA limit, the sensor losses and
 * the air-data response check, the bumpless engage, and the pitch effort
 * for AP TRIM (section 5).
 *
 * C99, float32, no heap, no I/O, no clock. Every loop has a fixed bound
 * and all state is the caller's struct. The host owns the sensors, the
 * bus, the clutch and the time step. Nothing outside this directory feeds
 * its build (doc/own_inner_loop.md section 2), so it can be lifted onto
 * its own microcontroller (ILOOP6) with its history and no edits.
 *
 * Units: degrees, degrees per second, knots, feet, feet per minute,
 * seconds. Surfaces are a fraction of full travel, -1 to 1, nose up and
 * right wing down positive, about the servo's trim point.
 */
#ifndef ILCORE_H
#define ILCORE_H

#ifdef __cplusplus
extern "C" {
#endif

#define ILC_VERSION 1

/* Why the core let go (ilc_outputs.reason), and what it says (ilc_reason_text). */
enum ilc_reason {
    ILC_OK = 0,
    ILC_PITCH_SENSOR_LOST,  /* attitude or body rates old or bad: one AHRS gives both axes */
    ILC_AIR_DATA_LOST,      /* altitude or vertical speed old or bad, or the response check */
    ILC_NO_AIRSPEED         /* asked to engage with no airspeed ever heard */
};

/* What holds while engaged (ilc_outputs.flags). */
#define ILC_F_RECOVERY      0x0001u  /* the state-keyed recovery is flying */
#define ILC_F_PITCH_CLIP    0x0002u  /* the pitch command was outside the pitch limits */
#define ILC_F_BANK_CLIP     0x0004u  /* the bank command was outside the bank limit */
#define ILC_F_ELEV_LIMIT    0x0008u  /* the elevator at its authority for elev_limit_s */
#define ILC_F_AIRSPEED_LOST 0x0010u  /* the schedule and the turn law hold the last good airspeed */
#define ILC_F_AOA_LOST      0x0020u  /* the AOA limit is off: the vane is old, bad or disagrees */
#define ILC_F_AOA_LIMIT     0x0040u  /* the AOA limit is holding the pitch */
#define ILC_F_ELEV_SAT      0x0080u  /* the elevator is at its authority or its rate this step */
#define ILC_F_AIL_SAT       0x0100u  /* the aileron likewise */
#define ILC_F_OVERRIDE      0x0200u  /* the host says the pilot is on the controls: no integrating */
#define ILC_F_PITCH_SLEW    0x0400u  /* the pitch flown is still slewing to the command */
#define ILC_F_BANK_SLEW     0x0800u  /* the bank flown likewise */

typedef struct {
    /* Pitch, step 3: de = de_i + s [k_t (theta_c - theta) - k_q (q - q_turn)] + de_turn */
    float k_t;              /* travel per deg of pitch error */
    float k_q;              /* travel per deg/s of pitch rate */
    float k_ti;             /* travel per deg s: de_i integrates s k_ti (theta_c - theta) */
    float k_turn;           /* travel per unit of 1/cos(bank) - 1 */
    /* Roll, step 3's twin: da = da_i + s [k_phi (phi_c - phi) - k_p p] */
    float k_phi;
    float k_p;
    float k_pi;             /* travel per deg s */
    /* The schedule: s = (v_ref / IAS)^2, clamped */
    float v_ref_kias;
    float s_min, s_max;
    /* Surfaces */
    float de_max;           /* authority, travel (0.5: half the yoke) */
    float de_rate;          /* travel per s */
    float da_max;
    float da_rate;
    float elev_limit_s;     /* at the authority this long: ILC_F_ELEV_LIMIT */
    /* Limits that trust no command */
    float pitch_min, pitch_max;     /* deg */
    float bank_max;                 /* deg; the turn terms are 0 above it */
    float roll_rate;                /* deg/s: the bank command's slew */
    float dn_normal;                /* g about 1/cos(bank): the pitch command's rate */
    float dn_rec_up, dn_rec_down;   /* g, in the recovery */
    /* The recovery, keyed on the state */
    float rec_pitch_min, rec_pitch_max, rec_bank;           /* it enters outside these */
    float rec_exit_pitch_min, rec_exit_pitch_max, rec_exit_bank, rec_exit_s;
    float rec_unload_bank;          /* no pull and no turn terms over this bank in the recovery */
    /* AOA, normalised 0 at zero lift and 1 at the stall */
    float aoa_max;
    float aoa_deg_per_unit;         /* pitch per unit of normalised AOA, for the limit */
    /* Sensors */
    float sensor_timeout_s;         /* older than this, a sensor is lost */
    /* The air-data response check: pitch moved more than rc_pitch_deg
     * between rc_window_s and rc_lag_s ago, and the vertical speed moved
     * less than rc_fraction of TAS x sin(that) since rc_window_s ago, in
     * its direction */
    float rc_pitch_deg, rc_window_s, rc_lag_s, rc_fraction;
    /* 9.11 item 2 (ILBOUND1): the pitch command may lead its slew by this
     * many deg, the guidance law's own lead step at a rate change */
    float pitch_step;
} ilc_params;

typedef struct {
    float dt;               /* s since the last step, on the simulator's clock; 0 moves nothing */
    int engage;             /* 1: engage, or stay engaged; 0: let go */
    float pitch_cmd;        /* deg, ILPCMD */
    float bank_cmd;         /* deg, ILRCMD */
    /* Sensors, each with its age in s; a negative age is bad or never heard */
    float theta, phi;       /* deg */
    float att_age;
    float q, p;             /* body rates, deg/s */
    float rate_age;
    float ias_kt, tas_kt;
    float airspeed_age;
    float alt_ft, vs_fpm;
    float air_age;
    float aoa;              /* normalised */
    float aoa_age;          /* negative where no vane is fitted; a bad vane is old */
    int aoa_agrees;         /* the vane agrees with the lift-implied value (FGCSPD's 9.7) */
    /* The surfaces where they are now: the servo's position sense */
    float de_now, da_now;
    int override;           /* the host senses the pilot on the controls */
} ilc_inputs;

typedef struct {
    int engaged;
    float de, da;           /* travel, -1 to 1 */
    float pitch_flown;      /* deg: the command as flown, after the limits (ILPITCH) */
    float bank_flown;       /* deg (ILROLL) */
    float peff;             /* % of travel from trim, nose up positive, unfiltered (ILPEFF) */
    float de_i;             /* the elevator integrator: a diagnostic */
    float s;                /* the schedule used */
    unsigned flags;
    int reason;             /* why it let go this step, or ILC_OK */
} ilc_outputs;

#define ILC_RC_N 32         /* response-check samples: rc_window_s at ILC_RC_N / rc_window_s Hz */

typedef struct {
    int engaged;
    float theta_c, phi_c;
    float de_i, da_i;
    float de, da;
    float ias_good, tas_good;   /* the last good airspeed */
    int ias_heard;
    int recovery;
    float rec_ok_s;             /* how long the exit conditions have held */
    float elev_at_limit_s;
    /* The response check's samples, oldest overwritten first */
    float rc_theta[ILC_RC_N], rc_vs[ILC_RC_N];
    int rc_count, rc_next;
    float rc_since;             /* s since the last sample */
    float track_p;              /* the pitch slew's own place: theta_c leads it by pitch_step */
    int lead_ok;                /* the lead is allowed: cleared by the recovery and the AOA
                                 * limit, set again once the command has caught up */
} ilc_state;

void ilc_default_params(ilc_params *p);
void ilc_reset(ilc_state *s);
void ilc_step(ilc_state *s, const ilc_inputs *in, const ilc_params *p, ilc_outputs *out);
const char *ilc_reason_text(int reason);
unsigned ilc_sizes(unsigned which);     /* sizeof each struct, for a host's binding check */

#ifdef __cplusplus
}
#endif
#endif
