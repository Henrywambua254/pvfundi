import sys
from pathlib import Path
import pandas as pd

for path in sorted(Path(sys.argv[1]).glob("*.csv")):
    df = pd.read_csv(path, low_memory=False)
    print(f"\n=== {path.name}: {len(df):,} rows ===")
    for col in df.columns:
        s = df[col]
        if pd.api.types.is_numeric_dtype(s):
            info = f"min {float(s.min()):g}, max {float(s.max()):g}"
        else:
            info = f"{s.nunique()} values, first {s.iloc[0]}, last {s.iloc[-1]}"
        print(f"  {col}: {info}, {s.isna().sum()} blank")