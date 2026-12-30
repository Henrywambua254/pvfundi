<h1 align="center">PVFundi</h1>

<p align="center">
  <b>Finds grid sensor problems in hybrid solar data, and says "can't tell" when the data isn't good enough.</b>
</p>

<p align="center">
  <img alt="Python" src="https://img.shields.io/badge/Python-3.10%2B-3776AB?style=for-the-badge&logo=python&logoColor=white">
  <img alt="pandas" src="https://img.shields.io/badge/pandas-150458?style=for-the-badge&logo=pandas&logoColor=white">
  <img alt="pytest" src="https://img.shields.io/badge/pytest-0A9EDC?style=for-the-badge&logo=pytest&logoColor=white">
  <img alt="MIT licence" src="https://img.shields.io/badge/Licence-MIT-green?style=for-the-badge">
  <img alt="Tests" src="https://img.shields.io/github/actions/workflow/status/Henrywambua254/pvfundi/tests.yml?branch=main&style=for-the-badge&label=tests">
</p>

"Fundi" is Swahili for a skilled technician.

## The problem

Solar apps show graphs, but they rarely tell you when a reading is wrong. If the grid sensor is dead or backwards, the numbers that depend on it are wrong too.

## What it checks

| Check | Question it answers |
|---|---|
| `dead_grid.py` | Is the grid reading stuck while the grid supplies the house? |
| `reversed_ct.py` | Is the grid reading backwards on any phase? |
| `compare_ct.py` | Does the external clamp agree with the sensor inside the inverter? |

The first two answer **likely**, **unlikely** or **can't tell**, with a reason. The third answers **working**, **reversed**, **dead**, **wrong size** or **can't tell**.

The reversed check also points out:

- readings frozen on one value for an hour or more
- changes about half the expected size, which can mean a sensor on the wrong phase or a wrong CT ratio
- the date a reading changed from reversed to normal, or the other way round

## Try it

```
pip install -r requirements.txt
python dead_grid.py deye_5k_sample.csv
python -m pytest
```

Example output:

```
Dead grid reading: likely
The grid appears to supply the house, but its reading never moves.
  Seq 8102: load -2097 W, expected about 9.0 A, saw 0.0 A
  Seq 9552: load +1558 W, expected about 6.6 A, saw 0.0 A
  Seq 9632: load -1555 W, expected about 6.6 A, saw 0.0 A
Check the register first, then the sensor and its wiring.
Cannot rule out: a generator or another unmeasured source.
```

## Check your own data for a reversed sensor

```
python reversed_ct.py yourfile.csv --profile profiles/yourbrand.json --rated 5000
```

`--rated` is the inverter size in watts. The profile is a small file that describes your CSV. This example is for a single-phase home:

```json
{
  "timestamp": "Time",
  "time_format": "%d/%m/%Y %H:%M",
  "unit": "W",
  "sign_source": "vendor manual",
  "phases": {
    "L1": {"grid": ["Grid CT Power"], "inverter": ["PV1", "PV2", "Battery"]}
  }
}
```

- Columns in a list are added together. A `-` in front flips the sign.
- After that, grid **import** and battery **discharge** must both be positive.
- `sign_source` says how you know the signs are right. Never work them out from a site you suspect is faulty.
- Don't use a three-phase total as one phase. It can hide a reversed sensor.
- You need at least three days of data, with readings no more than 15 minutes apart. A month or more is better, because days when the battery covers the house may not count, and sites that rarely buy power need at least ten usable days before the answer can be "likely".

Optional settings:

| Setting | Use it when | Example |
|---|---|---|
| `time_format` | dates aren't written like `2025-01-31 14:00` | `"%d/%m/%Y %H:%M"` |
| `unit` | power is in kilowatts | `"kW"` |
| `separator` | columns aren't separated by commas | `";"` |
| `decimal` | numbers look like `12,5` | `","` |
| `skip_rows` | there are title rows above the column names | `1` |
| `encoding` | the file won't open as normal text | `"latin-1"` |
| `generator` | the site has a generator column | `["Gen Power"]` |
| `thousands` | numbers look like `1,234` | `","` |
| `blank_means_zero` | a column is left blank when it is really zero | `["PV2"]` |
| `battery_missing` | the site has a battery but the export leaves it out | `true` |

## Compare a clamp with the inverter

