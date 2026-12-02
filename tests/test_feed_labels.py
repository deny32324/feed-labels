import csv
from pathlib import Path

import pytest

from feed_labels.cli import apply_labels, main
from feed_labels.feed import FeedError, parse_price, read_delimited, read_feed, read_xml
from feed_labels.rules import Condition, RulesError, load_rules, parse_ini_rules, parse_json_rules

EXAMPLES = Path(__file__).resolve().parent.parent / "examples"


@pytest.mark.parametrize("raw, expected", [
    ("19.99 USD", 19.99),
    ("19,99 UAH", 19.99),
    ("1 299,00 UAH", 1299.0),
    ("2 899,00 UAH", 2899.0),
    ("USD 1,299.00", 1299.0),
    ("1.299,50 EUR", 1299.5),
    ("1,299 USD", 1299.0),
    ("20", 20.0),
    ("free", None),
    ("", None),
])
def test_parse_price(raw, expected):
    assert parse_price(raw) == expected


def test_read_xml_google_namespace():
    products = read_feed(EXAMPLES / "products.xml")
    assert len(products) == 5
    first = products[0]
    assert first["id"] == "SKU-001"
    assert first["product_type"] == "Shoes > Running"
    assert first["price"] == "129.99 USD"


def test_xml_with_doctype_or_entity_is_refused():
    evil = b"""<?xml version="1.0"?>
<!DOCTYPE lolz [<!ENTITY lol "lol">]>
<rss xmlns:g="http://base.google.com/ns/1.0"><channel><item><g:id>&lol;</g:id></item></channel></rss>"""
    with pytest.raises(FeedError, match="DOCTYPE"):
        read_xml(evil)


def test_read_delimited_detects_tsv_and_normalizes_headers():
    text = "ID\tTitle\tg:Product Type\nA1\tRed shoe\tShoes\n\n"
    products = read_delimited(text)
    assert products == [{"id": "A1", "title": "Red shoe", "product_type": "Shoes"}]


def test_feed_without_id_is_rejected(tmp_path):
    f = tmp_path / "feed.csv"
    f.write_text("title,price\nShoe,10 USD\n", encoding="utf-8")
    with pytest.raises(FeedError, match="id"):
        read_feed(f)


def test_conditions_text_and_numeric():
    p = {"title": "Nike Air Running Shoe", "price": "19,99 UAH", "availability": "In Stock"}
    assert Condition.parse("title contains running").matches(p)
    assert not Condition.parse("title not_contains nike").matches(p)
    assert Condition.parse("price<20").matches(p)
    assert not Condition.parse("price >= 20").matches(p)
    assert Condition.parse("availability equals in_stock").matches(p)
    assert Condition.parse("availability in out_of_stock, in stock").matches(p)
    assert Condition.parse(r"title regex \bair\b").matches(p)
    assert Condition.parse("title starts_with 'nike'").matches(p)
    assert not Condition.parse("brand equals Nike").matches(p)  # missing field


def test_numeric_condition_on_missing_price_does_not_match():
    assert not Condition.parse("price < 20").matches({"id": "1"})


def test_invalid_conditions_raise():
    with pytest.raises(RulesError):
        Condition.parse("title resembles shoes")
    with pytest.raises(RulesError):
        Condition.parse("title regex ([unclosed")
    with pytest.raises(RulesError):
        Condition.parse("price < cheap")


def test_first_match_wins_and_default():
    labels = parse_ini_rules("""
[custom_label_1]
default = mid
a = price < 50 -> cheap
b = price < 20 -> very_cheap
""")
    rows, stats = apply_labels(
        [{"id": "1", "price": "10 USD"}, {"id": "2", "price": "80 USD"}], labels)
    assert [r["custom_label_1"] for r in rows] == ["cheap", "mid"]
    counts, defaults = stats["custom_label_1"]
    assert counts == {"cheap": 1, "mid": 1}
    assert defaults == 1


def test_json_and_ini_rules_are_equivalent():
    ini = parse_ini_rules("[custom_label_0]\ndefault = x\nr = brand equals Nike && price > 100 -> top\n")
    js = parse_json_rules('{"0": {"default": "x", "rules": '
                          '[{"value": "top", "if": ["brand equals Nike", "price > 100"]}]}}')
    product_hit = {"id": "1", "brand": "nike", "price": "150 USD"}
    product_miss = {"id": "2", "brand": "nike", "price": "50 USD"}
    for labels in (ini, js):
        assert labels[0].name == "custom_label_0"
        assert labels[0].assign(product_hit) == ("top", True)
        assert labels[0].assign(product_miss) == ("x", False)


def test_rules_validation_errors():
    with pytest.raises(RulesError, match="unknown label"):
        parse_ini_rules("[custom_label_7]\ndefault = x\n")
    with pytest.raises(RulesError, match="->"):
        parse_ini_rules("[custom_label_0]\nr = title contains x\n")
    with pytest.raises(RulesError, match="value"):
        parse_json_rules('{"custom_label_0": {"rules": [{"if": "title contains x"}]}}')


def test_cli_end_to_end_xml(tmp_path, capsys):
    out = tmp_path / "supp.csv"
    code = main([str(EXAMPLES / "products.xml"), "-r", str(EXAMPLES / "rules.ini"), "-o", str(out)])
    assert code == 0
    with out.open(newline="", encoding="utf-8") as fh:
        rows = list(csv.DictReader(fh))
    assert list(rows[0].keys()) == ["id", "custom_label_0", "custom_label_1",
                                    "custom_label_2", "custom_label_3"]
    by_id = {r["id"]: r for r in rows}
    assert by_id["SKU-001"]["custom_label_0"] == "shoes"
    assert by_id["SKU-001"]["custom_label_1"] == "premium"
    assert by_id["SKU-002"]["custom_label_1"] == "budget"
    assert by_id["SKU-003"]["custom_label_2"] == "out_of_stock"
    assert by_id["SKU-005"]["custom_label_2"] == "preorder"
    stdout = capsys.readouterr().out
    assert "Products: 5" in stdout
    assert "fell to default" in stdout


def test_cli_csv_with_uah_prices_and_json_rules(tmp_path):
    out = tmp_path / "supp.tsv"
    code = main([str(EXAMPLES / "products.csv"), "-r", str(EXAMPLES / "rules.json"),
                 "-o", str(out), "--tsv"])
    assert code == 0
    lines = out.read_text(encoding="utf-8").splitlines()
    assert lines[0] == "id\tcustom_label_0\tcustom_label_1\tcustom_label_4"
    assert lines[1].startswith("UA-1\tshoes\tpremium")


def test_cli_max_default_and_errors(tmp_path, capsys):
    rules = tmp_path / "r.ini"
    rules.write_text("[custom_label_0]\ndefault = none\nr = title contains zzz -> z\n", encoding="utf-8")
    out = tmp_path / "o.csv"
    assert main([str(EXAMPLES / "products.xml"), "-r", str(rules), "-o", str(out),
                 "--max-default", "50"]) == 3
    assert main([str(tmp_path / "missing.xml"), "-r", str(rules), "-o", str(out)]) == 2
    assert "error" in capsys.readouterr().err


def test_load_rules_detects_format(tmp_path):
    f = tmp_path / "rules.txt"
    f.write_text('{"custom_label_2": {"default": "d"}}', encoding="utf-8")
    labels = load_rules(f)
    assert labels[0].name == "custom_label_2" and labels[0].default == "d"
