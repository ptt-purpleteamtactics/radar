#!/usr/bin/env python3
"""Assemble the Pages site and the downloadable RADAR app using the same HTML."""
from __future__ import annotations

import argparse
import base64
import hashlib
import datetime
import html
import io
import json
from pathlib import Path
import re
import urllib.parse
import zipfile

import update_radar as radar

ROOT = Path(__file__).resolve().parent
PUBLISH_MARKER = "<!-- RADAR_PUBLISH_META -->"
OVERRIDE_MARKER = '<script id="radar-focus-choices" type="application/json">{}</script>'
FOCUS_LABELS = {"AI", "Cloud", "Defense", "DFIR", "ICS", "Leadership", "Offense", "OSINT"}


def apply_focus_choices(template: str, root: Path) -> str:
    """Apply optional owner choices to both outputs. No data file runs as code."""
    path = root / "focus-overrides.json"
    if not path.exists():
        return template
    if path.is_symlink() or not path.is_file() or path.stat().st_size > 65536:
        raise ValueError("Use a regular focus-overrides.json under 64 KB.")
    choices = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(choices, dict) or template.count(OVERRIDE_MARKER) != 1:
        raise ValueError("Check the focus selection file and the source index.html.")
    for code, tags in choices.items():
        if not (re.fullmatch(r"[A-Z]{2,8}[0-9]{3,4}[A-Z]?", code) and
                isinstance(tags, list) and tags and
                all(isinstance(tag, str) and tag in FOCUS_LABELS for tag in tags) and
                len(set(tags)) == len(tags)):
            raise ValueError(f"Check the course code and focus labels for {code!r}.")
    return template.replace(OVERRIDE_MARKER, OVERRIDE_MARKER.replace("{}", json.dumps(choices, sort_keys=True)))


def verify_script_policy(text: str) -> None:
    """Fail before deploying if edits would block either inline script."""
    policies = re.findall(r'<meta http-equiv="Content-Security-Policy" content="([^"]+)"', text)
    scripts = re.findall(r"<script>(.*?)</script>", text, re.S)
    if len(policies) != 1 or len(scripts) != 2:
        raise ValueError("Expected one RADAR security policy and two inline scripts.")
    directives = [part.strip().split() for part in policies[0].split(";") if part.strip()]
    allowed = [d[1:] for d in directives if d[0] == "script-src"]
    pins = ["'sha256-" + base64.b64encode(hashlib.sha256(js.encode()).digest()).decode() + "'"
            for js in scripts]
    if allowed != [pins + ["https://unpkg.com/leaflet@1.9.4/dist/leaflet.js"]]:
        raise ValueError("Review inline script changes and refresh the two script-src hashes in index.html. Expected " + " ".join(pins))


def timestamp(data: dict) -> datetime.datetime:
    instant = datetime.datetime.fromisoformat(data["updated_iso"].replace("Z", "+00:00"))
    if instant.tzinfo is None:
        raise ValueError("The snapshot time must include a UTC offset.")
    return instant


def latest_html(root: Path, url: str) -> tuple[bytes, dict]:
    """Use the newest validated snapshot. Never rewrite the repository template."""
    template = (root / "index.html").read_text(encoding="utf-8")
    _, embedded, _ = radar._embedded_block(template)
    radar._check_coverage(embedded, embedded)
    chosen = embedded
    sidecar = root / "sans_events_data.json"
    if sidecar.exists():
        extra = json.loads(sidecar.read_text(encoding="utf-8"))
        if timestamp(extra) > timestamp(embedded):
            chosen = extra
        elif timestamp(extra) == timestamp(embedded) and extra != embedded:
            raise ValueError("Two snapshots have the same timestamp and different contents.")
    if template.count(PUBLISH_MARKER) != 1:
        raise ValueError("Use the source index.html as the template.")
    meta = '<meta name="radar-package" content="RADAR.zip" />'
    if url:
        parts = urllib.parse.urlsplit(url)
        if (parts.scheme != "https" or not parts.hostname or parts.username or
                parts.password or parts.query or parts.fragment or
                any(c.isspace() or c in "\\<>\"'" for c in url)):
            raise ValueError("Use a public HTTPS site URL without credentials, a query or a fragment.")
        home = html.escape(url.rstrip("/") + "/", quote=True)
        meta += f'\n<meta name="radar-home" content="{home}" />'
    template = apply_focus_choices(template, root)
    page = radar._render_html(template.replace(PUBLISH_MARKER, meta), chosen)
    if radar._embedded_block(page.decode("utf-8"))[1] != chosen:
        raise ValueError("The page does not contain the validated snapshot.")
    start = page[:4096]
    if (radar._snapshot_marker(chosen).encode("ascii") not in start or
            not re.search(rb'<meta name="radar-version" content="v[0-9]+\.[0-9]+\.[0-9]+"', start)):
        raise ValueError("Keep the RADAR version and event marker in the first 4096 bytes.")
    verify_script_policy(page.decode("utf-8"))
    return page, chosen


def build(root: Path, url: str = "") -> None:
    page, data = latest_html(root, url)
    # Stage only these files. Never upload the repo, test artifacts, backups or tokens.
    content = {"index.html": page}
    for name in ("update_radar.py", "README.txt", "VERSION_LOG.md"):
        content[name] = (root / name).read_bytes()
    version = re.search(rb'<meta name="radar-version" content="(v[\d.]+)"', page)
    if not version or b'RADAR ' + version[1] not in content["update_radar.py"]:
        raise ValueError("The RADAR app and updater versions disagree.")
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for name, binary in content.items():
            info = zipfile.ZipInfo(name)
            info.date_time = timestamp(data).astimezone(datetime.timezone.utc).timetuple()[:6]
            info.external_attr = 0o100644 << 16
            archive.writestr(info, binary, compress_type=zipfile.ZIP_DEFLATED, compresslevel=9)
    with zipfile.ZipFile(buf) as archive:
        if archive.testzip() is not None or archive.read("index.html") != page:
            raise ValueError("The ZIP does not match the browser version.")
    dest = root / "_site"
    if dest.is_symlink():
        raise ValueError("Use a normal _site directory.")
    dest.mkdir(exist_ok=True)
    outputs = {"index.html": page, "RADAR.zip": buf.getvalue()}
    for name in ("radar-48.png", "apple-touch-icon.png"):
        icon = root / name
        if icon.is_symlink() or not icon.is_file():
            raise ValueError(f"Missing icon {name}. Upload both PNGs beside build_site.py.")
        outputs[name] = icon.read_bytes()
    outputs["SHA256SUMS.txt"] = "".join(
        hashlib.sha256(outputs[name]).hexdigest() + "  " + name + "\n"
        for name in ("RADAR.zip", "index.html", "radar-48.png", "apple-touch-icon.png")
    ).encode("ascii")
    if any(p.name not in outputs or p.is_symlink() or not p.is_file() for p in dest.iterdir()):
        raise ValueError("Unexpected files in _site. Move them out before publishing.")
    for name, payload in outputs.items():
        (dest / name).write_bytes(payload)
    print("Prepared _site/ with " + ", ".join(outputs))
    print(f"{version[1].decode()} · {data['updated_iso']} · "
          f"{len(data['events'])} events · {data['stats']['total_offerings']} offerings")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", default="", help="Public HTTPS address for the Latest online link")
    build(ROOT, parser.parse_args().base_url)
