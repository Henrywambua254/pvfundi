import sys
import pandas as pd

COLUMNS = {
    "Seq": "seconds",
    "Power W": "load_w",
    "BatCHG V": "battery_v",
    "BatCur A": "battery_a",   # positive = discharging
    "GRID V": "grid_v",
    "GRID A": "grid_a",
    "Pv AH": "pv_ah",
    "Site AH": "load_wh",      # labelled AH, but it is really Wh
}


def load_csv(path):
    raw = pd.read_csv(path, sep=";", skipinitialspace=True)
    raw.columns = raw.columns.str.strip()
    missing = [c for c in COLUMNS if c not in raw.columns]
    if missing:
        raise ValueError(f"Missing columns: {missing}")
    df = raw[list(COLUMNS)].rename(columns=COLUMNS)
    df = df.apply(pd.to_numeric, errors="coerce").dropna()
    df = df.drop_duplicates("seconds").sort_values("seconds")
    df = df.reset_index(drop=True)
    df["battery_w"] = df["battery_v"] * df["battery_a"]
    return df


if __name__ == "__main__":
    data = load_csv(sys.argv[1])
    minutes = (data["seconds"].iloc[-1] - data["seconds"].iloc[0]) / 60
    print(f"{len(data)} rows, {minutes:.1f} minutes")