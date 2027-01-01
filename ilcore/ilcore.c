/* SPDX-License-Identifier: GPL-2.0-or-later
 *
 * Our own inner loop's core (ILOOP2). The laws are doc/own_inner_loop.md's
 * step 3 and section 4, as rescoped by ATTSEAM1; ilcore.h says what goes
 * in and out. Every number in ilc_default_params is a proposal for the
 * X-Plane SR22 (README.md says where each comes from).
 */
#include <math.h>
#include <string.h>

#include "ilcore.h"

#define G_FTS2 32.174f          /* ft/s^2 */
#define KT_FTS 1.68781f         /* ft/s per kt */
#define KT_FPM 101.2686f        /* fpm per kt */
#define DEG 0.017453293f        /* rad per deg */
#define EPS 1e-6f

static float clampf(float x, float lo, float hi)
{
    return x < lo ? lo : (x > hi ? hi : x);
}

static float absf(float x)
{
    return x < 0.0f ? -x : x;
}

static int finite3(float a, float b, float c)
{
    return isfinite(a) && isfinite(b) && isfinite(c);
}

static int fresh(float age, float timeout)
{
    return age >= 0.0f && age <= timeout;
}

void ilc_default_params(ilc_params *p)
{
    memset(p, 0, sizeof *p);
    p->k_t = 0.10f;
    p->k_q = 0.05f;
    p->k_ti = 0.012f;
    p->k_turn = 0.0f;
    p->k_phi = 0.025f;
    p->k_p = 0.006f;
    p->k_pi = 0.0005f;
    p->v_ref_kias = 125.0f;
    p->s_min = 0.5f;
    p->s_max = 2.0f;
    p->de_max = 0.5f;
    p->de_rate = 0.5f;
    p->da_max = 0.5f;
    p->da_rate = 0.5f;
    p->elev_limit_s = 5.0f;
    p->pitch_min = -10.0f;
    p->pitch_max = 15.0f;
    p->bank_max = 60.0f;
    p->roll_rate = 15.0f;
    p->dn_normal = 0.2f;
    p->dn_rec_up = 0.5f;
    p->dn_rec_down = 0.3f;
    p->rec_pitch_min = -10.0f;
    p->rec_pitch_max = 15.0f;
    p->rec_bank = 45.0f;
    p->rec_exit_pitch_min = -8.0f;
    p->rec_exit_pitch_max = 13.0f;
    p->rec_exit_bank = 40.0f;
    p->rec_exit_s = 2.0f;
    p->rec_unload_bank = 30.0f;
    p->aoa_max = 0.7f;
    p->aoa_deg_per_unit = 14.0f;
    p->sensor_timeout_s = 0.2f;
    p->rc_pitch_deg = 3.0f;
    p->rc_window_s = 5.0f;
    p->rc_lag_s = 1.5f;
    p->rc_fraction = 0.5f;
    p->pitch_step = 1.5f;
}

void ilc_reset(ilc_state *s)
{
    memset(s, 0, sizeof *s);
}

const char *ilc_reason_text(int reason)
{
    switch (reason) {
    case ILC_OK: return "";
    case ILC_PITCH_SENSOR_LOST: return "Pitch sensor lost";
    case ILC_AIR_DATA_LOST: return "Air data lost";
    case ILC_NO_AIRSPEED: return "No airspeed";
    default: return "Inner loop fault";
    }
}

unsigned ilc_sizes(unsigned which)
{
    switch (which) {
    case 0: return (unsigned)sizeof(ilc_params);
    case 1: return (unsigned)sizeof(ilc_inputs);
    case 2: return (unsigned)sizeof(ilc_outputs);
    case 3: return (unsigned)sizeof(ilc_state);
    default: return 0u;
    }
}

/* The schedule on dynamic pressure, from the last good IAS. */
static float schedule(const ilc_state *s, const ilc_params *p)
{
    float r = p->v_ref_kias / (s->ias_good > 1.0f ? s->ias_good : 1.0f);
    return clampf(r * r, p->s_min, p->s_max);
}

/* The turn terms: 0 above the bank limit, and in the recovery over the
 * unload bank, so an overbank never reads as a commanded pull. */
