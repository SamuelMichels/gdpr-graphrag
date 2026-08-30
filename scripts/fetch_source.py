"""
Download the official GDPR text from EUR-Lex.

The TXT/XML endpoint for CELEX 32016R0679 returns a Cellar metadata notice
(URIs, EuroVoc concepts, procedural events) and contains none of the legal
text. TXT/HTML is the usable source, and it carries semantic element ids
(art_6, rct_47, cpt_V) that the parser relies on.

Run:  python scripts/fetch_source.py
"""

from __future__ import annotations

import sys

import httpx

from gdpr_graphrag.settings import DATA_RAW, SOURCE_HTML, SOURCE_URL

MIN_EXPECTED_BYTES = 500_000


def main() -> int:
    DATA_RAW.mkdir(parents=True, exist_ok=True)

    print(f"GET {SOURCE_URL}")
    with httpx.Client(follow_redirects=True, timeout=90) as client:
        response = client.get(SOURCE_URL, headers={"User-Agent": "gdpr-graphrag/0.1"})
    response.raise_for_status()

    body = response.text
    if len(body) < MIN_EXPECTED_BYTES:
        print(
            f"Refusing to save: got {len(body):,} bytes, expected at least "
            f"{MIN_EXPECTED_BYTES:,}. EUR-Lex may have returned an error page.",
            file=sys.stderr,
        )
        return 1

    for marker in ('id="art_99"', 'id="rct_173"'):
        if marker not in body:
            print(f"Refusing to save: expected marker {marker} not found.", file=sys.stderr)
            return 1

    SOURCE_HTML.write_text(body, encoding="utf-8")
    print(f"Saved {len(body):,} bytes to {SOURCE_HTML}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
