"""Read product feeds (CSV/TSV or Google Shopping XML) into plain dicts."""

from __future__ import annotations

import csv
import io
import re
import xml.etree.ElementTree as ET
from pathlib import Path


class FeedError(ValueError):
    """Raised when a feed cannot be read safely or is malformed."""


_UNSAFE_XML = re.compile(rb"<!\s*(DOCTYPE|ENTITY)", re.IGNORECASE)


def normalize_field(name: str) -> str:
    """'g:Product Type' -> 'product_type'."""
    name = name.strip().lstrip("﻿").lower()
    if name.startswith("g:"):
        name = name[2:]
    return re.sub(r"[\s\-]+", "_", name)


def parse_price(value: str | None) -> float | None:
    """Parse prices like '19.99 USD', '19,99 UAH', '1 299,00 UAH', 'USD 1,299.00'."""
    if not value:
        return None
    m = re.search(r"\d[\d\s  .,']*", str(value))
    if not m:
        return None
    num = re.sub(r"[\s  ']", "", m.group(0)).rstrip(".,")
    if "," in num and "." in num:
        dec = "," if num.rfind(",") > num.rfind(".") else "."
        num = num.replace("." if dec == "," else ",", "").replace(dec, ".")
    elif num.count(",") == 1:
        whole, frac = num.split(",")
        num = whole + frac if len(frac) == 3 and whole != "0" else whole + "." + frac
    elif num.count(",") > 1:
        num = num.replace(",", "")
    elif num.count(".") > 1:
        num = num.replace(".", "")
    try:
        return float(num)
    except ValueError:
        return None


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def read_xml(data: bytes) -> list[dict[str, str]]:
    """Parse an RSS 2.0 / Atom Google Shopping feed. DOCTYPE and entities are refused."""
    if _UNSAFE_XML.search(data):
        raise FeedError("XML feed contains a DOCTYPE or ENTITY declaration; refusing to parse")
    try:
        root = ET.fromstring(data)
    except ET.ParseError as exc:
        raise FeedError(f"invalid XML: {exc}") from exc
    items = [el for el in root.iter() if _local(el.tag) in ("item", "entry")]
    products = []
    for item in items:
        product: dict[str, str] = {}
        for child in item:
            key = normalize_field(_local(child.tag))
            text = "".join(child.itertext()).strip()
            if key and key not in product:
                product[key] = text
        products.append(product)
    return products


def read_delimited(text: str, delimiter: str | None = None) -> list[dict[str, str]]:
    """Parse CSV or TSV text. The delimiter is guessed from the header when not given."""
    text = text.lstrip("﻿")
    if delimiter is None:
        header = text.split("\n", 1)[0]
        delimiter = max(("\t", ",", ";", "|"), key=header.count)
    reader = csv.reader(io.StringIO(text), delimiter=delimiter)
    try:
        header = [normalize_field(h) for h in next(reader)]
    except StopIteration:
        return []
    products = []
    for row in reader:
        if not any(cell.strip() for cell in row):
            continue
        products.append({k: v.strip() for k, v in zip(header, row) if k})
    return products


def read_feed(path: str | Path) -> list[dict[str, str]]:
    """Read a feed file, detecting XML vs. delimited text from its content."""
    data = Path(path).read_bytes()
    if data.lstrip(b"\xef\xbb\xbf \t\r\n").startswith(b"<"):
        products = read_xml(data)
    else:
        suffix = Path(path).suffix.lower()
        delimiter = "\t" if suffix in (".tsv", ".tab") else None
        products = read_delimited(data.decode("utf-8-sig"), delimiter)
    missing = sum(1 for p in products if not p.get("id"))
    if missing:
        raise FeedError(f"{missing} product(s) have no 'id' field")
    return products
