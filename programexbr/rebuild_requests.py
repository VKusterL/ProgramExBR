"""Rebuild the requests sent to the models and check them against the archive.

Default mode: rebuild every archived batch file listed in
data/archived_requests.json.gz from the hydrated exercises, write it to
WORK/out/, and compare each line and each whole file with the SHA-256 of the
archived one. Two of these files are read by scripts/21_audita_release.py.

Configuration mode: write the requests of one configuration (model, task,
prompt variant and run), for the exercises that have a stored answer in it, so
that the experiment can be run again. For a model served through Ollama the
lines are the bodies that scripts/06 sent to /api/generate.

Usage
  python -m programexbr.rebuild_requests
  python -m programexbr.rebuild_requests --config gpt-5-mini categoria "pt|estrita|canonica" 1
  python -m programexbr.rebuild_requests --config qwen2.5:7b categoria "pt|estrita|canonica" 1
"""
import argparse
import json
import sys
from pathlib import Path

from .common import (BATCH_DIR, DATA, DATASET_DIR, read_json, read_jsonl,
                     sha256_bytes, sha256_file)
from .model_requests import Builder, line_of


def load(work):
    folder = Path(work) / DATASET_DIR
    if not (folder / "exercises.jsonl").exists():
        sys.exit(f"{folder / 'exercises.jsonl'} not found: run programexbr.hydrate first")
    runs = read_jsonl(folder / "label_runs.jsonl.gz")
    builder = Builder(read_jsonl(folder / "exercises.jsonl"),
                      read_jsonl(folder / "taxonomy.jsonl"), runs)
    return builder, runs


def rebuild_archive(builder, work, only):
    manifest = read_json(DATA / "archived_requests.json.gz")
    out = Path(work) / BATCH_DIR
    out.mkdir(parents=True, exist_ok=True)
    report, total, same = {}, 0, 0
    print(f"{'lines identical':>18s}  file")
    for name, info in manifest["files"].items():
        if only and name not in only:
            continue
        expected = manifest["line_sha256"][info["model"]]
        lines, identical, missing = [], 0, []
        for custom_id in info["custom_ids"]:
            try:
                request = builder.request(info["model"], custom_id)
            except KeyError:
                request = None
            if request is None:
                missing.append(custom_id)
                continue
            line = line_of(request)
            identical += sha256_bytes(line.encode("utf-8")) == expected[custom_id]
            lines.append(line)
        path = out / name
        with open(path, "w", encoding="utf-8", newline="") as f:
            for line in lines:
                f.write(line + info["newline"])
        file_identical = sha256_file(path) == info["sha256"]
        n = len(info["custom_ids"])
        total += n
        same += identical
        report[name] = {"lines": n, "identical_lines": identical,
                        "not_built": missing, "file_identical": file_identical}
        flag = "" if file_identical else "   file differs"
        print(f"{identical:8d} / {n:<7d}  {name}{flag}")
    files_ok = sum(r["file_identical"] for r in report.values())
    print(f"\n{same} of {total} request lines and {files_ok} of {len(report)} files are "
          f"identical to the archived ones.")
    (Path(work) / "requests_report.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    return 0


def write_configuration(builder, runs, work, model, task, variant, run, targets_from, output):
    source = targets_from or model
    ids = sorted({r["exercise_id"] for r in runs if r["model"] == source and r["task"] == task
                  and r["prompt_variant"] == variant and r.get("run", 1) == run})
    if not ids:
        sys.exit(f"no stored answer for {source} / {task} / {variant} / run {run}; "
                 "use --targets-from with a model that has one")
    provider = next(r["provider"] for r in runs if r["model"] == source)
    archived = read_json(DATA / "archived_requests.json.gz")["line_sha256"].get(model, {})
    output = Path(output or Path(work) / "requests" /
                  f"{model}_{task}_{variant.replace('|', '-')}_r{run}.jsonl".replace(":", "-"))
    output.parent.mkdir(parents=True, exist_ok=True)
    written = checked = identical = 0
    with open(output, "w", encoding="utf-8", newline="\n") as f:
        for eid in ids:
            custom_id = f"{eid}|{task}|{variant}|r{run}"
            if provider == "ollama" and model == source:
                body = builder.ollama_request(model, custom_id)
                if body is None:
                    continue
                f.write(json.dumps({"exercise_id": eid, "body": body}, ensure_ascii=False) + "\n")
            else:
                request = builder.request(model, custom_id)
                if request is None:
                    continue
                line = line_of(request)
                if custom_id in archived:
                    checked += 1
                    identical += sha256_bytes(line.encode("utf-8")) == archived[custom_id]
                f.write(line + "\n")
            written += 1
    print(f"{written} requests written to {output}")
    if checked:
        print(f"{identical} of {checked} are identical to archived requests")
    elif provider != "ollama":
        print("no archived copy of these requests to compare with")
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--work", default="work")
    ap.add_argument("--files", nargs="*", help="only these archived batch files")
    ap.add_argument("--config", nargs=4, metavar=("MODEL", "TASK", "VARIANT", "RUN"))
    ap.add_argument("--targets-from", help="take the exercises from this model's answers")
    ap.add_argument("--output", help="output file of --config")
    args = ap.parse_args(argv)
    builder, runs = load(args.work)
    if args.config:
        model, task, variant, run = args.config
        return write_configuration(builder, runs, args.work, model, task, variant,
                                   int(run), args.targets_from, args.output)
    return rebuild_archive(builder, args.work, set(args.files or []))


if __name__ == "__main__":
    sys.exit(main())
