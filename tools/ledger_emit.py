"""Print every dpkg, pip and npm package in the running image as JSON (stdlib only).

Run inside the image:  docker run --rm -i IMAGE python - < tools/ledger_emit.py > packages-image.json
Compare with assets/packages.json using tools/ledger_check.py (acceptance check A of Agents FM 07).
"""
import importlib.metadata as m
import json
import os
import subprocess

LOCK = "/app/strudel-harness/package-lock.json"


def dpkg():
    out = subprocess.run(["dpkg-query", "-W", "-f", "${Package}\t${Version}\t${Status}\n"], check=True, capture_output=True, text=True).stdout
    rows = []
    for line in out.splitlines():
        name, ver, status = line.split("\t")
        if status.endswith("installed"):
            rows.append({"name": name, "version": ver, "copyright_file": os.path.exists(f"/usr/share/doc/{name}/copyright")})
    return rows


def pip():
    rows = []
    for d in m.distributions():
        md = d.metadata
        lic = (md.get("License-Expression") or "").strip()
        if not lic:
            lic = "; ".join(c.split("::")[-1].strip() for c in md.get_all("Classifier") or [] if c.startswith("License ::"))
        if not lic:
            first = (md.get("License") or "").strip().splitlines()
            lic = first[0][:80] if first else ""
        rows.append({"name": md["Name"], "version": d.version, "license": lic or "UNKNOWN"})
    return rows


def npm():
    lock = json.load(open(LOCK))
    return [{"name": k.rsplit("node_modules/", 1)[-1], "version": v.get("version", ""), "license": v.get("license") or "UNKNOWN"}
            for k, v in lock["packages"].items() if k]


if __name__ == "__main__":
    key = lambda r: r["name"].lower()
    print(json.dumps({"dpkg": sorted(dpkg(), key=key), "pip": sorted(pip(), key=key), "npm": sorted(npm(), key=key)}, indent=1))
