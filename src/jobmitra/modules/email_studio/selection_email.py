"""Allow only the exact approved responsive stylesheet, never arbitrary email CSS."""

import re
from functools import lru_cache
from pathlib import Path


@lru_cache(maxsize=1)
def stylesheet():
    path = Path(__file__).resolve().parents[2] / "static/ats_v2/selection-email.html"
    return re.search(r"<style>([\s\S]*?)</style>", path.read_text(encoding="utf-8"))[0]


def reviewed_body(data):
    html = data.html
    if data.template_id == "selected" and stylesheet() in html:
        # The fixed, build-verified media rules contain no URLs or substitutions.
        html = html.replace(stylesheet(), "", 1)
    return html
