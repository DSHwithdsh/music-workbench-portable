"""Export a reviewed, offline subset of the two *actual* releases for Python 3.9+.

Only equal top-level implementations may leave the tree. The exporter never imports
a desktop app, starts a service, reads settings, or consults the current branch's src/.
The result is a library for tests and for optional native Linux Python, not an HAP dependency.
"""
import argparse
import ast
import hashlib
import json
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "harmonyos/tests"))
from reference_rules import RELEASES  # noqa: E402

# Each module is kept separate, in particular the two distinct normalized() functions.
PARTS = {
    "music_core": (
        "import json, re, unicodedata\nfrom pathlib import Path\nfrom urllib.parse import parse_qs, urlsplit",
        "parse_links download_item normalized find_library_duplicates ERROR_LINE parse_download_line failed_download_urls",
    ),
    "music_matching": (
        "import re, unicodedata\nimport xml.etree.ElementTree as ET\nfrom difflib import SequenceMatcher",
        "normalized similarity candidate_score ranked apple_ttml is_synced lyric_text",
    ),
    "music_catalog": (
        "import re\nfrom urllib.parse import parse_qs, urlsplit, urlunsplit",
        "extract_apple_music_url query_variants format_artwork_url _numeric _extract_adam_id _extract_artist "
        "_extract_collection_id_from_url _song_album_id _section_items _album _song parse_ssr_search "
        "_itunes_rows _item_key item_url",
    ),
    "music_library": ("", "quality_badge group_by_album filter_tracks"),
    "nd_manage": ("", "short named tracks modifiable"),
}
CASES = ("test_progress_quality_errors_and_failed_only",
         "test_duplicate_identity_album_completeness_and_normalization",
         "test_engine_stream_group_and_track_event_types")


def origin(name, module):
    rev, folder = RELEASES[name]
    if module.startswith("nd_"):
        folder = Path(folder).parent / "extensions/navidrome"
    return f"{rev}:{folder}/{module}.py"


def read(target):
    return subprocess.check_output(["git", "show", target], cwd=ROOT).decode("utf-8-sig")


def symbols(src, test=False):
    entries = {}
    for node in ast.parse(src).body:
        if isinstance(node, ast.FunctionDef):
            entries[node.name] = node
        elif isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
            entries[node.targets[0].id] = node
        elif test and isinstance(node, ast.ClassDef) and node.name == "QueueTests":
            entries.update({method.name: method for method in node.body if isinstance(method, ast.FunctionDef)})
    return entries


def same(a, b):
    return ast.dump(a, include_attributes=False) == ast.dump(b, include_attributes=False)


def extract(module, names, evidence, test=False):
    targets = [origin(platform, module) for platform in RELEASES]
    sources = [read(t) for t in targets]
    left, right = [symbols(src, test) for src in sources]
    funcs = [name for name in left if isinstance(left[name], ast.FunctionDef)]
    common = sum(1 for k in funcs if k in right and same(left[k], right[k]))
    selected = []
    lines = {}
    for name in names:
        a, b = left[name], right[name]
        if not same(a, b):
            raise ValueError(f"Platform divergence: {module}.{name}. Review before adding a rule.")
        lines[name] = [f"{n.lineno}-{n.end_lineno}" for n in (a, b)]
        start, end = a.lineno - 1, a.end_lineno
        # Preserve the original function bodies, including comments and whitespace.
        selected.append("\n".join(sources[0].splitlines()[start:end]))
    evidence[module] = dict(paths=targets, selected_lines=lines, same_functions=common,
                            functions=[len(funcs), sum(isinstance(n, ast.FunctionDef) for n in right.values())])
    return "\n\n\n".join(selected)


def generate(output):
    output = output.resolve()
    if output == ROOT or ROOT in output.parents:
        raise ValueError("Use a fresh output directory outside the checkout")
    evidence = {}
    generated = {}
    for module, (imports, items) in PARTS.items():
        names = items.split()
        raw = extract(module, names, evidence)
        header = "# Generated from matching MusicWorkbench v0.4.1 implementations. See origins.json.\n"
        text = f"{header}{imports}\n\n\n{raw}\n"
        found = symbols(text)
        if set(found) != set(names):
            raise ValueError(module)
        generated[f"mwb_rules/{module}.py"] = text
    generated["mwb_rules/__init__.py"] = '"""Offline release rules. No downloader or credentials."""\n'
    tests = extract("test_v030_workflows", CASES, evidence, test=True)
    generated["test_queue.py"] = (
        "import unittest, json\nfrom mwb_rules import music_core as core\n"
        'ALBUM = "https://music.apple.com/us/album/id/123"\n'
        'ONE, TWO = ALBUM + "?i=41", ALBUM + "?i=42"\n\n'
        "class QueueTests(unittest.TestCase):\n" + tests + "\n"
    )
    generated["verify.py"] = (ROOT / "harmonyos/tests/portable_checks.py").read_text(encoding="utf-8")
    for path, text in generated.items():
        compile(text, path, "exec")
    manifest = dict(order=list(RELEASES), modules=evidence,
                    sha256={p: hashlib.sha256(s.encode()).hexdigest() for p, s in generated.items()})
    generated["origins.json"] = json.dumps(manifest, indent=2, ensure_ascii=False) + "\n"
    output.mkdir(parents=True, exist_ok=False)
    for file, content in generated.items():
        path = output / file
        path.parent.mkdir(exist_ok=True)
        path.write_bytes(content.encode("utf-8"))
    for name, module in evidence.items():
        print(name, "equal", module["same_functions"], "selected symbols", len(module["selected_lines"]))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    generate(parser.parse_args().output)
