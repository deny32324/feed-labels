# feed-labels

Assign Google Merchant Center `custom_label_0` … `custom_label_4` to the products in a feed
using simple, readable rules, and write a **supplemental feed** you can upload to Merchant Center.

- Input feed: CSV, TSV or Google Shopping XML (RSS 2.0 / Atom with the `g:` namespace)
- Rules: INI or JSON (no YAML, no dependencies)
- Output: CSV/TSV with `id` plus the labels you defined, and a coverage summary
- Pure Python 3.10+, standard library only

Typical uses: split products into price bands for Performance Max asset groups, flag
out-of-stock or preorder items, separate hero brands or categories for bidding.

## Install

```bash
pip install git+https://github.com/deny32324/feed-labels
```

## Rules file

Each label has an ordered list of rules. Rules are tried top to bottom and the **first match wins**.
Products that match no rule get the label's `default` value.

### INI

```ini
# any_name = condition [&& condition ...] -> value

[custom_label_0]
default = other
shoes   = product_type regex ^(shoes|взуття) -> shoes
apparel = product_type contains clothing -> apparel

[custom_label_1]
default = mid
budget  = price < 20 -> budget
premium = price >= 100 -> premium

[custom_label_2]
default = in_stock
oos     = availability equals out_of_stock -> out_of_stock
pre     = availability in preorder, backorder -> preorder

[custom_label_3]
default = no_brand_push
nike    = brand equals Nike && title contains running -> nike_running
```

### JSON

```json
{
  "custom_label_1": {
    "default": "mid",
    "rules": [
      {"value": "budget", "if": "price < 20"},
      {"value": "premium", "if": ["price >= 100", "availability equals in_stock"]}
    ]
  }
}
```

In JSON, `if` can be a single condition or a list; every condition in a list must match.
Label keys can be `custom_label_0` … `custom_label_4` or just `"0"` … `"4"`.

### Conditions

A condition is `field operator value`. Field names are any column or XML element in the feed
(`title`, `description`, `product_type`, `brand`, `price`, `sale_price`, `availability`,
`google_product_category`, ...). The `g:` prefix is optional and header case does not matter.

| Operator | Meaning |
| --- | --- |
| `contains`, `not_contains` | substring, case-insensitive |
| `equals`, `not_equals` | whole value, case-insensitive; `in stock` equals `in_stock` |
| `starts_with`, `ends_with` | prefix / suffix, case-insensitive |
| `in` | value is one of a comma-separated list |
| `regex` | Python regular expression, case-insensitive search |
| `<`, `<=`, `>`, `>=`, `=`, `!=` | numeric comparison (`price<20` works too) |

Prices are parsed from values like `19.99 USD`, `19,99 UAH`, `1 299,00 UAH`, `USD 1,299.00`
and `1.299,50 EUR`. A product with a missing or unparseable price never matches a numeric rule.
Values may be wrapped in quotes to keep leading or trailing spaces.

## Usage

```bash
feed-labels products.xml --rules rules.ini -o supplemental.csv
feed-labels products.tsv --rules rules.json -o supplemental.tsv --tsv
feed-labels products.csv -r rules.ini -o -          # CSV to stdout, summary to stderr
feed-labels products.xml -r rules.ini --max-default 30   # exit 3 if >30% hit a default
```

Exit codes: `0` success, `2` invalid feed or rules, `3` `--max-default` limit exceeded
(handy in CI or scheduled jobs).

Upload the output in Merchant Center under **Data sources → Supplemental sources**
and link it to your primary feed. Only the label columns are sent, so nothing else is overwritten.

## Example output

```text
$ feed-labels examples/products.xml -r examples/rules.ini -o supplemental.csv
Products: 5

custom_label_0:
  other         2   40.0%
  shoes         2   40.0%
  apparel       1   20.0%
  -> fell to default: 2 (40.0%)

custom_label_1:
  mid           3   60.0%
  budget        1   20.0%
  premium       1   20.0%
  -> fell to default: 3 (60.0%)
...

Wrote 5 rows to supplemental.csv
```

`supplemental.csv`:

```csv
id,custom_label_0,custom_label_1,custom_label_2,custom_label_3
SKU-001,shoes,premium,in_stock,nike_running
SKU-002,other,budget,in_stock,no_brand_push
SKU-003,apparel,mid,out_of_stock,no_brand_push
SKU-004,other,mid,in_stock,no_brand_push
SKU-005,shoes,mid,preorder,nike_running
```

## Safety

XML feeds are parsed with `xml.etree.ElementTree`, and any feed containing a `DOCTYPE` or
`ENTITY` declaration is refused, which blocks entity-expansion and external-entity attacks.
Google Shopping feeds never need either.

## Contributing

Issues and pull requests are welcome.

```bash
git clone https://github.com/deny32324/feed-labels
cd feed-labels
python -m venv .venv && . .venv/bin/activate
pip install -e . pytest
pytest -q
```

Please keep the tool dependency-free, add a test for every behaviour change, and keep
the code small and readable. CI runs the tests on Python 3.10, 3.12 and 3.13.

## License

MIT. See [LICENSE](LICENSE).
