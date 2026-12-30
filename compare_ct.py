"""Compare the external grid clamp with the grid sensor inside the inverter."""
import argparse
import sys
import pandas as pd
from reversed_ct import find_stuck, load_profile, load_site, print_notes, rated_watts

MIN_MINUTES = 60      # of importing, per day
MIN_DAYS = 3
AGREE = 0.9
TIPS = {
    "reversed": "Reversed can also mean the wrong signs in the profile.",
    "dead": "Dead can also mean the clamp was never fitted.",
    "wrong size": "Wrong size can mean the wrong phase or the wrong CT ratio.",
}


def compare(outside, inside, rated_w, phase_count=3):
    """Only use times when the inverter imports. The clamp must then read at least as much."""
    limit = max(500, 0.06 * rated_w / phase_count)
    data = pd.DataFrame({"outside": outside, "inside": inside}).dropna()
    busy = data[data["inside"] > limit]
    if busy.empty:
        return "can't tell", f"the inverter never imports more than {limit:.0f} W"
    minutes = data.index.to_series().diff().median() / pd.Timedelta("1min")
    per_day = busy.groupby(busy.index.normalize()).size() * minutes
    if (per_day >= MIN_MINUTES).sum() < MIN_DAYS:
        return "can't tell", (f"needs {MIN_DAYS} days with at least {MIN_MINUTES} minutes "
                              f"of import over {limit:.0f} W")

    ratio = busy["outside"] / busy["inside"]
    typical = ratio.median()
    kinds = {
        "working": ratio > 0.65,
        "reversed": ratio < -0.65,
        "dead": ratio.abs() < 0.2,
        "wrong size": ratio.abs().between(0.2, 0.65),
    }
    for name, match in kinds.items():
        if match.mean() >= AGREE:
            reason = f"the clamp reads {typical * 100:.0f}% of the inside reading"
            if abs(typical) > 1.5:
                reason += ", so check for loads between the two sensors or a wrong CT ratio"
            return name, reason
    return "can't tell", "the two readings do not match in a consistent way"


def load_both(path, profile):
    phases = {}
    for name, phase in profile["phases"].items():
        if not phase.get("inside"):
            raise ValueError(f"Phase {name} needs an 'inside' column for this check")
        phases[name] = {"grid": phase["grid"], "inverter": phase["inside"]}
    site = load_site(path, {**profile, "phases": phases})
    inside_stuck = {}
    for name in phases:
        column = f"Inv_Out_{name}_W"      # holds the inside reading here
        stuck = find_stuck(site[column], site[f"Grid_CT_{name}_W"])
        inside_stuck[name] = int(stuck.sum()) * 5 / 60
        site[column] = site[column].mask(stuck)
    site.attrs["inside_stuck_hours"] = inside_stuck
    return site


def check_clamp(site, phase, rated_w, phase_count):
    verdict, reason = compare(site[f"Grid_CT_{phase}_W"], site[f"Inv_Out_{phase}_W"],
                              rated_w, phase_count)
    if verdict == "can't tell":
        hours = site.attrs["stuck_hours"][phase]
        if hours >= 12:
            return "frozen", f"the clamp was stuck on one value for {hours:.0f} hours"
        hours = site.attrs["inside_stuck_hours"][phase]
        if hours >= 12:
            reason = f"the inside sensor was stuck on one value for about {hours:.0f} hours"
    return verdict, reason


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("csv")
    parser.add_argument("--profile", required=True, help="JSON file describing the CSV")
    parser.add_argument("--rated", type=rated_watts, required=True, help="inverter size in W")
    args = parser.parse_args()
    try:
        profile = load_profile(args.profile)
        site = load_both(args.csv, profile)
    except (OSError, ValueError) as error:
        sys.exit(f"Error: {error}")
    print("Does the external clamp agree with the inverter?")
    seen = set()
    for p in profile["phases"]:
        verdict, reason = check_clamp(site, p, args.rated, len(profile["phases"]))
        seen.add(verdict)
        print(f"  {p}: {verdict} ({reason})")
    print_notes(site, profile)
    for verdict, tip in TIPS.items():
        if verdict in seen:
            print(tip)


if __name__ == "__main__":
    main()
