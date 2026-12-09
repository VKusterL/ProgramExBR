"""Collect the texts of the exercises again and rebuild the dataset file.

This repository does not distribute the titles, statements, input and output
specifications, constraints, extra sections and test cases of the exercises,
because they belong to the platforms and their authors. This tool downloads
them from the sources, turns each page or API response into a record with the
code that built the dataset (programexbr/parsers), and checks every field
against the SHA-256 published in data/hydration_manifest.jsonl. When all fields
of all exercises match, the file it writes is byte-identical to the one used in
the article, whose SHA-256 is in data/release_files.json.

Sources
  neps  Neps Academy public API (api.neps.academy), one request per exercise.
  obi   Pratique OBI pages (olimpiada.ic.unicamp.br), one request per exercise.
        When a page is missing or differs, the Internet Archive copy is tried.
  spoj  SPOJ Brasil asks browsers to pass a Cloudflare check, so the tool reads
        the copies kept by the Internet Archive (web.archive.org). Pages saved
        by hand from a browser can be given with --spoj-pages (CODE.html).

Usage
  python -m programexbr.hydrate --contact you@example.org
  python -m programexbr.hydrate --contact you@example.org --platforms neps --limit 10
  python -m programexbr.hydrate --contact you@example.org --spoj-pages pages/
  python -m programexbr.hydrate --offline

Every download is kept under WORK/cache, so an interrupted run resumes where it
stopped, and a later run makes no request for what is already there. Requests
go out one at a time, with a pause of --delay seconds per host.
"""
import argparse
import json
import random
import re
import shutil
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import quote, urlsplit

import requests
from bs4 import BeautifulSoup

from .common import (DATA, DATASET_DIR, TEXT_FIELDS, field_sha256, read_json,
                     read_jsonl, record_line, sha256_bytes, sha256_file)
from .parsers import neps as neps_parser
from .parsers import obi as obi_parser
from .parsers import spoj as spoj_parser

TOOL = "ProgramExBR-hydrate/1.1"
REPO_URL = "https://github.com/VKusterL/ProgramExBR"
WAYBACK = "https://web.archive.org/web/{ts}id_/{url}"
CDX = "https://web.archive.org/cdx/search/cdx"
RE_SNAPSHOT = re.compile(r"/web/(\d{14})id_/")
MAX_SNAPSHOTS = 6


def now_iso():
    return datetime.now(timezone.utc).isoformat()


class Fetcher:
    """Polite HTTP client: one request at a time, a pause per host, backoff."""

    def __init__(self, contact, delay):
        self.session = requests.Session()
        self.session.headers.update({
            "User-Agent": f"{TOOL} (+{REPO_URL}; contact: {contact})",
            "Accept-Language": "pt-BR,pt;q=0.9",
        })
        self.delay = delay
        self.last = {}
        self.requests = 0

    def get(self, url, headers=None, attempts=5):
        host = urlsplit(url).netloc
        response = None
        for attempt in range(1, attempts + 1):
            pause = (self.delay + random.uniform(0, 0.25 * self.delay)
                     - (time.monotonic() - self.last.get(host, 0.0)))
            if pause > 0:
                time.sleep(pause)
            self.last[host] = time.monotonic()
            try:
                response = self.session.get(url, headers=headers, timeout=60)
                self.requests += 1
            except requests.RequestException as error:
                print(f"    {type(error).__name__} on {url}, retrying", file=sys.stderr)
                time.sleep(min(120, 2 ** attempt))
                continue
            if response.status_code == 429 or response.status_code >= 500:
                wait = response.headers.get("Retry-After", "")
                wait = int(wait) if wait.isdigit() else min(300, 5 * 2 ** (attempt - 1))
                print(f"    HTTP {response.status_code} on {url}, waiting {wait}s", file=sys.stderr)
                time.sleep(wait)
                continue
            return response
        return response


class Cache:
    """Raw bytes of every download, with a small JSON note beside each file."""

    def __init__(self, root):
        self.root = Path(root)

    def _paths(self, key):
        safe = re.sub(r"[^A-Za-z0-9._-]", "_", key)
        return self.root / f"{safe}.raw", self.root / f"{safe}.json"

    def get(self, key):
        raw, note = self._paths(key)
        if raw.exists() and note.exists():
            return raw.read_bytes(), json.loads(note.read_text(encoding="utf-8"))
        return None

    def put(self, key, data, note):
        raw, path = self._paths(key)
        raw.parent.mkdir(parents=True, exist_ok=True)
        raw.write_bytes(data)
        path.write_text(json.dumps(note, ensure_ascii=False, indent=1), encoding="utf-8")


def decode_like_requests(data, apparent=False):
    """Decode bytes as the collectors did through the requests library."""
    response = requests.models.Response()
    response._content = data
    response.encoding = (response.apparent_encoding or "utf-8") if apparent else "utf-8"
    return response.text


