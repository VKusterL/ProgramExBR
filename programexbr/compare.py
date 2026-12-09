"""Compare a reanalysis output with the one published with the article.

Usage
  python -m programexbr.compare work/out/revisao/auditoria.json results/auditoria.json

The files are first compared byte by byte. If they differ, every value that
differs is listed with its path, and numbers are compared with a tolerance,
since another NumPy version can change the last digits of bootstrap results.
"""
import argparse
import json
import math
import sys
from pathlib import Path


def walk(a, b, path, tol, out):
    if isinstance(a, dict) and isinstance(b, dict):
        for k in sorted(set(a) | set(b)):
            if k not in a or k not in b:
                out.append((f"{path}.{k}", a.get(k, "<missing>"), b.get(k, "<missing>")))
            else:
                walk(a[k], b[k], f"{path}.{k}", tol, out)
    elif isinstance(a, list) and isinstance(b, list) and len(a) == len(b):
        for i, (x, y) in enumerate(zip(a, b)):
            walk(x, y, f"{path}[{i}]", tol, out)
    elif (isinstance(a, (int, float)) and isinstance(b, (int, float))
          and not isinstance(a, bool) and not isinstance(b, bool)):
        if not math.isclose(a, b, rel_tol=tol, abs_tol=tol):
            out.append((path, a, b))
    elif a != b:
        out.append((path, a, b))


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("mine")
    ap.add_argument("published")
    ap.add_argument("--tol", type=float, default=1e-9)
    args = ap.parse_args(argv)
    mine, published = Path(args.mine), Path(args.published)
    if mine.read_bytes() == published.read_bytes():
        print("The two files are byte-identical.")
        return 0
    diffs = []
    walk(json.loads(mine.read_text(encoding="utf-8")),
         json.loads(published.read_text(encoding="utf-8")), "$", args.tol, diffs)
    if not diffs:
        print(f"The files differ in formatting only; all values agree within {args.tol}.")
        return 0
    print(f"{len(diffs)} values differ (yours, then the published one):")
    for path, x, y in diffs[:200]:
        print(f"  {path}: {json.dumps(x, ensure_ascii=False)[:80]} != {json.dumps(y, ensure_ascii=False)[:80]}")
    return 1


if __name__ == "__main__":
    sys.exit(main())