static int turn_terms_on(const ilc_state *s, const ilc_params *p, float phi)
{
    if (absf(phi) > p->bank_max)
        return 0;
    if (s->recovery && absf(phi) > p->rec_unload_bank)
        return 0;
    return 1;
}

static float q_turn_dps(const ilc_state *s, const ilc_params *p, float phi)
{
    float v = s->tas_good * KT_FTS;
    float ph = phi * DEG;
    if (!turn_terms_on(s, p, phi) || v < 1.0f)
        return 0.0f;
    return G_FTS2 / v * sinf(ph) * tanf(ph) / DEG;
}

static float de_turn_of(const ilc_state *s, const ilc_params *p, float phi, float sched)
{
    if (!turn_terms_on(s, p, phi))
        return 0.0f;
    return sched * p->k_turn * (1.0f / cosf(phi * DEG) - 1.0f);
}

static void rc_clear(ilc_state *s)
{
    s->rc_count = s->rc_next = 0;
    s->rc_since = 0.0f;
}

/* Samples back from the newest, 0 the newest. */
static int rc_at(const ilc_state *s, int back)
{
    int i = s->rc_next - 1 - back;
    while (i < 0)
        i += ILC_RC_N;
    return i;
}

/* The air-data response check (section 4): 1 when it fails. */
static int rc_fails(ilc_state *s, const ilc_inputs *in, const ilc_params *p, float dt)
{
    float h = p->rc_window_s / (float)(ILC_RC_N - 2);
    int win, lag;
    float dth, want, moved;
    if (h <= 0.0f)
        return 0;
    s->rc_since += dt;
    if (s->rc_count > 0 && s->rc_since < h)
        return 0;
    s->rc_since = 0.0f;
    s->rc_theta[s->rc_next] = in->theta;
    s->rc_vs[s->rc_next] = in->vs_fpm;
    s->rc_next = (s->rc_next + 1) % ILC_RC_N;
    if (s->rc_count < ILC_RC_N)
        s->rc_count++;
    win = (int)(p->rc_window_s / h + 0.5f);
    lag = (int)(p->rc_lag_s / h + 0.5f);
    if (win >= s->rc_count || lag >= win)
        return 0;
    dth = s->rc_theta[rc_at(s, lag)] - s->rc_theta[rc_at(s, win)];
    if (absf(dth) <= p->rc_pitch_deg)
        return 0;
    want = p->rc_fraction * s->tas_good * KT_FPM * sinf(absf(dth) * DEG);
    moved = (in->vs_fpm - s->rc_vs[rc_at(s, win)]) * (dth > 0.0f ? 1.0f : -1.0f);
    return moved < want;
}

static void let_go(ilc_state *s, const ilc_inputs *in, ilc_outputs *out, int reason)
{
    s->engaged = 0;
    out->engaged = 0;
    out->de = in->de_now;
    out->da = in->da_now;
    out->reason = reason;
}

static void engage(ilc_state *s, const ilc_inputs *in, const ilc_params *p)
{
    float sched, qt, dt0;
    s->engaged = 1;
    s->recovery = 0;
    s->rec_ok_s = 0.0f;
    s->elev_at_limit_s = 0.0f;
    rc_clear(s);
    /* Each step starts where the airplane is (section 5). */
    s->theta_c = s->track_p = in->theta;
    s->lead_ok = 1;
    s->phi_c = in->phi;
    s->de = clampf(in->de_now, -p->de_max, p->de_max);
    s->da = clampf(in->da_now, -p->da_max, p->da_max);
    sched = schedule(s, p);
    qt = q_turn_dps(s, p, in->phi);
    dt0 = de_turn_of(s, p, in->phi, sched);
    s->de_i = clampf(s->de - sched * (-p->k_q * (in->q - qt)) - dt0, -p->de_max, p->de_max);
    s->da_i = clampf(s->da - sched * (-p->k_p * in->p), -p->da_max, p->da_max);
}