# --------------------------------------------------------------------------
# parsing: the collectors' own code, applied to each download as its
# collector read it
# --------------------------------------------------------------------------

def parse_neps(data, meta, entry):
    raw = json.loads(data.decode("utf-8"))
    return neps_parser.normaliza_exercicio(raw, None, 200)


def parse_obi(data, meta, entry):
    html = decode_like_requests(data, apparent=True)   # as coletores_v2/obi.py
    info = {"url": meta["canonical_url"],
            **{k: meta["obi"][k] for k in ("modalidade", "ano", "fase", "slug")}}
    return obi_parser.analisa_problema(html, info, 200)


def browser_page(html):
    """The page as a browser builds it, which is what the SPOJ collector read.

    The SPOJ collector did not read the bytes sent by the server. It took each
    page from Chromium, through page.content() in Playwright, which serializes
    the document that the browser built from those bytes with the parsing
    algorithm of the HTML Standard. html5lib implements the same algorithm.
    Among other things, the algorithm stores every CR LF pair and every
    remaining CR as LF, decodes character references written without their
    final semicolon, such as &aacute, closes an open paragraph when another
    paragraph or a heading starts, and opens again, inside the new element,
    the formatting elements, such as <strong> and <code>, that were still open
    in the closed paragraph. The copies in the Internet Archive keep the
    server's bytes, so the tool builds the document with html5lib and gives
    its serialization to the collector's code, as page.content() did. The
    Neps Academy and Pratique OBI collectors read the server's bytes through
    the requests library, so their sources are parsed as they are.
    """
    return str(BeautifulSoup(html, "html5lib"))


def parse_spoj(data, meta, entry):
    html = data.decode("utf-8", errors="replace")
    if spoj_parser.RE_DESAFIO.search(html[:20000]) and "probleminfo" not in html:
        raise ValueError("Cloudflare challenge page, not the problem")
    # The listing title used by the collector is a text field, so it is not
    # published. Without it, the collector's own fallback reads the page title.
    info = {"codigo": meta["spoj"]["codigo"], "url": meta["canonical_url"],
            "titulo_lista": ""}
    return spoj_parser.analisa_problema(browser_page(html), info)


PARSERS = {"neps": parse_neps, "obi": parse_obi, "spoj": parse_spoj}


# --------------------------------------------------------------------------
# sources
# --------------------------------------------------------------------------

class Sources:
    def __init__(self, fetcher, cache, args):
        self.fetcher, self.cache, self.args = fetcher, cache, args
        self.spoj_live_blocked = False

    def _cached_or_fetch(self, key, url, kind, headers=None):
        hit = self.cache.get(key)
        if hit and not (self.args.refresh and hit[1].get("status") != 200):
            return hit
        if self.fetcher is None:
            return None
        response = self.fetcher.get(url, headers=headers)
        status = response.status_code if response is not None else "no response"
        note = {"url": url, "final_url": response.url if response is not None else None,
                "status": status, "source": kind, "fetched_at": now_iso()}
        data = response.content if (response is not None and status == 200) else b""
        self.cache.put(key, data, note)
        return data, note

    def live(self, entry):
        key = f"{entry['plataforma']}/live/{entry['_id']}"
        headers = {"Accept": "application/json"} if entry["plataforma"] == "neps" else None
        hit = self._cached_or_fetch(key, entry["url"], "live", headers)
        if hit and hit[1].get("status") == 200:
            yield hit

    def saved_page(self, entry):
        folder = self.args.spoj_pages
        if folder:
            path = Path(folder) / f"{entry['url'].rstrip('/').rsplit('/', 1)[-1]}.html"
            if path.exists():
                yield path.read_bytes(), {"source": "saved", "path": str(path)}

    def spoj_live(self, entry):
        if not self.args.spoj_live or self.spoj_live_blocked:
            return
        for data, note in self.live(entry):
            if spoj_parser.RE_DESAFIO.search(data[:20000].decode("utf-8", "replace")):
                print("    br.spoj.com answered with a Cloudflare check; using other "
                      "sources for the rest of this run", file=sys.stderr)
                self.spoj_live_blocked = True
                return
            yield data, note

    def archive(self, entry):
        """Internet Archive copies: pinned snapshot, nearest one, then others."""
        if self.args.no_archive:
            return
        url = entry["url"]
        tried = set()
        stamps = []
        if entry.get("archive_timestamp"):
            stamps.append(entry["archive_timestamp"])
        stamps.append(re.sub(r"\D", "", entry.get("collected_at", ""))[:14] or "2026")
        for stamp in stamps:
            hit = self._cached_or_fetch(f"{entry['plataforma']}/archive/{entry['_id']}@{stamp}",
                                        WAYBACK.format(ts=stamp, url=url), "archive")
            if hit and hit[1].get("status") == 200:
                real = RE_SNAPSHOT.search(hit[1].get("final_url") or "")
                real = real.group(1) if real else stamp
                if real not in tried:
                    tried.add(real)
                    hit[1]["snapshot"] = real
                    yield hit
        # other captures from the index, nearest to the collection first; with
        # collapse=digest the index drops a capture whose content equals the
        # capture just before it
        listing = self._cached_or_fetch(
            f"{entry['plataforma']}/archive/{entry['_id']}@cdx",
            f"{CDX}?url={quote(url, safe='')}&output=json&fl=timestamp,digest"
            f"&filter=statuscode:200&collapse=digest", "archive-index")
        if not listing or listing[1].get("status") != 200 or not listing[0]:
            return
        try:
            rows = json.loads(listing[0].decode("utf-8"))[1:]
        except ValueError:
            return
        target = int(stamps[-1].ljust(14, "0"))
        for stamp, _ in sorted(rows, key=lambda r: abs(int(r[0]) - target))[:MAX_SNAPSHOTS]:
            if stamp in tried:
                continue
            tried.add(stamp)
            hit = self._cached_or_fetch(f"{entry['plataforma']}/archive/{entry['_id']}@{stamp}",
                                        WAYBACK.format(ts=stamp, url=url), "archive")
            if hit and hit[1].get("status") == 200:
                hit[1]["snapshot"] = stamp
                yield hit

    def for_entry(self, entry):
        plat = entry["plataforma"]
        if plat == "neps":
            yield from self.live(entry)
        elif plat == "obi":
            yield from self.live(entry)
            yield from self.archive(entry)
        else:
            yield from self.saved_page(entry)
            yield from self.spoj_live(entry)
            yield from self.archive(entry)


