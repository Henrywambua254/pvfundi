import sys
from loader import load_csv

GRID_ON_V = 180
MIN_STEP_W = 500
BATTERY_SHARE = 0.15
PV_MAX_V = 500       # inverter's maximum PV voltage
MIN_EVENTS = 2
MAX_SPACING_S = 90


def pv_limit_w(df, start, end):
    """The most power PV could have been making, or None if we can't tell."""
    part = df[(df["seconds"] >= start) & (df["seconds"] <= end)]
    if len(part) < 2:
        return None
    seconds = part["seconds"].iloc[-1] - part["seconds"].iloc[0]
    used_ah = part["pv_ah"].iloc[-1] - part["pv_ah"].iloc[0]
    if seconds < 60 or used_ah < 0:      # too short, or the counter reset
        return None
    return used_ah / (seconds / 3600) * PV_MAX_V


def find_events(df):
    """Find big load changes that neither the battery nor PV can explain."""
    events, last = [], None
    jumps = df["load_w"].diff().abs()
    for i in range(3, len(df) - 3):
        t = df["seconds"].iloc[i]
        if jumps.iloc[i] < MIN_STEP_W or (last is not None and t - last < 60):
            continue
        if df["grid_v"].iloc[i - 3:i + 4].min() < GRID_ON_V:
            continue
        before = df.iloc[i - 3:i].median()
        after = df.iloc[i + 1:i + 4].median()
        change = after - before
        step = abs(change["load_w"])
        if step < MIN_STEP_W:
            continue
        if abs(change["battery_w"]) > BATTERY_SHARE * step:
            continue
        limits = [
            pv_limit_w(df, t - 180, df["seconds"].iloc[i - 1]),
            pv_limit_w(df, t, t + 180),
        ]
        if None in limits or max(limits) >= step:
            continue
        last = t
        events.append({
            "seq": int(t),
            "load_change_w": change["load_w"],
            "expected_a": step / before["grid_v"],
            "grid_change_a": abs(change["grid_a"]),
        })
    return events


def check(df):
    if df["seconds"].diff().median() > MAX_SPACING_S:
        return "can't tell", "Readings are over 90 seconds apart, too slow for this check.", []
    events = find_events(df)
    if len(events) < MIN_EVENTS:
        return "can't tell", "Not enough load changes that only the grid could explain.", events
    grid_on = df.loc[df["grid_v"] >= GRID_ON_V, "grid_a"]
    # Ignore a few spikes, and allow the small wander of an unplugged clamp.
    spread = grid_on.quantile(0.95) - grid_on.quantile(0.05)
    typical = sorted(e["expected_a"] for e in events)[len(events) // 2]
    flat = spread < max(0.2, 0.1 * typical)
    silent = sum(e["grid_change_a"] < 0.1 * e["expected_a"] for e in events) / len(events)
    working = sum(e["grid_change_a"] >= 0.5 * e["expected_a"] for e in events) / len(events)
    if flat and silent >= 0.8:
        if df["pv_ah"].nunique() == 1:
            return "can't tell", "The PV counter never moves, so solar can't be ruled out.", events
        return "likely", "The grid appears to supply the house, but its reading never moves.", events
    if working >= 0.6:
        return "unlikely", "The grid reading responds when the load changes.", events
    return "can't tell", "The grid reading responds only some of the time.", events


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("Usage: python dead_grid.py yourfile.csv")
    try:
        log = load_csv(sys.argv[1])
    except (OSError, ValueError) as error:
        sys.exit(f"Error: {error}")
    verdict, reason, events = check(log)
    print(f"Dead grid reading: {verdict}\n{reason}")
    for e in events:
        print(f"  Seq {e['seq']}: load {e['load_change_w']:+.0f} W, "
              f"expected about {e['expected_a']:.1f} A, saw {e['grid_change_a']:.1f} A")
    if verdict == "likely":
        print("Check the register first, then the sensor and its wiring.")
        print("Cannot rule out: a generator or another unmeasured source.")
