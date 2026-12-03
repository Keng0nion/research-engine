"""Ebook indexer bridge: book-level discovery for the Research Engine.

The engine's native providers are paper-oriented. They answer "which paper
discusses this?" well and "which editions of this book exist, with what ISBN
and what lending rights?" not at all — arXiv will happily return high-energy
physics for the query ``Fusang`` because it matches on text, not on genre.

This provider delegates book queries to the Universal Ebook Indexer, which
speaks Open Library / Internet Archive / Europeana / NDL / AnySearch and
returns edition-level records with a nine-class access classification.

Contract notes:
- Only ``search`` is implemented. The engine has no edition or lending
  concepts, so ``extra`` carries them as flat fields rather than inventing
  structure the engine cannot use.
- Access status is passed through verbatim. This provider never upgrades a
  borrow-only or purchase-only record to "open access".
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

from .base import Hit, Provider, ProviderError

DEFAULT_UEI_HOME = "/Users/luna/WorkBuddy AI/2026-12-03-11-19-12/universal-ebook-indexer"


def _uei_home() -> Path | None:
    raw = os.environ.get("UEI_HOME") or DEFAULT_UEI_HOME
    try:
        home = Path(raw).expanduser()
    except (OSError, ValueError):
        return None
    return home if (home / "uei" / "bridge.py").exists() else None


class UeiBooksProvider(Provider):
    """Book and edition discovery via the local ebook indexer bridge."""

    name = "uei_books"
    doc_types = ("book", "webpage")

    def available(self) -> str | None:
        if _uei_home() is None:
            return "disabled: UEI_HOME unset or uei/bridge.py not found"
        if not Path(sys.executable).exists():
            return "disabled: python interpreter not found"
        return None

    def search(self, query: str, limit: int = 10, timeout: float = 40.0,
               opts: dict | None = None) -> list[Hit]:
        home = _uei_home()
        if home is None:
            raise ProviderError("unavailable", "UEI_HOME unset or bridge missing")
        if "\x00" in query:
            raise ProviderError("unavailable", "query contains NUL byte")

        count = min(max(limit, 1), 25)
        cmd = [sys.executable, "-m", "uei.cli", "bridge", query, "--limit", str(count)]
        providers = (opts or {}).get("uei_providers")
        if providers:
            cmd += ["--providers", str(providers)]

        try:
            proc = subprocess.run(  # noqa: S603 - fixed argv, shell disabled
                cmd,
                cwd=str(home),
                shell=False,
                capture_output=True,
                text=True,
                timeout=max(timeout, 60.0),
            )
        except subprocess.TimeoutExpired as exc:
            raise ProviderError("timeout", "uei bridge timed out") from exc
        except OSError as exc:
            raise ProviderError("unavailable", "cannot execute uei bridge") from exc

        if proc.returncode != 0:
            detail = (proc.stderr or "").strip()[:200]
            raise ProviderError(
                "http_error", f"uei bridge exited {proc.returncode}: {detail}"
            )
        try:
            payload = json.loads(proc.stdout)
        except json.JSONDecodeError as exc:
            raise ProviderError("parse_error", "uei bridge emitted non-JSON") from exc

        return [self._to_hit(item) for item in payload.get("results", []) if item.get("url")]

    @staticmethod
    def _to_hit(item: dict) -> Hit:
        extra = dict(item.get("extra") or {})
        return Hit(
            title=item.get("title"),
            url=item.get("url"),
            snippet=item.get("snippet"),
            platform=item.get("platform") or "uei",
            published_at=item.get("published_at"),
            authors=list(item.get("authors") or []),
            doc_type=item.get("doc_type") or "book",
            extra=extra,
        )
