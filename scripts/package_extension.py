from __future__ import annotations

import json
import re
import shutil
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LOCAL = re.compile(r"https?://(127\.0\.0\.1|localhost)(:\d+)?")


def point_at(site, out):
    verdict = out / "verdict.js"
    text = verdict.read_text(encoding="utf-8")
    text = text.replace("http://127.0.0.1:3000", site).replace("http://127.0.0.1:8000", site)
    verdict.write_text(text, encoding="utf-8", newline="\n")
    path = out / "manifest.json"
    manifest = json.loads(path.read_text(encoding="utf-8"))
    hosts = [host for host in manifest["host_permissions"] if not LOCAL.match(host)]
    manifest["host_permissions"] = [f"{site}/*", *hosts]
    for script in manifest["content_scripts"]:
        if any(LOCAL.match(match) for match in script["matches"]):
            script["matches"] = [f"{site}/*"]
    policy = manifest["content_security_policy"]
    policy["extension_pages"] = LOCAL.sub(site, policy["extension_pages"])
    path.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8", newline="\n")
    return manifest["version"]


def main():
    if len(sys.argv) != 2 or not re.fullmatch(r"[a-z0-9.-]+\.[a-z]{2,}", sys.argv[1]):
        sys.exit("Usage: python scripts/package_extension.py example.com")
    out = ROOT / "build" / "extension"
    shutil.rmtree(out, ignore_errors=True)
    shutil.copytree(ROOT / "extension", out)
    version = point_at(f"https://{sys.argv[1]}", out)
    archive = ROOT / "build" / f"odlin-extension-{version}.zip"
    with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as zipped:
        for path in sorted(out.rglob("*")):
            zipped.write(path, path.relative_to(out).as_posix())
    print(archive)


if __name__ == "__main__":
    main()
