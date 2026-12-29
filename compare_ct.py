"""Compare the external grid clamp with the grid sensor inside the inverter."""
import argparse
import sys
import pandas as pd
from reversed_ct import load_profile, load_site

MIN_ROWS = 20
MIN_DAYS = 3
AGREE = 0.9


def compare(outside, inside, rated_w, phase_count=3):
    """Only use times when the inverter imports. The clamp must then read at least as much."""
    limit = max(500, 0.06 * rated_w / phase_count)
    data = pd.DataFrame({"outside": outside, "inside": inside}).dropna()
    busy = data[data["inside"] > limit]
    if len(busy) < MIN_ROWS or busy.index.normalize().nunique() < MIN_DAYS:
        return "can't tell", f"the inverter rarely imports more than {limit:.0f} W"
    ratio = busy["outside"] / busy["inside"]
    kinds = {
        "working": ratio > 0.65,
        "reversed": ratio < -0.65,
        "dead": ratio.abs() < 0.2,
        "wrong size": ratio.abs().between(0.2, 0.65),
    }
    for name, match in kinds.items():
        if match.mean() >= AGREE:
            return name, f"the clamp reads {ratio.median() * 100:.0f}% of the inside reading"
    return "can't tell", "the two readings do not match in a consistent way"


def load_both(path, profile):
    phases = {}
    for name, phase in profile["phases"].items():
        if not phase.get("inside"):
            raise ValueError(f"Phase {name} needs an 'inside' column for this check")
        phases[name] = {"grid": phase["grid"], "inverter": phase["inside"]}
    return load_site(path, {**profile, "phases": phases})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("csv")
    parser.add_argument("--profile", required=True, help="JSON file describing the CSV")
    parser.add_argument("--rated", type=float, required=True, help="inverter size in W")
    args = parser.parse_args()
    if args.rated < 1000:
        parser.error("--rated is in watts, so 50 kW is 50000")
    try:
        profile = load_profile(args.profile)
        site = load_both(args.csv, profile)
    except (OSError, ValueError) as error:
        sys.exit(f"Error: {error}")
    print("Does the external clamp agree with the inverter?")
    for p in profile["phases"]:
        verdict, reason = compare(site[f"Grid_CT_{p}_W"], site[f"Inv_Out_{p}_W"],
                                  args.rated, len(profile["phases"]))
        print(f"  {p}: {verdict} ({reason})")
    if site.attrs["bad_times"]:
        print(f"Warning: skipped {site.attrs['bad_times']} rows with unreadable times.")
    print("Dead can also mean the clamp was never fitted.")
    print("Wrong size can mean the wrong phase or the wrong CT ratio.")


if __name__ == "__main__":
    main()
