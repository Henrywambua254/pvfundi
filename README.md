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

Each check answers **likely**, **unlikely** or **can't tell**, with a reason.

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

To run the reversed check on a three-phase site:

```
python reversed_ct.py yourfile.csv --rated 50000
```

`--rated` is the inverter size in watts. Add `--export-positive` if your meter counts export as positive.

The CSV needs these columns:

- `Timestamp_EAT` and `Gen_Power_W`
- `Grid_CT_L1_W`, `Grid_CT_L2_W` and `Grid_CT_L3_W`
- `Inv_Out_L1_W`, `Inv_Out_L2_W` and `Inv_Out_L3_W`

## How it works

**Dead reading:** finds big load changes that the battery and solar can't explain. The grid must have supplied them, so its reading should have moved.

**Reversed reading:** a house can't use negative power. For each phase, it works out the load with the grid reading as it is and with it flipped, then checks which one is possible.

## Tested on

- **One real log:** 41 minutes from a Deye 5 kW hybrid inverter, shared with permission. The grid current reads zero throughout. The cause isn't confirmed: it could be the sensor or the wrong register.
- **Three simulated sites:** one year each, not included here. The reversed check gave the right answer on all three.

**The reversed check has not been tested on a real site yet.**

## Known limits

- The simulated inverters don't react to a bad sensor. Real ones do.
- "Likely" means the reading is wrong, not that the sensor is backwards. It could also be on the wrong phase, there could be an unmeasured power source, or the sign setting could be wrong for that brand.
- The wrong sign setting gives confident wrong answers.
- Each check only reads one CSV layout so far.
- All thresholds are first guesses.

Have a qualified electrician check the site before anyone touches the wiring.

## Got data?

Logs from real sites are very welcome, especially where a technician confirmed the fault. Remove names, serial numbers and locations first, then open an issue.

## Licence

MIT. See `LICENSE.txt`.
