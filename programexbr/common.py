"""Definitions shared by the tools: text fields, hashes and file locations."""
import gzip
import hashlib
import json
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
DATA = REPO / "data"
RESULTS = REPO / "results"

# Fields written by the platforms and their authors. This repository does not
# distribute them; the hydration tool collects them again from the sources.
TEXT_FIELDS = ("titulo", "statement_md", "input_spec", "output_spec",
               "constraints", "secoes_extras", "samples")

# Files read by scripts/21_audita_release.py, inside the folder given by --root.
DATASET_DIR = Path("release") / "dados"
BATCH_DIR = Path("out")


def canonical_json(value):
    """Bytes that represent a JSON value regardless of key order or spacing."""
    return json.dumps(value, ensure_ascii=False, sort_keys=True,
                      separators=(",", ":")).encode("utf-8")


def hash_view(field, value):
    """The part of a field covered by its hash.

    Test cases are compared by input and output only. Neps Academy gives each
    test case an internal id, and these ids changed after the collection
    (exercise neps:1, checked on December 9th, 2026) while the input and output
    stayed the same. The original ids are kept in the manifest instead.
    """
    if field == "samples" and value is not None:
        return [{k: v for k, v in case.items() if k != "id"} for case in value]
    return value


def field_sha256(field, value):
    return hashlib.sha256(canonical_json(hash_view(field, value))).hexdigest()


def record_line(record):
    """The exact line used for each record in exercises.jsonl."""
    return json.dumps(record, ensure_ascii=False)


def sha256_bytes(data):
    return hashlib.sha256(data).hexdigest()


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def read_jsonl(path):
    path = Path(path)
    opener = gzip.open if path.suffix == ".gz" else open
    with opener(path, "rt", encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


def read_json(path):
    path = Path(path)
    opener = gzip.open if path.suffix == ".gz" else open
    with opener(path, "rt", encoding="utf-8") as f:
        return json.load(f)
