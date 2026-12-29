import argparse
import json
import sys
from pathlib import Path
import pandas as pd

MIN_VOTE_MINUTES = 100
MIN_DAYS = 3
MAX_UNCLEAR = 0.2
MIN_RAMPS_PER_DAY = 5
RAMP_AGREE = 0.8
STUCK_TIME = pd.Timedelta("60min")
MAX_GAP = pd.Timedelta("20min")   # 15-minute loggers can run late
MAX_BAD_TIMES = 0.05
UNITS = {"W": 1, "kW": 1000}
PROFILE_KEYS = {"timestamp", "time_format", "unit", "separator", "decimal", "encoding",
                "skip_rows", "sign_source", "generator", "phases", "notes"}


def load_profile(path):
    profile = json.loads(Path(path).read_text(encoding="utf-8-sig"))
    unknown = sorted(set(profile) - PROFILE_KEYS)
    if unknown:
        raise ValueError(f"The profile has unknown settings: {unknown}")
    missing = [k for k in ("timestamp", "phases", "sign_source") if not profile.get(k)]
    if missing:
        raise ValueError(f"The profile is missing: {missing}")
    for name, phase in profile["phases"].items():
        if not phase.get("grid") or not phase.get("inverter"):
            raise ValueError(f"Phase {name} needs both 'grid' and 'inverter' columns")
    return profile


def as_list(names):
    return [names] if isinstance(names, str) else list(names)


def to_numbers(column, name):
    numbers = pd.to_numeric(column, errors="coerce")
    if numbers.notna().sum() < 0.8 * column.notna().sum():
        raise ValueError(f'Many values in "{name}" are not numbers. If they look like '
                         '12,5 then set "decimal": "," in the profile.')
    return numbers


def add_columns(raw, names):
    """Add columns together. A '-' in front of a name flips its sign."""
    total = 0.0
    for name in as_list(names):
        sign = -1 if name.startswith("-") else 1
        column = name.removeprefix("-")
        total = total + sign * to_numbers(raw[column], column)
    return total


def find_stuck(values):
    """True where a reading sits on one non-zero value for an hour or more."""
    run = values.ne(values.shift()).cumsum().to_numpy()
    groups = values.index.to_series().groupby(run)
    length = groups.transform("max") - groups.transform("min")
    return (length >= STUCK_TIME).to_numpy() & values.ne(0).to_numpy()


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

    raw = pd.read_csv(path, sep=profile.get("separator", ","),
                      decimal=profile.get("decimal", "."),
                      encoding=profile.get("encoding", "utf-8"),
                      skiprows=profile.get("skip_rows", 0),
                      skipinitialspace=True,
                      usecols=lambda c: c.strip() in wanted)
    raw.columns = [c.strip() for c in raw.columns]
    missing = sorted(wanted - set(raw.columns))
    if missing:
        raise ValueError(f"Columns not found in the CSV: {missing}")

    written = raw[profile["timestamp"]]
    times = pd.to_datetime(written, format=profile.get("time_format", "ISO8601"),
                           errors="coerce")
    bad = times.isna() & written.notna()
    if bad.mean() > MAX_BAD_TIMES:
        raise ValueError(f'Could not read times like "{written[bad].iloc[0]}". Set '
                         '"time_format" in the profile, for example "%d/%m/%Y %H:%M".')

    data = {"generator": add_columns(raw, generator) if generator else 0.0}
    for p, phase in phases.items():
        data[f"Grid_CT_{p}_W"] = add_columns(raw, phase["grid"])
        data[f"Inv_Out_{p}_W"] = add_columns(raw, phase["inverter"])
    df = pd.DataFrame(data, index=raw.index) * UNITS[unit]
    df.index = pd.DatetimeIndex(times)
    df = df[df.index.notna()].sort_index()
    if len(df) < 2:
        raise ValueError("The CSV has fewer than two readings.")

    gap = df.index.to_series().diff().median()
    if gap > MAX_GAP:
        raise ValueError("Readings are over 20 minutes apart, too slow for this check.")

    stuck_hours = {}
    for p in phases:
        name = f"Grid_CT_{p}_W"
        stuck = find_stuck(df[name])
        stuck_hours[p] = int(stuck.sum()) * gap / pd.Timedelta("1h")
        df[name] = df[name].mask(stuck)

    df = df.resample("5min").mean()
    df = df[df["generator"].abs() < 50]      # skip generator periods and gaps
    df.attrs["stuck_hours"] = stuck_hours
    df.attrs["bad_times"] = int(bad.sum())
    return df


