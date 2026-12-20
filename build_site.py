#!/usr/bin/env python3
"""Assemble the Pages site and the downloadable RADAR app using the same HTML."""
from __future__ import annotations

import argparse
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
    page = radar._render_html(template.replace(PUBLISH_MARKER, meta), chosen)
    if radar._embedded_block(page.decode("utf-8"))[1] != chosen:
        raise ValueError("The page does not contain the validated snapshot.")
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
    if any(p.name not in outputs or p.is_symlink() or not p.is_file() for p in dest.iterdir()):
        raise ValueError("Unexpected files in _site. Move them out before publishing.")
    for name, payload in outputs.items():
        (dest / name).write_bytes(payload)
    print("Prepared _site/index.html and _site/RADAR.zip")
    print(f"{version[1].decode()} · {data['updated_iso']} · "
          f"{len(data['events'])} events · {data['stats']['total_offerings']} offerings")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", default="", help="Public HTTPS address for the Latest online link")
    build(ROOT, parser.parse_args().base_url)