static void recovery_state(ilc_state *s, const ilc_inputs *in, const ilc_params *p, float dt)
{
    int outside = in->theta < p->rec_pitch_min || in->theta > p->rec_pitch_max
                  || absf(in->phi) > p->rec_bank;
    int inside = in->theta >= p->rec_exit_pitch_min && in->theta <= p->rec_exit_pitch_max
                 && absf(in->phi) < p->rec_exit_bank;
    if (!s->recovery) {
        if (outside) {
            s->recovery = 1;
            s->rec_ok_s = 0.0f;
            s->theta_c = s->track_p = in->theta;    /* it starts at the current pitch */
            s->lead_ok = 0;
        }
        return;
    }
    if (inside) {
        s->rec_ok_s += dt;
        if (s->rec_ok_s >= p->rec_exit_s)
            s->recovery = 0;
    } else {
        s->rec_ok_s = 0.0f;
    }
}

static unsigned shape_pitch(ilc_state *s, const ilc_inputs *in, const ilc_params *p, float dt)
{
    unsigned flags = 0u;
    float v = s->tas_good * KT_FTS;
    float up, down, target, step, lead;
    float rate = (v > 1.0f ? G_FTS2 / v : 0.0f) / DEG;     /* deg/s per g */
    if (s->recovery) {
        up = absf(in->phi) > p->rec_unload_bank ? 0.0f : p->dn_rec_up * rate;
        down = p->dn_rec_down * rate;
    } else {
        up = down = p->dn_normal * rate;
    }
    target = clampf(in->pitch_cmd, p->pitch_min, p->pitch_max);
    if (target != in->pitch_cmd)
        flags |= ILC_F_PITCH_CLIP;
    /* The slew tracks the command at the band's rate; the command may lead
     * it by pitch_step, the law's own lead, as 9.11 item 2 allows
     * (fixgw.inner_loop.Bounds): a 1 deg step at a rate change is flown at
     * once, a larger change at the band's rate. No lead in the recovery,
     * whose rates are the load factor itself, nor after it or the AOA limit
     * until the command has caught up, so leaving either is smooth. A pause
     * (dt 0) moves nothing, the lead included. */
    if (dt <= 0.0f)
        return flags;
    step = clampf(target - s->track_p, -down * dt, up * dt);
    s->track_p += step;
    lead = (s->lead_ok && !s->recovery) ? p->pitch_step : 0.0f;
    s->theta_c = clampf(target, s->track_p - (down > 0.0f ? lead : 0.0f),
                        s->track_p + (up > 0.0f ? lead : 0.0f));
    if (absf(target - s->theta_c) <= 0.05f)
        s->lead_ok = 1;
    if (absf(target - s->theta_c) > 0.05f)
        flags |= ILC_F_PITCH_SLEW;
    return flags;
}

static unsigned aoa_limit(ilc_state *s, const ilc_inputs *in, const ilc_params *p)
{
    float most;
    if (in->aoa_age < 0.0f)
        return 0u;                      /* no vane fitted */
    if (!fresh(in->aoa_age, p->sensor_timeout_s) || !in->aoa_agrees || !isfinite(in->aoa))
        return ILC_F_AOA_LOST;
    most = in->theta + (p->aoa_max - in->aoa) * p->aoa_deg_per_unit;
    if (s->theta_c > most) {
        s->theta_c = most;              /* back-calculated: leaving it is smooth */
        if (s->track_p > most)
            s->track_p = most;
        s->lead_ok = 0;
        return ILC_F_AOA_LIMIT;
    }
    return 0u;
}

static unsigned shape_bank(ilc_state *s, const ilc_inputs *in, const ilc_params *p, float dt)
{
    unsigned flags = 0u;
    float target = clampf(in->bank_cmd, -p->bank_max, p->bank_max);
    float step;
    if (target != in->bank_cmd)
        flags |= ILC_F_BANK_CLIP;
    step = clampf(target - s->phi_c, -p->roll_rate * dt, p->roll_rate * dt);
    s->phi_c += step;
    if (absf(target - s->phi_c) > 0.05f)
        flags |= ILC_F_BANK_SLEW;
    return flags;
}

/* One surface: authority, rate, and an integrator that stops only in the
 * direction that drives further into a clip (section 3, anti-windup). */
static int surface(float want, float *pos, float most, float rate, float dt,
                   float *integ, float di, int freeze_up)
{
    float lo = *pos - rate * dt, hi = *pos + rate * dt;
    float got = clampf(clampf(want, -most, most), lo, hi);
    int sat_hi = want > got + EPS, sat_lo = want < got - EPS;
    if ((sat_hi || freeze_up) && di > 0.0f)
        di = 0.0f;
    if (sat_lo && di < 0.0f)
        di = 0.0f;
    *integ = clampf(*integ + di, -most, most);
    *pos = got;
    return sat_hi || sat_lo;
}

