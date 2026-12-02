"""Rules: load from JSON or INI, evaluate against products."""

from __future__ import annotations

import configparser
import json
import operator
import re
from dataclasses import dataclass, field
from pathlib import Path

from .feed import normalize_field, parse_price

LABEL_NAMES = [f"custom_label_{i}" for i in range(5)]

_NUMERIC_OPS = {
    "<": operator.lt, "<=": operator.le, ">": operator.gt,
    ">=": operator.ge, "==": operator.eq, "=": operator.eq, "!=": operator.ne,
}
_TEXT_OPS = ("contains", "not_contains", "equals", "not_equals", "starts_with",
             "ends_with", "regex", "in")
_COND_NUMERIC = re.compile(r"^\s*([\w:]+)\s*(<=|>=|==|!=|<|>|=)\s*(.+?)\s*$")
_COND_TEXT = re.compile(rf"^\s*([\w:]+)\s+({'|'.join(_TEXT_OPS)})\s+(.+?)\s*$", re.IGNORECASE)


class RulesError(ValueError):
    """Raised for an invalid rules file."""


def _fold(text: str) -> str:
    """Case-insensitive comparison key; 'In Stock' == 'in_stock'."""
    return re.sub(r"[\s_]+", "_", text.strip().casefold())


@dataclass
class Condition:
    field: str
    op: str
    value: str
    _regex: re.Pattern | None = None
    _number: float | None = None

    @classmethod
    def parse(cls, text: str) -> "Condition":
        m = _COND_TEXT.match(text) or _COND_NUMERIC.match(text)
        if not m:
            raise RulesError(f"cannot parse condition: {text!r}")
        fld, op, value = normalize_field(m.group(1)), m.group(2).lower(), m.group(3)
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        cond = cls(fld, op, value)
        if op == "regex":
            try:
                cond._regex = re.compile(value, re.IGNORECASE)
            except re.error as exc:
                raise RulesError(f"bad regex in {text!r}: {exc}") from exc
        elif op in _NUMERIC_OPS:
            cond._number = parse_price(value)
            if cond._number is None and op not in ("=", "==", "!="):
                raise RulesError(f"{op} needs a number in {text!r}")
        return cond

    def matches(self, product: dict[str, str]) -> bool:
        raw = product.get(self.field, "") or ""
        if self.op in _NUMERIC_OPS:
            num = parse_price(raw)
            if self._number is not None and num is not None:
                return _NUMERIC_OPS[self.op](num, self._number)
            if self.op in ("=", "==", "!="):  # fall back to text equality
                return (_fold(raw) == _fold(self.value)) == (self.op != "!=")
            return False
        text, value = raw.casefold(), self.value.casefold()
        if self.op == "contains":
            return value in text
        if self.op == "not_contains":
            return value not in text
        if self.op == "equals":
            return _fold(raw) == _fold(self.value)
        if self.op == "not_equals":
            return _fold(raw) != _fold(self.value)
        if self.op == "starts_with":
            return text.startswith(value)
        if self.op == "ends_with":
            return text.endswith(value)
        if self.op == "in":
            return _fold(raw) in {_fold(v) for v in self.value.split(",")}
        return bool(self._regex and self._regex.search(raw))


@dataclass
class Rule:
    value: str
    conditions: list[Condition]

    def matches(self, product: dict[str, str]) -> bool:
        return all(c.matches(product) for c in self.conditions)


@dataclass
class Label:
    name: str
    default: str = ""
    rules: list[Rule] = field(default_factory=list)

    def assign(self, product: dict[str, str]) -> tuple[str, bool]:
        """Return (value, matched). First matching rule wins."""
        for rule in self.rules:
            if rule.matches(product):
                return rule.value, True
        return self.default, False


def _label_name(key: str) -> str:
    key = normalize_field(key)
    if key.isdigit():
        key = f"custom_label_{key}"
    if key not in LABEL_NAMES:
        raise RulesError(f"unknown label {key!r}; use custom_label_0..custom_label_4")
    return key


def _make_rule(value: str, conditions: str | list[str]) -> Rule:
    if isinstance(conditions, str):
        conditions = conditions.split("&&")
    conds = [Condition.parse(c) for c in conditions if c.strip()]
    if not conds:
        raise RulesError(f"rule for value {value!r} has no conditions")
    return Rule(str(value), conds)


def parse_json_rules(text: str) -> list[Label]:
    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        raise RulesError(f"invalid JSON: {exc}") from exc
    if not isinstance(data, dict):
        raise RulesError("JSON rules must be an object keyed by label name")
    labels = []
    for key, spec in data.items():
        if not isinstance(spec, dict):
            raise RulesError(f"{key}: expected an object with 'default' and 'rules'")
        rules = []
        for r in spec.get("rules", []):
            if "value" not in r or "if" not in r:
                raise RulesError(f"{key}: each rule needs 'value' and 'if'")
            rules.append(_make_rule(r["value"], r["if"]))
        labels.append(Label(_label_name(key), str(spec.get("default", "")), rules))
    return _sorted(labels)


def parse_ini_rules(text: str) -> list[Label]:
    cp = configparser.ConfigParser(interpolation=None, delimiters=("=",))
    cp.optionxform = str  # keep key case/order
    try:
        cp.read_string(text)
    except configparser.Error as exc:
        raise RulesError(f"invalid INI: {exc}") from exc
    labels = []
    for section in cp.sections():
        label = Label(_label_name(section))
        for key, line in cp.items(section):
            if key.lower() == "default":
                label.default = line.strip()
                continue
            if "->" not in line:
                raise RulesError(f"[{section}] {key}: expected 'condition -> value'")
            conds, value = line.rsplit("->", 1)
            label.rules.append(_make_rule(value.strip(), conds))
        labels.append(label)
    return _sorted(labels)


def _sorted(labels: list[Label]) -> list[Label]:
    if not labels:
        raise RulesError("rules file defines no labels")
    names = [lb.name for lb in labels]
    if len(set(names)) != len(names):
        raise RulesError("a label is defined more than once")
    return sorted(labels, key=lambda lb: lb.name)


def load_rules(path: str | Path) -> list[Label]:
    text = Path(path).read_text(encoding="utf-8-sig")
    if Path(path).suffix.lower() == ".json" or text.lstrip().startswith("{"):
        return parse_json_rules(text)
    return parse_ini_rules(text)
