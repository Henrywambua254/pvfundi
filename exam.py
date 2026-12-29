import tempfile
from pathlib import Path
import numpy as np
import pandas as pd

from reversed_ct import check_phase, load_site

DAYS, SEEDS = 14, 5
PROFILE = {
    "timestamp": "Time",
    "sign_source": "exam",
    "phases": {"Home": {"grid": ["Grid"], "inverter": ["PV", "Battery"]}},
}


def house_load(rng, hour):
    kettle = np.convolve(rng.random(len(hour)) < 0.004, np.ones(3))[:len(hour)]
    evening = (hour >= 18) & (hour < 22)
    load = 350 + 1200 * evening + 2000 * kettle + rng.normal(0, 20, len(hour))
    return np.maximum(load, 150)


def simulate(sensor, seed, capacity=6000, hidden_solar=0, battery_sign=1, every=1, missing=0.0):
    """A 5 kW home whose inverter steers itself using the grid sensor."""
    rng = np.random.default_rng(seed)
    n = DAYS * 1440
    hour = (np.arange(n) % 1440) / 60
    load = house_load(rng, hour).tolist()
    other_phase = house_load(rng, hour).tolist()
    sun = np.clip(np.sin(np.pi * (hour - 6.5) / 12), 0, None)
    sun = sun * np.repeat(rng.uniform(0.4, 1, DAYS), 1440) * np.repeat(rng.uniform(0.6, 1, n // 10), 10)
    pv, hidden = (5000 * sun).tolist(), (hidden_solar * sun).tolist()
    noise = rng.normal(0, 10, n).tolist()

    rows, output, charge_level, frozen = [], 0.0, 0.5, None
    for t in range(n):
        day = t // 1440
        can_charge = 2500 if charge_level < 0.95 else 0
        can_discharge = 3000 if charge_level > 0.15 else 0
        output = min(max(output, -can_charge), min(5000, pv[t] + can_discharge))
        used_pv = min(pv[t], max(0.0, output + can_charge))
        battery = output - used_pv
        charge_level = min(1.0, max(0.0, charge_level - battery / 60 / capacity))
        grid = load[t] - output - hidden[t]

        if sensor == "dead":
            reading = 0.0
        elif sensor == "wrong phase":
            reading = -0.5 * other_phase[t] + noise[t]
        elif sensor == "reversed" or (sensor == "repaired" and day < 7):
            reading = -grid + noise[t]
        else:
            reading = grid + noise[t]
        if sensor == "frozen" and day >= 7:
            frozen = reading if frozen is None else frozen
            reading = frozen

        rows.append((round(reading), round(used_pv), round(battery * battery_sign)))
        output += reading            # the inverter trusts the sensor

    df = pd.DataFrame(rows, columns=["Grid", "PV", "Battery"])
    df.insert(0, "Time", pd.date_range("2025-03-01", periods=n, freq="1min"))
    df = df.iloc[::every]; return df[rng.random(len(df)) >= missing]


YES, NO, UNSURE = "likely", "unlikely", "can't tell"
EXAM = [
    ("Healthy home", dict(sensor="ok"), {NO}),
    ("Reversed sensor", dict(sensor="reversed"), {YES}),
    ("Reversed, slow log with gaps", dict(sensor="reversed", every=15, missing=0.1), {YES}),
    ("Reversed, repaired after 7 days", dict(sensor="repaired"), {UNSURE}),
    ("Dead sensor", dict(sensor="dead"), {NO, UNSURE}),
    ("Sensor freezes after 7 days", dict(sensor="frozen"), {NO, UNSURE}),
    ("Sensor on the wrong phase", dict(sensor="wrong phase"), {YES, UNSURE}),
    ("Healthy, with hidden solar", dict(sensor="ok", hidden_solar=3000), {NO, UNSURE}),
    ("Healthy, battery sign wrong", dict(sensor="ok", battery_sign=-1), {NO, UNSURE}),
    ("Healthy, very big battery", dict(sensor="ok", capacity=40000), {NO, UNSURE}),
]

passed = 0
with tempfile.TemporaryDirectory() as folder:
    path = Path(folder) / "site.csv"
    for name, settings, allowed in EXAM:
        good, notes = 0, []
        for seed in range(SEEDS):
            simulate(seed=seed, **settings).to_csv(path, index=False)
            verdict, reason = check_phase(load_site(path, PROFILE), "Home", 5000, 1)
            ok = verdict in allowed
            if settings["sensor"] == "repaired":
                ok = ok and "reversed to normal" in reason
            good += ok
            notes.append(f"{'ok  ' if ok else 'FAIL'} {verdict} ({reason})")
        passed += good
        print(f"\n{name}: {good}/{SEEDS}")
        for note in sorted(set(notes)):
            print(f"   {note}")
print(f"\nScore: {passed}/{len(EXAM) * SEEDS}")