def check_energy(inv, grid, tolerance):
    """House load can't be negative. Is that true as read, or only when flipped?"""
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
    minutes = inv.index.to_series().diff().median() / pd.Timedelta("1min")

    enough = votes * minutes >= MIN_VOTE_MINUTES
    broken = daily["mismatch"] > 0.1 * size
    share = daily["reversed"] / votes.where(votes > 0)
    clear = (share >= 0.9) | (share <= 0.1)
    usable = enough & clear & ~broken
    unclear = broken | (enough & ~clear)
    labels = share[usable].map(lambda s: "reversed" if s >= 0.9 else "normal")

    if unclear.sum() > MAX_UNCLEAR * (usable.sum() + unclear.sum()):
        return None, f"{unclear.sum()} days have readings that conflict, so check for a hidden power source or a wrong battery sign"
    if len(labels) < MIN_DAYS:
        return None, f"only {len(labels)} usable days"
    if labels.nunique() == 1:
        return labels.iloc[0], f"all {len(labels)} usable days look {labels.iloc[0]}"

    changed = labels[labels != labels.shift()].index[1:]
    if len(changed) == 1:
        before = labels[labels.index < changed[0]]
        after = labels[labels.index >= changed[0]]
        if min(len(before), len(after)) >= 2:
            return None, (f"changed from {before.iloc[0]} to {after.iloc[0]} "
                          f"around {changed[0].date()}")
    return None, "the days disagree with each other"


def check_ramps(inv, grid, tolerance):
    """When inverter output rises, grid import should fall by about as much.

    Returns "normal", "reversed", "half" (changes are half the expected size) or None.
    """
    previous = grid.shift()
    use = (
        (inv.index.to_series().diff() <= MAX_GAP)
        & (inv.diff().abs() >= 3 * tolerance)
        & (grid.abs() > 2 * tolerance)
        & (previous.abs() > 2 * tolerance)
        & (grid * previous > 0)
    )
    ratio = (grid.diff() / inv.diff())[use]
    days = ratio.groupby(ratio.index.normalize())
    daily = days.median()[days.size() >= MIN_RAMPS_PER_DAY]
    if len(daily) < MIN_DAYS:
        return None
    matches = {
        "normal": daily.between(-1.35, -0.65),
        "reversed": daily.between(0.65, 1.35),
        "half": daily.abs().between(0.35, 0.65, inclusive="neither"),
    }
    for name, match in matches.items():
        if match.mean() >= RAMP_AGREE:
            return name
    return None


def check_phase(df, phase, rated_w, phase_count=3):
    data = df[[f"Inv_Out_{phase}_W", f"Grid_CT_{phase}_W"]].dropna()
    if data.empty:
        return "can't tell", "no usable readings, they are blank or stuck"
    inv, grid = data.iloc[:, 0], data.iloc[:, 1]
    if (grid == 0).all():
        return "can't tell", "the grid reading is zero the whole time"
    tolerance = max(100, 0.02 * rated_w / phase_count) + 0.05 * inv.abs()

    energy, reason = check_energy(inv, grid, tolerance)
    ramps = check_ramps(inv, grid, tolerance)

    if ramps == "half":
        return "can't tell", ("grid changes are about half the expected size, so check for "
                              "a sensor on the wrong phase or a wrong CT ratio")
    if energy is None:
        if ramps:
            reason += f"; ramps alone suggest {ramps}"
        return "can't tell", reason
    if ramps and ramps != energy:
        return "can't tell", f"{reason}, but ramps suggest {ramps}"

    if energy == "reversed" and ramps is None:
        # Hidden solar can look like a reversed sensor while the inverter is producing.
        seen = (inv <= tolerance) & (inv + grid < -tolerance)
        if seen[seen].index.normalize().nunique() < MIN_DAYS:
            return "can't tell", ("looks reversed only while the inverter is producing, "
                                  "so a hidden power source could explain it")

    reason += "; ramps agree" if ramps else "; no clear ramps to compare"
    return ("likely" if energy == "reversed" else "unlikely"), reason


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
    verdicts = {verdict for verdict, _ in results.values()}
    print("Is the grid reading reversed?")
    for p, (verdict, reason) in results.items():
        print(f"  {p}: {verdict} ({reason})")
    if site.attrs["bad_times"]:
        print(f"Warning: skipped {site.attrs['bad_times']} rows with unreadable times.")
    for p, hours in site.attrs["stuck_hours"].items():
        if hours >= 1:
            print(f"Warning: {p} was stuck on one value for {hours:.0f} hours. "
                  "Those readings were ignored.")
    print(f"Sign settings came from: {profile['sign_source']}")
    if "likely" in verdicts:
        print("Possible causes: a backwards sensor, a sensor on the wrong phase,")
        print("an unmeasured power source, or the wrong signs in the profile.")
    if verdicts != {"unlikely"}:
        print("To check on site: at night, with battery discharge disabled in the settings,")
        print("switch on a big load on that phase. Grid import should rise.")


if __name__ == "__main__":
    main()

