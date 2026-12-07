"""Calls the library service and checks every line of checks.txt: <path>|<expected body>."""
import sys
import urllib.error
import urllib.request

base = sys.argv[1]
bad = 0
for line in open("checks.txt").read().splitlines():
    path, want = line.split("|", 1)
    try:
        got = urllib.request.urlopen(base + path, timeout=10).read().decode()
    except urllib.error.HTTPError as e:
        got = f"HTTP {e.code}"
    ok = got == want
    print(("ok   " if ok else "FAIL ") + f"{path} -> {got!r} (want {want!r})")
    bad += not ok
sys.exit(1 if bad else 0)