void ilc_step(ilc_state *s, const ilc_inputs *in, const ilc_params *p, ilc_outputs *out)
{
    float dt = in->dt > 0.0f && isfinite(in->dt) ? in->dt : 0.0f;
    int att_ok = fresh(in->att_age, p->sensor_timeout_s) && finite3(in->theta, in->phi, 0.0f);
    int rate_ok = fresh(in->rate_age, p->sensor_timeout_s) && finite3(in->q, in->p, 0.0f);
    int air_ok = fresh(in->air_age, p->sensor_timeout_s) && finite3(in->alt_ft, in->vs_fpm, 0.0f);
    int spd_ok = fresh(in->airspeed_age, p->sensor_timeout_s)
                 && finite3(in->ias_kt, in->tas_kt, 0.0f) && in->ias_kt > 1.0f && in->tas_kt > 1.0f;
    int cmd_ok = finite3(in->pitch_cmd, in->bank_cmd, 0.0f);
    unsigned flags = 0u;
    float sched, qt, dturn, e, want, ea, wanta;

    memset(out, 0, sizeof *out);
    if (spd_ok) {
        s->ias_good = in->ias_kt;
        s->tas_good = in->tas_kt;
        s->ias_heard = 1;
    }
    if (!in->engage) {
        let_go(s, in, out, ILC_OK);
        return;
    }
    if (!att_ok || !rate_ok) {
        let_go(s, in, out, ILC_PITCH_SENSOR_LOST);
        return;
    }
    if (!air_ok) {
        let_go(s, in, out, ILC_AIR_DATA_LOST);
        return;
    }
    if (!s->ias_heard) {
        let_go(s, in, out, ILC_NO_AIRSPEED);
        return;
    }
    if (!s->engaged)
        engage(s, in, p);
    else if (rc_fails(s, in, p, dt)) {
        let_go(s, in, out, ILC_AIR_DATA_LOST);
        return;
    }
    if (!spd_ok)
        flags |= ILC_F_AIRSPEED_LOST;
    if (in->override)
        flags |= ILC_F_OVERRIDE;

    recovery_state(s, in, p, dt);
    if (s->recovery)
        flags |= ILC_F_RECOVERY;
    if (cmd_ok) {
        flags |= shape_pitch(s, in, p, dt);
        flags |= shape_bank(s, in, p, dt);
    }
    flags |= aoa_limit(s, in, p);

    /* Pitch to elevator */
    sched = schedule(s, p);
    qt = q_turn_dps(s, p, in->phi);
    dturn = de_turn_of(s, p, in->phi, sched);
    e = s->theta_c - in->theta;
    want = s->de_i + sched * (p->k_t * e - p->k_q * (in->q - qt)) + dturn;
    if (surface(want, &s->de, p->de_max, p->de_rate, dt, &s->de_i,
                in->override ? 0.0f : sched * p->k_ti * e * dt, (flags & ILC_F_AOA_LIMIT) != 0u))
        flags |= ILC_F_ELEV_SAT;
    if (absf(s->de) >= p->de_max - EPS)
        s->elev_at_limit_s += dt;
    else
        s->elev_at_limit_s = 0.0f;
    if (s->elev_at_limit_s >= p->elev_limit_s)
        flags |= ILC_F_ELEV_LIMIT;

    /* Bank to aileron */
    ea = s->phi_c - in->phi;
    wanta = s->da_i + sched * (p->k_phi * ea - p->k_p * in->p);
    if (surface(wanta, &s->da, p->da_max, p->da_rate, dt, &s->da_i,
                in->override ? 0.0f : sched * p->k_pi * ea * dt, 0))
        flags |= ILC_F_AIL_SAT;

    out->engaged = 1;
    out->de = s->de;
    out->da = s->da;
    out->pitch_flown = s->theta_c;
    out->bank_flown = s->phi_c;
    out->peff = 100.0f * (s->de - dturn);
    out->de_i = s->de_i;
    out->s = sched;
    out->flags = flags;
    out->reason = ILC_OK;
}
