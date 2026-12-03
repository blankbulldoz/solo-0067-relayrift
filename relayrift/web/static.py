from pathlib import Path
import re

from ..errors import Missing

ROOT = Path(__file__).resolve().parents[2] / "site"
TYPES = {"html": "text/html", "js": "text/javascript", "css": "text/css"}


def asset(path):
    if path == "/":
        path = "/index.html"
    if not re.fullmatch(r"/[a-z][a-z-]*(?:\.(?:html|js|css))", path):
        raise Missing("页面资源不存在")
    file = ROOT / path[1:]
    if not file.is_file():
        raise Missing("页面资源不存在")
    return file.read_bytes(), TYPES[file.suffix[1:]]