Some inverters record two grid readings: one from the external clamp and one from inside the inverter. Comparing them is the most direct check, because it needs no guessing about load, battery or sunshine.

```
python compare_ct.py yourfile.csv --profile profiles/deye_three_phase_hv.json --rated 50000
```

The profile needs an extra `inside` column for each phase. "Dead" can also mean the clamp was never fitted.

## How it works

**Dead reading:** finds big load changes that the battery and solar can't explain. The grid must have supplied them, so its reading should have moved.

**Reversed reading** uses two checks:

1. **Energy:** a house can't use negative power. For each phase, it works out the load with the grid reading as it is and with it flipped, then sees which one is possible.
2. **Ramps:** when the inverter's output rises, grid import should fall by about the same amount. If the import reading rises instead, it's backwards.

If the two disagree, the answer is "can't tell".

Some sites sell power but almost never buy it, so the energy check has nothing to test. There, the ramp check can decide alone if at least 90% of usable days agree. It needs 5 days to say "unlikely" and 10 to say "likely".

## Tested on

- **One real log:** 41 minutes from a Deye 5 kW hybrid inverter, shared with permission. The grid current reads zero throughout. The cause isn't confirmed: it could be the sensor or the wrong register.
- **Two real 50 kW Deye sites**, six months each [2]. At one site, the external clamps matched the inverter's own sensors within about 1%, and both checks correctly found nothing wrong. When we flipped the sign ourselves, both checks caught it. At the other site, the external clamps read 5% or less of the real value, so they are dead or were never fitted.
- **One real year from a 5 kW hybrid home** in the Philippines, with no reported fault [1]. The answer was "unlikely" on all 128 usable days. When we flip the sign ourselves it says "can't tell", because this export has no battery power, and a battery selling power would look the same.
- **One real home in Spain** with solar, a battery and hydrogen storage, 20 days [3]. It bought more than 100 W only 0.1% of the time, so the ramp check decided: "unlikely", on all 9 usable days. When we flip the sign ourselves it says "can't tell", because that needs 10 days. The inverter size wasn't published, so we assumed 5 kW. The export figure may be calculated rather than measured, which makes this weaker evidence.
- **Fourteen simulated home situations:** five houses each. In the homes with a battery, the inverter reacts to its sensor. It caught every reversed sensor and never blamed a healthy one. Run `python exam.py` to repeat it.
- **Three simulated sites:** one year each, not included here. The reversed check gave the right answer on all three.

**The reversed check has not been tested on a real site with a confirmed reversed sensor yet.**

## Known limits

- Simulated inverters are simpler than real ones.
- "Likely" means the reading is wrong, not that the sensor is backwards. The cause could also be a sensor on the wrong phase, an unmeasured power source, or wrong signs in the profile.
- Wrong signs in a profile give confident wrong answers.
- The dead reading check only reads one CSV layout so far.
- Only one real export layout has a confirmed profile so far: the detailed Deye 50 kW three-phase export.
- Load readings can't be trusted as proof. In the Deye exports we tested, load was calculated from the grid reading.
- If a site neither buys nor sells much power, the answer will be "can't tell".
- When the ramp check decides alone, "likely" has only been proven on simulated data.
- All thresholds are first guesses.

Have a qualified electrician check the site before anyone touches the wiring.

## Got data?

Logs from real sites are very welcome, especially where a technician confirmed the fault. Remove names, serial numbers and locations first, then open an issue.

## Data credit

[1] J. B. Batacandolo, "One year of five-minute monitoring data from a residential solar PV-battery system, Capiz, Philippines", Mendeley Data, V1, 2026, doi: 10.17632/yv5gycj2dc.1. Licensed CC BY 4.0. The data is not included in this repository.

[2] O. Z. Lin et al., "Field Telemetry Dataset for Data-Driven Resilience Assessment and Outage-Aware Energy Management of PV-Battery Systems under Contrasting Supply-Scarcity Regimes", Zenodo, 2026, doi: 10.5281/zenodo.24679133. Licensed CC BY 4.0. Not included in this repository.

[3] L. Rodriguez De Lope et al., "Mesurements from a residential hydrogen-based energy system reported between March and April 2024", Universidad de Cantabria, Zenodo, 2025, doi: 10.5281/zenodo.15166733. Licensed CC BY 4.0. Not included in this repository.

## Licence

MIT. See `LICENSE.txt`.
