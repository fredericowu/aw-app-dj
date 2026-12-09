"""Check that every package in the image has a ledger row (acceptance check A of Agents FM 07).

    python3 tools/ledger_check.py packages-image.json assets/packages.json

Fails when the image holds a package (dpkg by name; pip and npm by name and version) that assets/packages.json does not list, when the ledger
lists one the image does not hold, or when any licence is UNKNOWN or a dpkg package has no copyright file.
dpkg packages come from the Ubuntu 24.04 archive and are covered by the rule in assets/ledger.json
(package_rules.dpkg); their licence is the package's own /usr/share/doc/<pkg>/copyright.
"""
import json
import sys


def main(image_path: str, ledger_path: str) -> int:
    image, ledger = json.load(open(image_path)), json.load(open(ledger_path))
    bad = []
    for kind in ("dpkg", "pip", "npm"):
        # dpkg versions float with the Ubuntu archive between builds (the exact set is in apt-versions.txt and the
        # release record), so dpkg is matched by name; pip and npm are pinned and matched by name and version.
        k = (lambda r: (r["name"], "")) if kind == "dpkg" else (lambda r: (r["name"], r["version"]))
        have = {k(r): r for r in image[kind]}
        want = {k(r): r for r in ledger[kind]}
        bad += [f"{kind}: in image, not in ledger: {n} {v}" for n, v in sorted(have.keys() - want.keys())]
        bad += [f"{kind}: in ledger, not in image: {n} {v}" for n, v in sorted(want.keys() - have.keys())]
        for (n, v), r in have.items():
            if kind == "dpkg" and not r["copyright_file"]:
                bad.append(f"dpkg: {n} has no /usr/share/doc/{n}/copyright")
            if kind != "dpkg" and r["license"] == "UNKNOWN":
                bad.append(f"{kind}: {n} {v} has no licence metadata")
    for b in bad:
        print(b)
    print("ledger check:", "FAILED" if bad else "ok", {k: len(image[k]) for k in ("dpkg", "pip", "npm")})
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main(*sys.argv[1:3]))
