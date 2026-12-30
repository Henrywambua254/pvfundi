import argparse
import json
import math
import sys
from pathlib import Path
import pandas as pd

MIN_VOTE_MINUTES = 100
MIN_DAYS = 3
MAX_UNCLEAR = 0.2
DAYS_AGREE = 0.95
MIN_RAMPS_PER_DAY = 5
RAMP_AGREE = 0.8
RAMPS_DECIDE_AGREE = 0.9             # ramps settle it alone only if this many days agree
RAMPS_CLEAR_DAYS = 5
RAMPS_ACCUSE_DAYS = 10               # accusing needs more proof than clearing
STUCK_SHORT = pd.Timedelta("1h")     # stuck if the other reading moved meanwhile
STUCK_LONG = pd.Timedelta("24h")     # stuck whatever the other reading did
MOVED_W = 500
MAX_GAP = pd.Timedelta("20min")      # 15-minute loggers can run late
MAX_BAD_TIMES = 0.05
MAX_BAD_NUMBERS = 0.2
UNITS = {"W": 1, "kW": 1000}
PROFILE_KEYS = {"timestamp", "time_format", "unit", "separator", "decimal", "thousands",
                "encoding", "skip_rows", "sign_source", "generator", "phases", "notes",
                "blank_means_zero", "battery_missing"}


def load_profile(path):
    profile = json.loads(Path(path).read_text(encoding="utf-8-sig"))
    if not isinstance(profile, dict):
        raise ValueError("The profile must be a JSON object, starting with {")
    unknown = sorted(set(profile) - PROFILE_KEYS)
    if unknown:
        raise ValueError(f"The profile has unknown settings: {unknown}")
    missing = [k for k in ("timestamp", "phases", "sign_source") if not profile.get(k)]
    if missing:
        raise ValueError(f"The profile is missing: {missing}")
    if not str(profile["sign_source"]).strip():
        raise ValueError('"sign_source" must say how you know the signs are right')
    if profile.get("unit", "W") not in UNITS:
        raise ValueError('"unit" must be "W" or "kW"')
    if type(profile.get("skip_rows", 0)) is not int:
        raise ValueError('"skip_rows" must be a whole number without quotes')
    phases = profile["phases"]
    if not isinstance(phases, dict) or not all(isinstance(p, dict) for p in phases.values()):
        raise ValueError('"phases" must look like {"L1": {"grid": [...], "inverter": [...]}}')
    for name, phase in phases.items():
        if not phase.get("grid") or not phase.get("inverter"):
            raise ValueError(f"Phase {name} needs both 'grid' and 'inverter' columns")
    return profile


def rated_watts(text):
    value = float(text)
    if not math.isfinite(value) or value < 1000:
        raise argparse.ArgumentTypeError("must be in watts, so 50 kW is 50000")
    return value


def as_list(names):
    return [names] if isinstance(names, str) else list(names)


def read_column(raw, name, notes, blank_is_zero):
    column = raw[name]
    numbers = pd.to_numeric(column, errors="coerce")
    written = int(column.notna().sum())
    lost = written - int(numbers.notna().sum())
    if lost > MAX_BAD_NUMBERS * written:
        raise ValueError(f'Many values in "{name}" are not numbers. If they look like 12,5 '
                         'then set "decimal": "," in the profile. If they look like 1,234 '
                         'then set "thousands": ",".')
    if lost:
        note = f'{lost} values in "{name}" are not numbers and were ignored.'
        if note not in notes:
            notes.append(note)
    return numbers.where(column.notna(), 0) if blank_is_zero else numbers


def add_columns(raw, names, notes, zero_if_blank=()):
    """Add columns together. A '-' in front of a name flips its sign."""
    total = 0.0
    for name in as_list(names):
        sign = -1 if name.startswith("-") else 1
        column = name.removeprefix("-")
        total = total + sign * read_column(raw, column, notes, column in zero_if_blank)
    return total


def find_stuck(values, other=None):
    """True where a non-zero reading is frozen.

    A steady night can look frozen too, so a short flat stretch only counts
    if the other reading moved while this one did not.
    """
    index = values.index.to_series()
    new_run = values.ne(values.shift()) | (index.diff() > MAX_GAP)
    run = new_run.cumsum().to_numpy()
    groups = index.groupby(run)
    length = groups.transform("max") - groups.transform("min")
    stuck = (length >= STUCK_LONG).to_numpy()
    if other is not None:
        groups = other.groupby(run)
        moved = groups.transform("max") - groups.transform("min")
        stuck = stuck | ((length >= STUCK_SHORT).to_numpy() & (moved > MOVED_W).to_numpy())
    return stuck & values.ne(0).to_numpy()


