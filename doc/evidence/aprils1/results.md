# APRILS1 approach study: results

Written by `approach_sim.py`. Needle units: full scale = 1.0 (2.5 dots).

## Lateral: three laws, 95th percentile of 40 gust seeds

Overshoot is past the centre at the capture, outside the FAF. RMS is the needle inside the FAF (5 nm). The last three columns are from 1.5 nm to 0.2 nm: the worst needle, the RMS bank and the count of bank reversals past 2 deg. The law reads the needle 0.5 s late unless the case says otherwise.

| Case | Law | Captured | Overshoot | RMS inside FAF | Worst, last 1.3 nm | Bank RMS, deg | Reversals |
|---|---|---|---|---|---|---|---|
| calm, 30 deg cut, 100 KTAS | vor: VORNAV1 as built | True | 0.06 | 0.001 | 0.00 | 0.0 | 0 |
| calm, 30 deg cut, 100 KTAS | angular: 15 deg per full scale | True | 0.06 | 0.008 | 0.00 | 0.0 | 0 |
| calm, 30 deg cut, 100 KTAS | distance: T 20 s, 12 s inside the FAF | True | 0.06 | 0.000 | 0.00 | 0.0 | 0 |
| calm, 30 deg cut, 100 KTAS | distance: T 20 s, 8 s inside the FAF | True | 0.06 | 0.000 | 0.00 | 0.0 | 0 |
| calm, 30 deg cut, 100 KTAS | distance: T 20 s, 16 s inside the FAF | True | 0.06 | 0.000 | 0.00 | 0.0 | 0 |
| gusts 3 kt sd | vor: VORNAV1 as built | True | 0.09 | 0.050 | 0.15 | 1.4 | 1 |
| gusts 3 kt sd | angular: 15 deg per full scale | True | 0.11 | 0.076 | 0.21 | 0.7 | 0 |
| gusts 3 kt sd | distance: T 20 s, 12 s inside the FAF | True | 0.08 | 0.057 | 0.21 | 0.7 | 0 |
| gusts 3 kt sd | distance: T 20 s, 8 s inside the FAF | True | 0.08 | 0.052 | 0.16 | 1.2 | 0 |
| gusts 3 kt sd | distance: T 20 s, 16 s inside the FAF | True | 0.08 | 0.066 | 0.22 | 0.6 | 0 |
| gusts 3 kt, 20 kt crosswind | vor: VORNAV1 as built | True | 0.11 | 0.050 | 0.14 | 1.2 | 1 |
| gusts 3 kt, 20 kt crosswind | angular: 15 deg per full scale | True | 0.12 | 0.078 | 0.19 | 0.7 | 0 |
| gusts 3 kt, 20 kt crosswind | distance: T 20 s, 12 s inside the FAF | True | 0.10 | 0.058 | 0.17 | 0.7 | 0 |
| gusts 3 kt, 20 kt crosswind | distance: T 20 s, 8 s inside the FAF | True | 0.10 | 0.046 | 0.16 | 1.1 | 0 |
| gusts 3 kt, 20 kt crosswind | distance: T 20 s, 16 s inside the FAF | True | 0.10 | 0.067 | 0.21 | 0.6 | 0 |
| gusts 3 kt, 130 KTAS | vor: VORNAV1 as built | True | 0.11 | 0.052 | 0.13 | 1.6 | 1 |
| gusts 3 kt, 130 KTAS | angular: 15 deg per full scale | True | 0.13 | 0.069 | 0.19 | 0.8 | 0 |
| gusts 3 kt, 130 KTAS | distance: T 20 s, 12 s inside the FAF | True | 0.11 | 0.063 | 0.18 | 0.7 | 0 |
| gusts 3 kt, 130 KTAS | distance: T 20 s, 8 s inside the FAF | True | 0.11 | 0.057 | 0.15 | 1.1 | 0 |
| gusts 3 kt, 130 KTAS | distance: T 20 s, 16 s inside the FAF | True | 0.11 | 0.071 | 0.21 | 0.5 | 0 |
| gusts 3 kt, needle 1.0 s late | vor: VORNAV1 as built | True | 0.10 | 0.052 | 0.15 | 1.4 | 1 |
| gusts 3 kt, needle 1.0 s late | angular: 15 deg per full scale | True | 0.13 | 0.078 | 0.21 | 0.7 | 0 |
| gusts 3 kt, needle 1.0 s late | distance: T 20 s, 12 s inside the FAF | True | 0.10 | 0.058 | 0.21 | 0.7 | 0 |
| gusts 3 kt, needle 1.0 s late | distance: T 20 s, 8 s inside the FAF | True | 0.10 | 0.054 | 0.17 | 1.2 | 0 |
| gusts 3 kt, needle 1.0 s late | distance: T 20 s, 16 s inside the FAF | True | 0.10 | 0.067 | 0.23 | 0.6 | 0 |
| gusts 3 kt, beam bend 0.1 full scale | vor: VORNAV1 as built | True | 0.26 | 0.107 | 0.27 | 3.5 | 4 |
| gusts 3 kt, beam bend 0.1 full scale | angular: 15 deg per full scale | True | 0.28 | 0.107 | 0.27 | 1.5 | 1 |
| gusts 3 kt, beam bend 0.1 full scale | distance: T 20 s, 12 s inside the FAF | True | 0.26 | 0.106 | 0.26 | 1.9 | 3 |
| gusts 3 kt, beam bend 0.1 full scale | distance: T 20 s, 8 s inside the FAF | True | 0.26 | 0.113 | 0.26 | 3.1 | 4 |
| gusts 3 kt, beam bend 0.1 full scale | distance: T 20 s, 16 s inside the FAF | True | 0.26 | 0.107 | 0.27 | 1.3 | 0 |
| gusts 3 kt, slow inner loop: bank lag 1.5 s, 0.5 deg per deg | vor: VORNAV1 as built | True | 0.20 | 0.064 | 0.18 | 1.2 | 0 |
| gusts 3 kt, slow inner loop: bank lag 1.5 s, 0.5 deg per deg | angular: 15 deg per full scale | True | 0.24 | 0.092 | 0.25 | 0.5 | 0 |
| gusts 3 kt, slow inner loop: bank lag 1.5 s, 0.5 deg per deg | distance: T 20 s, 12 s inside the FAF | True | 0.20 | 0.069 | 0.26 | 0.6 | 0 |
| gusts 3 kt, slow inner loop: bank lag 1.5 s, 0.5 deg per deg | distance: T 20 s, 8 s inside the FAF | True | 0.20 | 0.059 | 0.19 | 1.0 | 0 |
| gusts 3 kt, slow inner loop: bank lag 1.5 s, 0.5 deg per deg | distance: T 20 s, 16 s inside the FAF | True | 0.20 | 0.078 | 0.25 | 0.4 | 0 |
| gusts 3 kt, slow inner loop, needle 1.0 s late | vor: VORNAV1 as built | True | 0.22 | 0.065 | 0.19 | 1.3 | 0 |
| gusts 3 kt, slow inner loop, needle 1.0 s late | angular: 15 deg per full scale | True | 0.25 | 0.093 | 0.25 | 0.5 | 0 |
| gusts 3 kt, slow inner loop, needle 1.0 s late | distance: T 20 s, 12 s inside the FAF | True | 0.21 | 0.070 | 0.27 | 0.6 | 0 |
| gusts 3 kt, slow inner loop, needle 1.0 s late | distance: T 20 s, 8 s inside the FAF | True | 0.21 | 0.063 | 0.20 | 1.1 | 0 |
| gusts 3 kt, slow inner loop, needle 1.0 s late | distance: T 20 s, 16 s inside the FAF | True | 0.21 | 0.079 | 0.25 | 0.4 | 0 |
| 45 deg cut, gusts 3 kt | vor: VORNAV1 as built | True | 0.11 | 0.052 | 0.15 | 1.3 | 0 |
| 45 deg cut, gusts 3 kt | angular: 15 deg per full scale | True | 0.12 | 0.075 | 0.20 | 0.7 | 0 |
| 45 deg cut, gusts 3 kt | distance: T 20 s, 12 s inside the FAF | True | 0.10 | 0.055 | 0.20 | 0.7 | 0 |
| 45 deg cut, gusts 3 kt | distance: T 20 s, 8 s inside the FAF | True | 0.10 | 0.051 | 0.16 | 1.2 | 0 |
| 45 deg cut, gusts 3 kt | distance: T 20 s, 16 s inside the FAF | True | 0.10 | 0.063 | 0.21 | 0.5 | 0 |
| 90 deg cut at 7 nm, 0.6 nm off, gusts 3 kt | vor: VORNAV1 as built | True | 0.62 | 0.052 | 0.14 | 1.2 | 0 |
| 90 deg cut at 7 nm, 0.6 nm off, gusts 3 kt | angular: 15 deg per full scale | True | 0.62 | 0.119 | 0.19 | 0.7 | 0 |
| 90 deg cut at 7 nm, 0.6 nm off, gusts 3 kt | distance: T 20 s, 12 s inside the FAF | True | 0.62 | 0.058 | 0.19 | 0.7 | 0 |
| 90 deg cut at 7 nm, 0.6 nm off, gusts 3 kt | distance: T 20 s, 8 s inside the FAF | True | 0.62 | 0.047 | 0.16 | 1.0 | 0 |
| 90 deg cut at 7 nm, 0.6 nm off, gusts 3 kt | distance: T 20 s, 16 s inside the FAF | True | 0.62 | 0.070 | 0.22 | 0.6 | 0 |

