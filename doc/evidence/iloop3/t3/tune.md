**done** in 106.0 s of the simulator's clock.
Hand-over: X-Plane's servos took it after 0.3 s.
The fits took 0.1, 1.5, 2.5, 0.1 s each, aside, while the airplane flew on.

| Phase | from, s |
|---|---|
| settle | 0.0 |
| roll at v_ref | 2.0 |
| pitch at v_ref | 6.2 |
| hold | 16.4 |
| to vy | 22.5 |
| pitch at vy | 47.7 |
| hold | 73.8 |
| roll at vy | 79.9 |
| hold | 94.0 |
| hold, final gains | 100.0 |
| end | 106.0 |

| pitch: amplitude, travel | peak rate, deg/s | fitted |
|---|---|---|
| 0.030 | 3.6 | yes |
| 0.030 | 2.6 | no, too small |
| 0.060 | 5.1 | yes |

| roll: amplitude, travel | peak rate, deg/s | fitted |
|---|---|---|
| 0.060 | 5.0 | yes |
| 0.060 | 3.8 | no, too small |
| 0.120 | 7.2 | yes |

| pitch_v_ref | m_alpha | m_q | m_de | z_alpha | vsi_lag_s | delay_s | r2_q | r2_theta | r2_vs | ias_kt |
|---|---|---|---|---|---|---|---|---|---|---|
| | -18.57 | -4.097 | 485.7 | 1.658 | 1.087 | 0 | 0.987 | 0.989 | 0.9591 | 129.9 |

| pitch_vy | m_alpha | m_q | m_de | z_alpha | vsi_lag_s | delay_s | r2_q | r2_theta | r2_vs | ias_kt |
|---|---|---|---|---|---|---|---|---|---|---|
| | -12.25 | -2.579 | 255.7 | 1.475 | 1.019 | 0 | 0.9978 | 0.9956 | 0.9818 | 100.1 |

| roll_v_ref | l_p | l_da | delay_s | r2_p | r2_phi | ias_kt |
|---|---|---|---|---|---|---|
| | -8.706 | 620.1 | 0 | 0.9979 | 0.9988 | 129.8 |

| roll_vy | l_p | l_da | delay_s | r2_p | r2_phi | ias_kt |
|---|---|---|---|---|---|---|
| | -7.211 | 372.3 | 0 | 0.9868 | 0.9846 | 99.75 |

| k_t | k_q | k_ti | k_turn | k_phi | k_p | k_pi | v_ref_kias | s_min | s_max |
|---|---|---|---|---|---|---|---|---|---|
| 0.1317 | 0.01775 | 0.03293 | 0.1724 | 0.02163 | 0 | 0.0004326 | 129.9 | 0.5383 | 1.573 |

- The pitch step on the fit: in to 5% in 0.89 s, 90% in 0.46 s, 4.8% over; share 0.775.
- The loop's delay 0.030 s; gain margin 5.74 at V_ref and 5.84 at Vno.
- The clamp on s: 1.57 from the margin, 2.08 needed at the lowest speed: **short**.
- pitch_at_v_ref: the fastest pair at damping 0.70, 9.2 rad/s.
- pitch_at_v2: the fastest pair at damping 0.61, 8.1 rad/s; s 1.57, gain_margin 6.78, m_de_over_schedule 0.89, m_alpha_over_schedule 1.11, m_q_over_schedule 0.83.
- roll_at_v_ref: the fastest pair at damping 1.19, 3.7 rad/s.
- roll_at_v2: the fastest pair at damping 1.01, 3.6 rad/s; s 1.57, l_da_over_schedule 1.02, l_p_over_schedule 1.09.
