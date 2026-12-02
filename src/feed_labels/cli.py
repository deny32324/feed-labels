"""Command-line interface: feed-labels FEED --rules RULES [-o OUT]."""

from __future__ import annotations

import argparse
import csv
import sys
from collections import Counter
from pathlib import Path

from . import __version__
from .feed import FeedError, read_feed
from .rules import Label, RulesError, load_rules


def apply_labels(products: list[dict[str, str]], labels: list[Label]):
    """Return (rows, stats). stats[label] = (Counter of values, default count)."""
    rows = []
    stats = {lb.name: [Counter(), 0] for lb in labels}
    for product in products:
        row = {"id": product["id"]}
        for lb in labels:
            value, matched = lb.assign(product)
            row[lb.name] = value
            stats[lb.name][0][value] += 1
            if not matched:
                stats[lb.name][1] += 1
        rows.append(row)
    return rows, stats


def write_supplemental(rows, labels: list[Label], out, delimiter: str = ",") -> None:
    fields = ["id"] + [lb.name for lb in labels]
    writer = csv.DictWriter(out, fieldnames=fields, delimiter=delimiter, lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)


def format_summary(stats, total: int) -> str:
    lines = [f"Products: {total}"]
    for name, (counts, defaults) in stats.items():
        lines.append("")
        lines.append(f"{name}:")
        width = max((len(v or "(empty)") for v in counts), default=0)
        for value, n in sorted(counts.items(), key=lambda kv: (-kv[1], kv[0])):
            pct = 100.0 * n / total if total else 0.0
            lines.append(f"  {(value or '(empty)'):<{width}}  {n:>6}  {pct:5.1f}%")
        pct = 100.0 * defaults / total if total else 0.0
        lines.append(f"  -> fell to default: {defaults} ({pct:.1f}%)")
    return "\n".join(lines)


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="feed-labels",
        description="Assign Google Merchant Center custom_label_0..4 by rules "
        "and write a supplemental feed.",
    )
    p.add_argument("feed", help="product feed: CSV, TSV or Google Shopping XML")
    p.add_argument("-r", "--rules", required=True, help="rules file (.json or .ini)")
    p.add_argument("-o", "--output", default="supplemental_feed.csv",
                   help="output path, or '-' for stdout (default: supplemental_feed.csv)")
    p.add_argument("--tsv", action="store_true", help="write tab-separated output")
    p.add_argument("--max-default", type=float, metavar="PCT",
                   help="exit with code 3 if any label sends more than PCT%% of products to default")
    p.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        labels = load_rules(args.rules)
        products = read_feed(args.feed)
    except (FeedError, RulesError, OSError, UnicodeDecodeError) as exc:
        print(f"feed-labels: error: {exc}", file=sys.stderr)
        return 2

    rows, stats = apply_labels(products, labels)
    delimiter = "\t" if args.tsv else ","
    if args.output == "-":
        write_supplemental(rows, labels, sys.stdout, delimiter)
        print(format_summary(stats, len(products)), file=sys.stderr)
    else:
        with open(args.output, "w", newline="", encoding="utf-8") as fh:
            write_supplemental(rows, labels, fh, delimiter)
        print(format_summary(stats, len(products)))
        print(f"\nWrote {len(rows)} rows to {Path(args.output)}")

    if args.max_default is not None and products:
        worst = max(d / len(products) * 100 for _, d in stats.values())
        if worst > args.max_default:
            print(f"feed-labels: {worst:.1f}% fell to default (limit {args.max_default}%)",
                  file=sys.stderr)
            return 3
    return 0


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