## Lateral, the distance law: how wrong may the distance be

| Case | Overshoot | RMS inside FAF | Worst, last 1.3 nm | Bank RMS | Reversals |
|---|---|---|---|---|---|
| distance right | 0.08 | 0.057 | 0.21 | 0.7 | 0 |
| distance 40% long | 0.13 | 0.052 | 0.16 | 1.1 | 0 |
| distance 40% short | 0.04 | 0.075 | 0.22 | 0.5 | 0 |
| antenna taken as 7,000 ft, is 11,000 ft | 0.20 | 0.063 | 0.20 | 0.9 | 0 |
| antenna taken as 7,000 ft, is 4,000 ft | 0.09 | 0.069 | 0.23 | 0.9 | 0 |
| no distance: captures at 2/3 scale, then angular 15 | 0.00 | 0.086 | 0.21 | 0.6 | 0 |

## Vertical: GS from below, level at 2,000 ft above the threshold

| Case | Captured | Overshoot below centre | RMS | Worst below 1,000 ft |
|---|---|---|---|---|
| 100 KTAS, tau 6 s | True | 0.00 | 0.009 | 0.00 |
| 130 KTAS | True | 0.00 | 0.013 | 0.00 |
| distance 40% long | True | 0.01 | 0.005 | 0.00 |
| distance 40% short | True | 0.00 | 0.020 | 0.00 |
| tau 3 s | True | 0.01 | 0.008 | 0.00 |
| tau 10 s | True | 0.00 | 0.009 | 0.00 |