def read_times(written, profile, notes):
    zones = written.astype(str).str.extract(
        r"\d:\d{2}(?::\d{2})?(?:\.\d+)?\s*(Z|[+-]\d{2}:?\d{2})$")[0].dropna().unique()
    mixed = len(zones) > 1
    if mixed:
        notes.append("The times use more than one time zone, so they were converted to UTC.")
    times = pd.to_datetime(written, format=profile.get("time_format", "ISO8601"),
                           errors="coerce", utc=mixed)
    bad = times.isna() & written.notna()
    if bad.mean() > MAX_BAD_TIMES:
        raise ValueError(f'Could not read times like "{written[bad].iloc[0]}". Set '
                         '"time_format" in the profile, for example "%d/%m/%Y %H:%M".')
    return times, int(bad.sum())


def load_site(path, profile):
    phases, notes = profile["phases"], []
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
                      thousands=profile.get("thousands"),
                      encoding=profile.get("encoding", "utf-8"),
                      skiprows=profile.get("skip_rows", 0),
                      skipinitialspace=True,
                      usecols=lambda c: c.strip() in wanted)
    raw.columns = [c.strip() for c in raw.columns]
    missing = sorted(wanted - set(raw.columns))
    if missing:
        raise ValueError(f"Columns not found in the CSV: {missing}")

    times, bad_times = read_times(raw[profile["timestamp"]], profile, notes)
    zero_if_blank = as_list(profile.get("blank_means_zero", []))

    data = {"generator": 0.0}
    if generator:
        columns = [n.removeprefix("-") for n in generator]
        blank = int(raw[columns].isna().any(axis=1).sum())
        if blank:
            notes.append(f"The generator was blank in {blank} rows and was counted as off.")
        data["generator"] = add_columns(raw, generator, notes, columns)
    for p, phase in phases.items():
        data[f"Grid_CT_{p}_W"] = add_columns(raw, phase["grid"], notes, zero_if_blank)
        inverter = add_columns(raw, phase["inverter"], notes, zero_if_blank)
        blank = int(inverter.isna().sum())
        if blank:
            notes.append(f"{p}: {blank} rows had a blank or unreadable inverter value and were "
                         'ignored. If blank means zero, list the column in "blank_means_zero".')
        data[f"Inv_Out_{p}_W"] = inverter
    df = pd.DataFrame(data, index=raw.index) * UNITS[unit]
    df.index = pd.DatetimeIndex(times)
    df = df[df.index.notna()].sort_index()
    if df.index.has_duplicates:
        notes.append(f"{int(df.index.duplicated().sum())} rows repeated a time and were averaged.")
        df = df.groupby(level=0).mean()
    if len(df) < 2:
        raise ValueError("The CSV has fewer than two readings.")

    gap = df.index.to_series().diff().median()
    if gap > MAX_GAP:
        raise ValueError("Readings are over 20 minutes apart, too slow for this check.")

    stuck_hours = {}
    for p in phases:
        name = f"Grid_CT_{p}_W"
        stuck = find_stuck(df[name], df[f"Inv_Out_{p}_W"])
        stuck_hours[p] = int(stuck.sum()) * gap / pd.Timedelta("1h")
        df[name] = df[name].mask(stuck)

    df = df.resample("5min").mean()
    df = df[df["generator"].abs() < 50]      # skip generator periods and gaps
    df.attrs["stuck_hours"] = stuck_hours
    df.attrs["bad_times"] = bad_times
    df.attrs["battery_missing"] = bool(profile.get("battery_missing", False))
    df.attrs["notes"] = notes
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
    skipped = int(unclear.sum())
    labels = share[usable].map(lambda s: "reversed" if s >= 0.9 else "normal")

    if skipped > MAX_UNCLEAR * (len(labels) + skipped):
        if 2 * int(broken.sum()) >= skipped:
            return None, (f"{skipped} days have readings that conflict, so check for a hidden "
                          "power source or a wrong battery sign")
        return None, (f"{skipped} days point both ways, which can mean a hidden power source "
                      "or a sensor that was changed partway")
    if len(labels) < MIN_DAYS:
        return None, (f"only {len(labels)} usable days, and a usable day needs "
                      "enough grid buying")

    changed = labels[labels != labels.shift()].index[1:]
    if len(changed) == 1:
        before = labels[labels.index < changed[0]]
        after = labels[labels.index >= changed[0]]
        if min(len(before), len(after)) >= 2:
            return None, (f"changed from {before.iloc[0]} to {after.iloc[0]} "
                          f"around {changed[0].date()}")

    top = labels.mode().iloc[0]
    agree = int((labels == top).sum())
    if agree < DAYS_AGREE * len(labels):
        return None, "the days disagree with each other"
    reason = f"{agree} of {len(labels)} usable days look {top}"
    if agree < len(labels):
        reason += f", but {labels.index[labels != top][-1].date()} does not"
    if skipped:
        reason += f", and {skipped} unclear days were ignored"
    return top, reason


def daily_ramps(inv, grid, tolerance):
    """For each day, how far the grid reading moves when the inverter output jumps."""
    previous = grid.shift()
    limit = pd.concat([tolerance, tolerance.shift()], axis=1).max(axis=1)
    use = (
        (inv.index.to_series().diff() <= MAX_GAP)
        & (inv.diff().abs() >= 3 * limit)
        & (grid.abs() > 2 * limit)
        & (previous.abs() > 2 * limit)
        & (grid * previous > 0)
    )
    ratio = (grid.diff() / inv.diff())[use]
    days = ratio.groupby(ratio.index.normalize())
    return days.median()[days.size() >= MIN_RAMPS_PER_DAY]


