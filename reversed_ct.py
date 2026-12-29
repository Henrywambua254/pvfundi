import argparse
import pandas as pd

PHASES = ["L1", "L2", "L3"]
MIN_VOTE_MINUTES = 100
MIN_DAYS = 3


def load_site(path, export_positive=False):
    cols = ["Timestamp_EAT", "Gen_Power_W"]
    cols += [f"Grid_CT_{p}_W" for p in PHASES]
    cols += [f"Inv_Out_{p}_W" for p in PHASES]
    df = pd.read_csv(path, usecols=cols, parse_dates=["Timestamp_EAT"])
    df = df.set_index("Timestamp_EAT").sort_index()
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
    good = (votes * 5 >= MIN_VOTE_MINUTES) & (daily["mismatch"] <= 0.1 * size)
    share = daily["reversed"][good] / votes[good]
    labels = share[(share >= 0.9) | (share <= 0.1)].map(
        lambda s: "reversed" if s >= 0.9 else "normal")

    if len(labels) < MIN_DAYS:
        return "can't tell", f"only {len(labels)} usable days"
    if labels.nunique() == 1:
        verdict = "likely" if labels.iloc[0] == "reversed" else "unlikely"
        return verdict, f"all {len(labels)} usable days look {labels.iloc[0]}"
    changed = labels[labels != labels.shift()].index[1:]
    if len(changed) == 1:
        before, after = labels[labels.index < changed[0]], labels[labels.index >= changed[0]]
        if min(len(before), len(after)) >= 2:
            return "can't tell", (f"changed from {before.iloc[0]} to {after.iloc[0]} "
                                  f"around {changed[0].date()}")
    return "can't tell", "the days disagree with each other"


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("csv")
    parser.add_argument("--rated", type=float, required=True, help="inverter size in W")
    parser.add_argument("--export-positive", action="store_true")
    args = parser.parse_args()
    site = load_site(args.csv, args.export_positive)
    print("Is the grid reading reversed?")
    results = {p: check_phase(site, p, args.rated) for p in PHASES}
    for p, (verdict, reason) in results.items():
        print(f"  {p}: {verdict} ({reason})")
    if any(verdict == "likely" for verdict, _ in results.values()):
        print("Possible causes: a backwards sensor, a sensor on the wrong phase,")
        print("or the wrong sign setting for this brand. Check on site first.")