# --------------------------------------------------------------------------
# verification and assembly
# --------------------------------------------------------------------------

def differing_fields(record, expected):
    return [f for f in TEXT_FIELDS if field_sha256(f, record.get(f)) != expected[f]]


def hydrate_one(entry, meta, sources):
    """Best texts found for one exercise, with how they were obtained."""
    best = None
    for data, note in sources.for_entry(entry):
        try:
            record = PARSERS[entry["plataforma"]](data, meta, entry)
        except Exception as error:   # a page that is not the problem page
            note = {**note, "error": f"{type(error).__name__}: {error}"}
            best = best or {"status": "unavailable", "note": note}
            continue
        texts = {f: record.get(f) for f in TEXT_FIELDS}
        diff = differing_fields(texts, entry["fields_sha256"])
        if not diff:
            return {"status": "verified", "texts": texts, "note": note}
        if best is None or best["status"] == "unavailable" or len(diff) < len(best["differs"]):
            best = {"status": "changed", "texts": texts, "differs": diff, "note": note}
    return best or {"status": "unavailable", "note": None}


def assemble(meta, texts, layout, sample_ids):
    record = {k: (texts[k] if k in TEXT_FIELDS else meta[k]) for k in layout}
    if sample_ids is not None and len(sample_ids) == len(record["samples"] or []):
        for case, ident in zip(record["samples"], sample_ids):
            case["id"] = ident
    return record


