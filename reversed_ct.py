import argparse
import pandas as pd

PHASES = ["L1", "L2", "L3"]
MIN_VOTE_MINUTES = 100
MIN_DAYS = 3
MAX_UNCLEAR = 0.2


def load_site(path, export_positive=False):
    cols = ["Timestamp_EAT", "Gen_Power_W"]
    cols += [f"Grid_CT_{p}_W" for p in PHASES]
    cols += [f"Inv_Out_{p}_W" for p in PHASES]
    df = pd.read_csv(path, usecols=cols, parse_dates=["Timestamp_EAT"])
    df = df.set_index("Timestamp_EAT").sort_index()
    gap = df.index.to_series().diff().median()
    if gap > pd.Timedelta("15min"):
        raise ValueError("Readings are over 15 minutes apart, too slow for this check.")
    if export_positive:                      # make import positive everywhere
        for p in PHASES:
            df[f"Grid_CT_{p}_W"] *= -1
    df = df.resample("5min").mean().dropna()
    return df[df["Gen_Power_W"] < 50]        # skip generator periods


def check_phase(df, phase, rated_w):
    inv = df[f"Inv_Out_{phase}_W"]
    grid = df[f"Grid_CT_{phase}_W"]
    tolerance = max(100, 0.02 * rated_w / 3) + 0.05 * inv.abs()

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


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("csv")
    parser.add_argument("--rated", type=float, required=True, help="inverter size in W")
    parser.add_argument("--export-positive", action="store_true",
                        help="use if the meter counts export as positive")
    args = parser.parse_args()
    if args.rated < 1000:
        parser.error("--rated is in watts, so 50 kW is 50000")
    site = load_site(args.csv, args.export_positive)
    print("Is the grid reading reversed?")
    results = {p: check_phase(site, p, args.rated) for p in PHASES}
    for p, (verdict, reason) in results.items():
        print(f"  {p}: {verdict} ({reason})")
    if any(verdict == "likely" for verdict, _ in results.values()):
        print("Possible causes: a backwards sensor, a sensor on the wrong phase,")
        print("an unmeasured power source, or the wrong sign setting for this brand.")
        print("Check on site first.")
