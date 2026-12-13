"""OSYR benchmark: the saved conversations of a run folder (OUT/LABEL/runs/NAME.json.gz, or NAME.json in folders
written before 13 Dec 2026). One place that knows both spellings.

    save_run(folder, stem, data)   write FOLDER/runs/STEM.json.gz (gzip level 6)
    gzip_file(path)                compress an existing run file in place (used when a writer is handed a finished .json)
    run_path(folder, stem)         the existing file of that conversation, .json.gz or .json (None if there is none)
    open_run(path)                 a text file object of either kind
    load_run(path)                 json.load of either kind
    iter_runs(folder)              sorted (stem, path) of every conversation in FOLDER/runs
    run_glob(pattern)              glob.glob that also finds the .gz of a "*.json" pattern
    stem_of(path)                  the file name without .json / .json.gz
"""
import glob
import gzip
import json
import os

LEVEL = 6


def stem_of(path):
    name = os.path.basename(path)
    for ext in (".json.gz", ".json"):
        if name.endswith(ext):
            return name[:-len(ext)]
    return name


def open_run(path, mode="rt"):
    if path.endswith(".gz"):
        return gzip.open(path, mode, encoding="utf-8")
    return open(path, mode, encoding="utf-8")


def load_run(path):
    if path is None:      # (run_path found no file)
        raise FileNotFoundError("no saved conversation")
    with open_run(path) as f:
        return json.load(f)


def run_path(folder, stem):
    """FOLDER/runs/STEM.json.gz or FOLDER/runs/STEM.json, whichever exists (the .gz first); None when neither."""
    base = os.path.join(folder, "runs", stem)
    for ext in (".json.gz", ".json"):
        if os.path.exists(base + ext):
            return base + ext
    return None


def save_run(folder, stem, data):
    """Write one conversation as FOLDER/runs/STEM.json.gz; returns the path."""
    path = os.path.join(folder, "runs", stem + ".json.gz")
    with gzip.open(path, "wt", encoding="utf-8", compresslevel=LEVEL) as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
    return path


def gzip_file(path):
    """Compress a finished NAME.json into NAME.json.gz and remove the original; returns the new path."""
    new = path + ".gz"
    with open(path, "rb") as src, gzip.open(new, "wb", compresslevel=LEVEL) as dst:
        while True:
            chunk = src.read(1 << 20)
            if not chunk:
                break
            dst.write(chunk)
    os.remove(path)
    return new


def run_glob(pattern):
    """glob.glob(PATTERN) plus the .gz files of it, when PATTERN ends in .json (a file of both spellings counts once)."""
    found = set(glob.glob(pattern))
    if pattern.endswith(".json"):
        found |= set(glob.glob(pattern + ".gz"))
    return sorted(found)


def iter_runs(folder):
    """Sorted (stem, path) of every conversation in FOLDER/runs; the .json.gz wins when both exist."""
    d = os.path.join(folder, "runs")
    seen = {}
    try:
        names = sorted(os.listdir(d))
    except OSError:
        return []
    for name in names:
        if name.endswith(".json.gz") or name.endswith(".json"):
            stem = stem_of(name)
            if stem not in seen or name.endswith(".gz"):
                seen[stem] = os.path.join(d, name)
    return sorted(seen.items())
