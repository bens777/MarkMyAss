"""``?v=<content hash>`` on every local CSS and JS address of a page.

Browsers keep static files for a while. Without a version, a page from a new
release could run with the scripts and styles of the previous one. The hash
changes only when the file does, so unchanged files stay cached.
"""

from __future__ import annotations

import hashlib
import re
from pathlib import Path

STATIC_DIR = Path(__file__).parent / "static"

_ASSET = re.compile(r'(?<=\s)(src|href)="static/([^"?#]+\.(?:css|js))"')


def version_assets(html: str, static_dir: Path | None = None) -> str:
    """Called while pages are rendered, i.e. once at startup.

    A page naming a missing file raises instead of being served broken.
    """

    root = static_dir or STATIC_DIR

    def versioned(match: re.Match[str]) -> str:
        attribute, name = match.groups()
        digest = hashlib.sha256((root / name).read_bytes()).hexdigest()[:12]
        return f'{attribute}="static/{name}?v={digest}"'

    return _ASSET.sub(versioned, html)
