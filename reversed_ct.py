import argparse
import json
import sys
from pathlib import Path
import pandas as pd

MIN_VOTE_MINUTES = 100
MIN_DAYS = 3
MAX_UNCLEAR = 0.2
UNITS = {"W": 1, "kW": 1000}


def load_profile(path):
    profile = json.loads(Path(path).read_text(encoding="utf-8-sig"))
    missing = [k for k in ("timestamp", "phases", "sign_source") if not profile.get(k)]
    if missing:
        raise ValueError(f"The profile is missing: {missing}")
    for name, phase in profile["phases"].items():
        if not phase.get("grid") or not phase.get("inverter"):
            raise ValueError(f"Phase {name} needs both 'grid' and 'inverter' columns")
    return profile


def as_list(names):
    return [names] if isinstance(names, str) else list(names)


def add_columns(raw, names):
    """Add columns together. A '-' in front of a name flips its sign."""
    total = 0.0
    for name in as_list(names):
        sign = -1 if name.startswith("-") else 1
        total = total + sign * pd.to_numeric(raw[name.removeprefix("-")], errors="coerce")
    return total


def load_site(path, profile):
    phases = profile["phases"]
    generator = as_list(profile.get("generator", []))
    names = list(generator)
    for phase in phases.values():
        names += as_list(phase["grid"]) + as_list(phase["inverter"])
    wanted = {n.removeprefix("-") for n in names} | {profile["timestamp"]}

    unit = profile.get("unit", "W")
    if unit not in UNITS:
        raise ValueError('"unit" must be "W" or "kW"')

    raw = pd.read_csv(path, sep=profile.get("separator", ","), skipinitialspace=True,
                      usecols=lambda c: c.strip() in wanted)
    raw.columns = [c.strip() for c in raw.columns]
    missing = sorted(wanted - set(raw.columns))
    if missing:
        raise ValueError(f"Columns not found in the CSV: {missing}")

    try:
        times = pd.to_datetime(raw[profile["timestamp"]],
                               format=profile.get("time_format", "ISO8601"))
    except ValueError:
        raise ValueError('Could not read the times. Set "time_format" in the profile, '
                         'for example "%d/%m/%Y %H:%M".') from None

    data = {"generator": add_columns(raw, generator) if generator else 0.0}
    for p, phase in phases.items():
        data[f"Grid_CT_{p}_W"] = add_columns(raw, phase["grid"])
        data[f"Inv_Out_{p}_W"] = add_columns(raw, phase["inverter"])
    df = pd.DataFrame(data, index=raw.index) * UNITS[unit]
    df.index = pd.DatetimeIndex(times)
    df = df[df.index.notna()].sort_index()

    gap = df.index.to_series().diff().median()
    if gap > pd.Timedelta("15min"):
        raise ValueError("Readings are over 15 minutes apart, too slow for this check.")
    df = df.resample("5min").mean().dropna()
    return df[df["generator"].abs() < 50]    # skip generator periods


def check_phase(df, phase, rated_w, phase_count=3):
    inv = df[f"Inv_Out_{phase}_W"]
    grid = df[f"Grid_CT_{phase}_W"]
    tolerance = max(100, 0.02 * rated_w / phase_count) + 0.05 * inv.abs()

    # Both of these estimate house load, which can't be negative.
    as_read_ok = inv + grid >= -tolerance
    flipped_ok = inv - grid >= -tolerance

    rows = pd.DataFrame({
        "normal": as_read_ok & ~flipped_ok,
        "reversed": ~as_read_ok & flipped_ok,
        "mismatch": ~as_read_ok & ~flipped_ok,
    })
    days = rows.groupby(rows.index.normalize())
    daily, size = days.sum(), days.size()
    votes = daily["normal"] + daily["reversed"]

    enough = votes * 5 >= MIN_VOTE_MINUTES
    broken = daily["mismatch"] > 0.1 * size
    share = daily["reversed"] / votes.where(votes > 0)
    clear = (share >= 0.9) | (share <= 0.1)
    usable = enough & clear & ~broken
    unclear = broken | (enough & ~clear)
    labels = share[usable].map(lambda s: "reversed" if s >= 0.9 else "normal")

    if unclear.sum() > MAX_UNCLEAR * (usable.sum() + unclear.sum()):
        return "can't tell", f"{unclear.sum()} days give mixed or impossible readings"
    if len(labels) < MIN_DAYS:
        return "can't tell", f"only {len(labels)} usable days"
    if labels.nunique() == 1:
        verdict = "likely" if labels.iloc[0] == "reversed" else "unlikely"
        return verdict, f"all {len(labels)} usable days look {labels.iloc[0]}"

    changed = labels[labels != labels.shift()].index[1:]
    if len(changed) == 1:
        before = labels[labels.index < changed[0]]
        after = labels[labels.index >= changed[0]]
        if min(len(before), len(after)) >= 2:
            return "can't tell", (f"changed from {before.iloc[0]} to {after.iloc[0]} "
                                  f"around {changed[0].date()}")
    return "can't tell", "the days disagree with each other"


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("csv")
    parser.add_argument("--profile", required=True, help="JSON file describing the CSV")
    parser.add_argument("--rated", type=float, required=True, help="inverter size in W")
    args = parser.parse_args()
    if args.rated < 1000:
        parser.error("--rated is in watts, so 50 kW is 50000")
    try:
        profile = load_profile(args.profile)
        site = load_site(args.csv, profile)
    except (OSError, ValueError) as error:
        sys.exit(f"Error: {error}")

    phases = profile["phases"]
    results = {p: check_phase(site, p, args.rated, len(phases)) for p in phases}
    print("Is the grid reading reversed?")
    for p, (verdict, reason) in results.items():
        print(f"  {p}: {verdict} ({reason})")
    print(f"Sign settings came from: {profile['sign_source']}")
    if any(verdict == "likely" for verdict, _ in results.values()):
        print("Possible causes: a backwards sensor, a sensor on the wrong phase,")
        print("an unmeasured power source, or the wrong signs in the profile.")
        print("Check on site first.")


if __name__ == "__main__":
    main()