def check_ramps(inv, grid, tolerance):
    """When inverter output rises, grid import should fall by about as much.

    Returns "normal", "reversed", "half" (changes are half the expected size) or None.
    """
    daily = daily_ramps(inv, grid, tolerance)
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


def ramps_alone(inv, grid, tolerance):
    """Settle a site that rarely buys, using solar jumps. Returns None if unsure."""
    daily = daily_ramps(inv, grid, tolerance)
    normal = daily.between(-1.35, -0.65)
    flipped = daily.between(0.65, 1.35)
    votes_normal = int(((inv + grid >= -tolerance) & (inv - grid < -tolerance)).sum())
    votes_flipped = int(((inv + grid < -tolerance) & (inv - grid >= -tolerance)).sum())

    if (len(daily) >= RAMPS_CLEAR_DAYS and normal.mean() >= RAMPS_DECIDE_AGREE
            and votes_flipped <= votes_normal):
        return "unlikely", (f"too little buying to test, but on {int(normal.sum())} of "
                            f"{len(daily)} days the grid reading fell when the inverter "
                            "rose, as it should")
    if (len(daily) >= RAMPS_ACCUSE_DAYS and flipped.mean() >= RAMPS_DECIDE_AGREE
            and votes_normal <= votes_flipped):
        return "likely", (f"too little buying to test, but on {int(flipped.sum())} of "
                          f"{len(daily)} days the grid reading rose with the inverter "
                          "instead of falling")
    return None


def check_phase(df, phase, rated_w, phase_count=3):
    data = df[[f"Inv_Out_{phase}_W", f"Grid_CT_{phase}_W"]].dropna()
    if data.empty:
        return "can't tell", "no usable readings, they are blank or stuck"
    inv, grid = data.iloc[:, 0], data.iloc[:, 1]
    if (grid == 0).all():
        return "can't tell", "the grid reading is zero the whole time"
    if (inv.abs() < 20).all():
        return "can't tell", "the inverter reading is zero the whole time, so it can't be used"
    tolerance = max(100, 0.02 * rated_w / phase_count) + 0.05 * inv.abs()

    energy, reason = check_energy(inv, grid, tolerance)
    ramps = check_ramps(inv, grid, tolerance)

    if ramps == "half":
        return "can't tell", ("grid changes are about half the expected size, so check for "
                              "a sensor on the wrong phase or a wrong CT ratio")
    if energy is None:
        alone = ramps_alone(inv, grid, tolerance) if reason.startswith("only ") else None
        if alone and (alone[0] == "unlikely" or not df.attrs.get("battery_missing")):
            return alone
        if (grid.abs() <= tolerance).mean() >= 0.98:
            reason = ("the grid reading barely moves, so the clamp may be dead or not fitted, "
                      "or the battery may be covering everything")
        if ramps:
            reason += f"; ramps alone suggest {ramps}"
        return "can't tell", reason
    if ramps and ramps != energy:
        return "can't tell", f"{reason}, but ramps suggest {ramps}"

    if energy == "reversed" and ramps is None:
        if df.attrs.get("battery_missing"):
            return "can't tell", ("looks reversed, but there are no battery readings, and a "
                                  "battery selling power looks the same")
        # Hidden solar can look like a reversed sensor while the inverter is producing.
        seen = (inv <= tolerance) & (inv + grid < -tolerance)
        if seen[seen].index.normalize().nunique() < MIN_DAYS:
            return "can't tell", ("looks reversed only while the inverter is producing, "
                                  "so a hidden power source could explain it")

    reason += "; ramps agree" if ramps else "; no clear ramps to compare"
    return ("likely" if energy == "reversed" else "unlikely"), reason


def print_notes(site, profile):
    if profile.get("notes"):
        print(f"Note: {profile['notes']}")
    for note in site.attrs["notes"]:
        print(f"Note: {note}")
    if site.attrs["bad_times"]:
        print(f"Warning: skipped {site.attrs['bad_times']} rows with unreadable times.")
    for p, hours in site.attrs["stuck_hours"].items():
        if hours >= 1:
            print(f"Warning: the {p} clamp was stuck on one value for {hours:.0f} hours. "
                  "Those readings were ignored.")
    print(f"Sign settings came from: {profile['sign_source']}")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("csv")
    parser.add_argument("--profile", required=True, help="JSON file describing the CSV")
    parser.add_argument("--rated", type=rated_watts, required=True, help="inverter size in W")
    args = parser.parse_args()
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
    print_notes(site, profile)
    if "likely" in verdicts:
        print("Possible causes: a backwards sensor, a sensor on the wrong phase,")
        print("an unmeasured power source, or the wrong signs in the profile.")
    if verdicts != {"unlikely"}:
        print("To check on site: at night, with battery discharge disabled in the settings,")
        print("switch on a big load on that phase. Grid import should rise.")


if __name__ == "__main__":
    main()