EMPTY_TEXTS = {"titulo": "", "statement_md": None, "input_spec": None,
               "output_spec": None, "constraints": None, "secoes_extras": None,
               "samples": []}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--contact", help="e-mail or web page of whoever runs the tool; "
                    "it goes in the User-Agent so the platforms can reach you")
    ap.add_argument("--work", default="work", help="output folder (default: work)")
    ap.add_argument("--platforms", default="neps,obi,spoj")
    ap.add_argument("--ids", help="file with one exercise id per line")
    ap.add_argument("--limit", type=int, help="only the first N exercises of each platform")
    ap.add_argument("--delay", type=float, default=1.5,
                    help="seconds between requests to the same host (default: 1.5)")
    ap.add_argument("--spoj-pages", help="folder with SPOJ pages saved from a browser, "
                    "named CODE.html (for example ACIDO.html)")
    ap.add_argument("--spoj-live", action="store_true",
                    help="also try br.spoj.com itself; the tool stops at the first "
                    "Cloudflare check and never tries to pass it")
    ap.add_argument("--no-archive", action="store_true", help="do not use web.archive.org")
    ap.add_argument("--offline", action="store_true", help="use only the cache, no requests")
    ap.add_argument("--refresh", action="store_true",
                    help="download again what failed before instead of reusing the cache")
    args = ap.parse_args(argv)
    if not args.offline and not args.contact:
        ap.error("--contact is required unless --offline is given")

    work = Path(args.work)
    manifest = read_jsonl(DATA / "hydration_manifest.jsonl")
    metadata = {d["_id"]: d for d in read_jsonl(DATA / "exercises_metadata.jsonl")}
    release = read_json(DATA / "release_files.json")
    layouts = release["exercises.jsonl"]["layouts"]

    platforms = set(args.platforms.split(","))
    if "spoj" in platforms:
        try:
            import html5lib  # noqa: F401  (browser_page builds SPOJ pages with it)
        except ImportError:
            ap.error("SPOJ Brasil pages are read with html5lib, which "
                     "pip install -r requirements.txt installs")
    chosen =[e for e in manifest if e["plataforma"] in platforms]
    if args.ids:
        wanted = {line.strip() for line in open(args.ids, encoding="utf-8") if line.strip()}
        chosen = [e for e in chosen if e["_id"] in wanted]
    if args.limit:
        kept, per_platform = [], {}
        for e in chosen:
            per_platform[e["plataforma"]] = per_platform.get(e["plataforma"], 0) + 1
            if per_platform[e["plataforma"]] <= args.limit:
                kept.append(e)
        chosen = kept
    complete_run = len(chosen) == len(manifest)

    fetcher = None if args.offline else Fetcher(args.contact, args.delay)
    sources = Sources(fetcher, Cache(work / "cache"), args)
    results = {}
    started = time.monotonic()
    for n, entry in enumerate(chosen, 1):
        entry = {**entry, "collected_at": metadata[entry["_id"]]["provenance"].get("collected_at", "")}
        result = hydrate_one(entry, metadata[entry["_id"]], sources)
        results[entry["_id"]] = result
        if n % 25 == 0 or n == len(chosen) or result["status"] != "verified":
            mark = "" if result["status"] == "verified" else f"  <- {entry['_id']} {result['status']}"
            print(f"  {n}/{len(chosen)}  {time.monotonic() - started:6.0f}s  "
                  f"requests={fetcher.requests if fetcher else 0}{mark}", flush=True)

    report = {"tool": TOOL, "finished_at": now_iso(), "complete_run": complete_run,
              "requests": fetcher.requests if fetcher else 0, "platforms": {}, "exercises": {}}
    for entry in chosen:
        r = results[entry["_id"]]
        counts = report["platforms"].setdefault(entry["plataforma"], {})
        counts[r["status"]] = counts.get(r["status"], 0) + 1
        if r["status"] != "verified" or (r.get("note") or {}).get("source") != "live":
            report["exercises"][entry["_id"]] = {
                "status": r["status"], "differs": r.get("differs"),
                "source": (r.get("note") or {}).get("source"),
                "snapshot": (r.get("note") or {}).get("snapshot"),
                "error": (r.get("note") or {}).get("error")}

    if complete_run:
        out = work / DATASET_DIR
        out.mkdir(parents=True, exist_ok=True)
        newline = release["exercises.jsonl"]["newline"]
        lines_ok = 0
        with open(out / "exercises.jsonl", "w", encoding="utf-8", newline="") as f:
            for entry in manifest:
                r = results[entry["_id"]]
                texts = r.get("texts") or EMPTY_TEXTS
                record = assemble(metadata[entry["_id"]], texts, layouts[entry["layout"]],
                                  entry.get("sample_ids"))
                line = record_line(record)
                lines_ok += sha256_bytes(line.encode("utf-8")) == entry["line_sha256"]
                f.write(line + newline)
        for name in ("taxonomy.jsonl", "label_runs.jsonl.gz"):
            shutil.copyfile(DATA / name, out / name)
        report["identical_records"] = lines_ok
        report["files"] = {name: {"sha256": sha256_file(out / name),
                                  "expected": release[name]["sha256"]}
                           for name in ("exercises.jsonl", "taxonomy.jsonl", "label_runs.jsonl.gz")}
        for item in report["files"].values():
            item["identical"] = item["sha256"] == item["expected"]

    work.mkdir(parents=True, exist_ok=True)
    (work / "hydration_report.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")

    print("\nResult by platform:")
    for plat, counts in sorted(report["platforms"].items()):
        print(f"  {plat:5s} " + ", ".join(f"{k} {v}" for k, v in sorted(counts.items())))
    if complete_run:
        f = report["files"]["exercises.jsonl"]
        print(f"\n{report['identical_records']} of {len(manifest)} records are identical to the "
              f"article's. exercises.jsonl is {'IDENTICAL' if f['identical'] else 'DIFFERENT'} "
              f"(SHA-256 {f['sha256'][:16]}...).")
        print(f"Dataset written to {work / DATASET_DIR}")
    else:
        print("\nPartial run (--platforms, --ids or --limit): the cache and the report were "
              "updated, but the dataset file is written only by a run over all exercises.")
    print(f"Report: {work / 'hydration_report.json'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
