"""Resolución determinista de versión de build para cache busting en GitHub Pages."""

from __future__ import annotations

import os
import re
import subprocess
from datetime import datetime, timezone
from pathlib import Path

from eje_global import ROOT

_VALID_VERSION_RE = re.compile(r"^[A-Za-z0-9._-]{1,32}$")


def resolve_build_version(root: Path = ROOT) -> str:
    """Devuelve identificador corto de build: BUILD_VERSION > git short SHA > fecha UTC."""
    env_ver = (os.environ.get("BUILD_VERSION") or "").strip()
    if env_ver and _VALID_VERSION_RE.match(env_ver):
        return env_ver
    try:
        sha = subprocess.check_output(
            ["git", "rev-parse", "--short=8", "HEAD"],
            cwd=str(root),
            stderr=subprocess.DEVNULL,
            text=True,
        ).strip()
        if sha and _VALID_VERSION_RE.match(sha):
            return sha
    except (OSError, subprocess.SubprocessError):
        pass
    return datetime.now(timezone.utc).strftime("%Y%m%d")


def versioned_href(href: str, build_version: str) -> str:
    """Adjunta ?v=<build_version> a enlaces internos sin alterar fragmentos (#anchor)."""
    if not href or not build_version:
        return href
    base, sep, fragment = href.partition("#")
    joiner = "&" if "?" in base else "?"
    updated = f"{base}{joiner}v={build_version}"
    return f"{updated}#{fragment}" if sep else updated
