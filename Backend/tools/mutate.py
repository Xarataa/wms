"""Disable one guard at a time and see whether the suite notices.

A guard whose removal keeps the suite green is a rule nobody is really testing.
That is the definition of an untested rule, whatever the test names claim.

    uv run python tools/mutate.py

Every mutation is reverted from a snapshot taken before anything is touched, and
the run ends by confirming the tree is byte-identical to where it started. Do not
edit the working tree while it runs.

Current score: 43 of 45 caught. The two survivors are unreachable defence in
depth, each with a test recording why — see Docs/06-build-status.md §4.2.

**Limitation worth knowing:** this only mutates `if <condition>: raise ...`.
Modules that are mostly aggregation rather than gate-keeping — `reports` is the
example — contain none of that shape and will score perfectly while proving
nothing. Sabotage their arithmetic by hand instead; that is how two real report
bugs were found.
"""
import pathlib
import re
import subprocess
import sys

ROOT = pathlib.Path(".")
TARGETS = [
    "apps/accounts/services.py",
    "apps/accounts/views.py",
    "apps/catalog/services.py",
    "apps/catalog/views.py",
    "apps/orders/services.py",
    "apps/orders/views.py",
    "apps/picking/services.py",
    "apps/picking/views.py",
    "apps/returns/services.py",
    "apps/returns/views.py",
    "apps/notifications/services.py",
    "apps/notifications/views.py",
    "apps/common/permissions.py",
    "apps/common/errors.py",
    "apps/common/etag.py",
    "apps/integration/services.py",
    "apps/integration/views.py",
]

def mutations(path):
    """Yield (label, mutated_source) for each guard we can disable."""
    src = path.read_text(encoding="utf-8")
    lines = src.split("\n")
    for i, line in enumerate(lines):
        stripped = line.strip()
        indent = len(line) - len(line.lstrip())
        # 1. turn `if <cond>:` that guards a raise into `if False:`
        if re.match(r"^if .+:$", stripped) and i + 1 < len(lines):
            nxt = lines[i+1].strip()
            if nxt.startswith("raise ") or nxt.startswith("raise\\"):
                out = lines[:]
                out[i] = " " * indent + "if False:"
                yield (f"{path}:{i+1} disable guard `{stripped[:60]}`", "\n".join(out))
        # 1b. make a permission class always allow
        if stripped.startswith("return ") and "is_" in stripped and i > 0:
            pass
        # 2. loosen a boundary comparison
        m = re.search(r"([a-z_\.]+)\s*>\s*([a-z_\.]+)", stripped)
        if m and (i + 1 < len(lines)) and lines[i+1].strip().startswith("raise"):
            out = lines[:]
            loosened = f"{m.group(1)} > {m.group(2)} + 1000"
            out[i] = line.replace(f"{m.group(1)} > {m.group(2)}", loosened, 1)
            yield (f"{path}:{i+1} loosen bound `{stripped[:60]}`", "\n".join(out))

def run_suite():
    r = subprocess.run(
        [sys.executable, "-m", "pytest", "-x", "-q", "--no-header", "-p", "no:cacheprovider"],
        capture_output=True,
        text=True,
    )
    return r.returncode == 0

SNAPSHOT = {n: (ROOT / n).read_text(encoding="utf-8") for n in TARGETS}

survivors, total = [], 0
for name in TARGETS:
    path = ROOT / name
    original = SNAPSHOT[name]
    for label, mutated in mutations(path):
        total += 1
        path.write_text(mutated, encoding="utf-8")
        try:
            if run_suite():
                survivors.append(label)
                print("SURVIVED :", label, flush=True)
            else:
                print("caught   :", label.split(' disable ')[0].split(' loosen ')[0], flush=True)
        finally:
            path.write_text(original, encoding="utf-8")

print(f"\n=== {len(survivors)} survived out of {total} mutations ===")
for survivor in survivors:
    print("  !!", survivor)


# the working tree must be byte-identical to where we started
dirty = [n for n in TARGETS if (ROOT / n).read_text(encoding="utf-8") != SNAPSHOT[n]]
print("tree restored cleanly" if not dirty else f"!! LEFT MUTATED: {dirty}")
