#!/usr/bin/env python3
"""LuxOS - souhrn srovnani distribuci: median z mericich behu run1..run3 (run0 = zahrivaci, nepocita se).
    scripts/bench-distros/summarize.py VYSLEDKY_DIR [nazev=slozka ...]
Vypise tabulku (Markdown) a results.json. Pamet = MemTotal - MemAvailable; system na disku = obsazeno na /
bez swapfile + /boot a EFI."""
import json
import re
import statistics
import sys
from pathlib import Path


def load(path):
    text = path.read_text().strip()
    # prvni mereni Mintu vypsalo CPU s desetinnou carkou (jazyk systemu) - opraveno v measure-guest.sh
    text = re.sub(r'"cpu_idle_busy_pct": (\d+),(\d+)', r'"cpu_idle_busy_pct": \1.\2', text)
    return json.loads(text)


def main():
    base = Path(sys.argv[1])
    systems = [a.split("=", 1) for a in sys.argv[2:]] or [[d.name, d.name] for d in sorted(base.iterdir()) if d.is_dir()]
    rows, out = [], {}
    for name, folder in systems:
        runs = [load(p) for p in sorted((base / folder).glob("run[1-9].json")) if p.stat().st_size]
        runs = [r for r in runs if "error" not in r]
        if not runs:
            continue
        med = lambda k: statistics.median(r.get(k, 0) for r in runs)   # noqa: E731
        system_disk = med("root_used") - med("swapfile") + med("boot_used")
        res = {"os": runs[0]["os"], "kernel": runs[0]["kernel"], "fs": runs[0]["fs"], "runs": len(runs),
               "ram_mib": round(med("mem_used") / 2**20), "desktop_s": round(med("desktop_s"), 1),
               "disk_gib": round(system_disk / 2**30, 2), "cpu_idle_pct": round(med("cpu_idle_busy_pct"), 2),
               "processes": round(med("processes")), "swapfile_gib": round(med("swapfile") / 2**30, 2)}
        out[name] = res
        rows.append(res | {"name": name})
    (base / "results.json").write_text(json.dumps(out, indent=2, ensure_ascii=False) + "\n")
    print("| System | RAM po startu | Plocha od zapnuti | System na disku | CPU v klidu | Procesy |")
    print("|---|---|---|---|---|---|")
    for r in rows:
        print(f"| {r['name']} ({r['kernel']}, {r['fs']}) | {r['ram_mib']} MiB | {r['desktop_s']} s | "
              f"{r['disk_gib']} GiB | {r['cpu_idle_pct']} % | {r['processes']} |")


if __name__ == "__main__":
    main()
