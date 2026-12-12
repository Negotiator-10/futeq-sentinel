"""Validated loader for `config/monitors.yaml`: the data-quality monitors' thresholds (#029),
and the circular watcher's two settings (#031 item 5).

They are project choices, not regulation, so they are not in `rules.yaml` (#029 item 1) and
carry no `verified` date. They carry the decision that set them and the measurement behind it.

The loader checks the file against a fixed schema rather than walking whatever is there,
because the monitors read these names directly: a missing or misspelt key must fail at load,
not at the first day that needs it. It also refuses an operator that differs from the one the
decision set (">=" for ">" would alert on exactly 12 points), a float where an exact ratio
belongs, and thresholds that contradict each other.

Typical use::

    cfg = load_monitor_config()
    if cfg.compare("futeq_jump.normal_pts", abs(points)):   # strictly above 12
        ...
    low = cfg.value("reset_mwpl.band_low")                   # Fraction(2, 3)
"""
from __future__ import annotations

import datetime as dt
import operator as _operator
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from fractions import Fraction
from pathlib import Path
from typing import Any, Iterator, Mapping

import yaml

__all__ = [
    "MonitorThreshold",
    "MonitorConfig",
    "MonitorConfigError",
    "load_monitor_config",
    "DEFAULT_MONITOR_CONFIG_PATH",
]

DEFAULT_MONITOR_CONFIG_PATH = Path(__file__).resolve().parents[2] / "config" / "monitors.yaml"


class MonitorConfigError(Exception):
    """`config/monitors.yaml` is missing, malformed, or contradicts #029."""


_OPERATORS: Mapping[str, Any] = {
    ">": _operator.gt,
    ">=": _operator.ge,
    "<": _operator.lt,
    "<=": _operator.le,
    "==": _operator.eq,
}

#: path -> (kind, operator, unit, the decision that set it). The operator is part of the
#: decision, so the file must state the same one; None means the value is used inside a formula
#: or is not a threshold at all (a date).
_SCHEMA: Mapping[str, tuple[str, str | None, str, str]] = {
    "futeq_jump.normal_pts": ("decimal", ">", "utilisation_points", "#029 item 2"),
    "futeq_jump.expiry_pts": ("decimal", ">", "utilisation_points", "#029 item 2"),
    "split.min_mwpl_ratio": ("decimal", ">=", "ratio", "#029 item 2"),
    "split.oi_ratio_tolerance": ("decimal", "<=", "fraction_of_mwpl_ratio", "#029 item 2"),
    "spike_revert.move_back_pts": ("decimal", ">", "utilisation_points", "#029 item 3"),
    "row_count.notice_drop_rows": ("int", ">", "rows", "#029 item 4"),
    "row_count.refuse_drop_rows": ("int", ">", "rows", "#029 item 4"),
    "reset_mwpl.band_low": ("fraction", None, "ratio", "#029 item 5"),
    "reset_mwpl.band_high": ("fraction", None, "ratio", "#029 item 5"),
    "reset_mwpl.rounding_shares": ("int", None, "shares", "#029 item 5"),
    "mwpl_other_days.alert_stocks": ("int", ">=", "stocks", "#029 item 6"),
    "fo_list.expiry_vanish_alert_stocks": ("int", ">", "stocks", "#029 item 7"),
    "fo_list.zero_sessions_before_exit": ("int", ">=", "sessions", "#029 item 7"),
    # The circular watcher (#031 item 5 and its addendum). tracked_from is set by hand to the
    # session the first check covers, and is null until then.
    "circulars.warn_after_sessions": ("int", ">=", "sessions", "#031 item 5"),
    "circulars.tracked_from": ("date_or_null", None, "session", "#031 item 5"),
    # The evening alert (#033 items 9 and 11).
    "alerts.connect_timeout_s": ("int", None, "seconds", "#033 item 11"),
    "alerts.read_timeout_s": ("int", None, "seconds", "#033 item 11"),
    "alerts.max_message_chars": ("int", None, "characters", "#033 item 9"),
}

_REQUIRED_KEYS = frozenset({"value", "operator", "unit", "decision", "evidence"})
_ALLOWED_KEYS = _REQUIRED_KEYS | {"note"}


@dataclass(frozen=True)
class MonitorThreshold:
    """One monitor threshold, with the decision and the evidence behind it."""

    path: str
    value: Decimal | Fraction | int | dt.date | None
    operator: str | None
    unit: str
    decision: str
    evidence: str
    note: str = ""

    def compare(self, observed: Decimal | Fraction | int) -> bool:
        """True when `observed` stands in the relation `operator` to `value`.

        Refuses a float: the monitors work in Decimal, and a float utilisation point has already
        lost the exact figure that decides a boundary.
        """
        if self.operator is None:
            raise MonitorConfigError(
                f"{self.path}: no operator declared; the monitor uses this value inside a "
                f"formula, so read .value and write the comparison explicitly."
            )
        if isinstance(observed, float) or isinstance(observed, bool):
            raise TypeError(
                f"{self.path}: compare() takes a Decimal, Fraction or int, not "
                f"{type(observed).__name__} ({observed!r})."
            )
        return bool(_OPERATORS[self.operator](observed, self.value))


class MonitorConfig:
    """The loaded thresholds, addressed by dotted path."""

    def __init__(self, thresholds: Mapping[str, MonitorThreshold], path: Path) -> None:
        self._thresholds = dict(thresholds)
        self.path = path

    def get(self, dotted_path: str) -> MonitorThreshold:
        return self._thresholds[dotted_path]

    def value(self, dotted_path: str) -> Decimal | Fraction | int:
        return self.get(dotted_path).value

    def compare(self, dotted_path: str, observed: Decimal | Fraction | int) -> bool:
        return self.get(dotted_path).compare(observed)

    def __iter__(self) -> Iterator[str]:
        return iter(sorted(self._thresholds))

    def __len__(self) -> int:
        return len(self._thresholds)

    def __contains__(self, dotted_path: object) -> bool:
        return dotted_path in self._thresholds

    def __repr__(self) -> str:
        return f"<MonitorConfig {len(self)} thresholds from {self.path.name}>"


def load_monitor_config(path: str | Path | None = None) -> MonitorConfig:
    """Read `config/monitors.yaml`, or the file a test points at, against the fixed schema."""
    path = Path(DEFAULT_MONITOR_CONFIG_PATH if path is None else path)
    if not path.exists():
        raise MonitorConfigError(
            f"{path}: no monitor config. The data-quality thresholds are declared there "
            f"(#029 item 1); without it no monitor can run."
        )
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise MonitorConfigError(f"{path}: expected a mapping of sections, found {type(raw).__name__}")

    sections = {p.split(".")[0] for p in _SCHEMA}
    unknown_sections = sorted(set(raw) - sections)
    if unknown_sections:
        raise MonitorConfigError(f"{path}: unknown section(s) {unknown_sections}. "
                                 f"Expected exactly {sorted(sections)}.")

    found: dict[str, Any] = {}
    for section, body in raw.items():
        if not isinstance(body, dict):
            raise MonitorConfigError(f"{path}: section {section} is not a mapping")
        for name, node in body.items():
            found[f"{section}.{name}"] = node
    unknown = sorted(set(found) - set(_SCHEMA))
    missing = sorted(set(_SCHEMA) - set(found))
    if unknown or missing:
        raise MonitorConfigError(
            f"{path}: thresholds must be exactly those #029 decided "
            f"(missing {missing}, unexpected {unknown}). A misspelt name would leave the "
            f"monitor without its threshold."
        )

    thresholds = {p: _build(p, found[p], path) for p in _SCHEMA}
    _check_agreement(thresholds, path)
    return MonitorConfig(thresholds, path)


def _build(dotted: str, node: Any, path: Path) -> MonitorThreshold:
    kind, operator, unit, ref = _SCHEMA[dotted]
    if not isinstance(node, dict):
        raise MonitorConfigError(f"{path}: {dotted} is not a mapping")
    keys = set(node)
    if keys - _ALLOWED_KEYS:
        raise MonitorConfigError(
            f"{path}: {dotted}: unknown key(s) {sorted(keys - _ALLOWED_KEYS)}. "
            f"Allowed: {sorted(_ALLOWED_KEYS)}.")
    if _REQUIRED_KEYS - keys:
        raise MonitorConfigError(f"{path}: {dotted}: missing {sorted(_REQUIRED_KEYS - keys)}")

    if node["operator"] != operator:
        raise MonitorConfigError(
            f"{path}: {dotted}: operator {node['operator']!r}, but {ref} sets "
            f"{operator!r}. The direction of a boundary is part of the decision; change "
            f"DECISIONS.md and the schema together, not the file alone.")
    if node["unit"] != unit:
        raise MonitorConfigError(f"{path}: {dotted}: unit {node['unit']!r}, expected {unit!r}")

    decision = node["decision"]
    if not isinstance(decision, str) or not decision.startswith(ref):
        raise MonitorConfigError(
            f"{path}: {dotted}: decision must cite \"{ref}\", got {decision!r}")
    evidence = node["evidence"]
    if not isinstance(evidence, str) or not evidence.strip():
        raise MonitorConfigError(f"{path}: {dotted}: no evidence. Say what measurement set it.")
    note = node.get("note") or ""
    if not isinstance(note, str):
        raise MonitorConfigError(f"{path}: {dotted}: note must be a string")

    return MonitorThreshold(path=dotted, value=_value(kind, node["value"], dotted, path),
                            operator=operator, unit=unit, decision=decision,
                            evidence=" ".join(evidence.split()), note=note)


def _value(kind: str, v: Any, dotted: str, path: Path) -> Decimal | Fraction | int | dt.date | None:
    if kind == "date_or_null":
        # A YAML date, unquoted. A quoted one is a string, and a datetime is not a session.
        if v is None or type(v) is dt.date:
            return v
        raise MonitorConfigError(
            f"{path}: {dotted}: {v!r} ({type(v).__name__}) is not a date. Write it unquoted, "
            f"as 2026-11-18, or null.")
    if kind == "int":
        if type(v) is not int:
            raise MonitorConfigError(
                f"{path}: {dotted}: {v!r} ({type(v).__name__}) is not a whole number.")
        return v
    if kind == "fraction":
        if isinstance(v, (float, bool)) or not isinstance(v, (int, str)):
            raise MonitorConfigError(
                f"{path}: {dotted}: {v!r} is not exact. Write the ratio as a quoted fraction, "
                f"such as \"2/3\": a decimal such as 0.6667 is not two-thirds (#029 item 5).")
        try:
            return Fraction(v)
        except (ValueError, ZeroDivisionError) as exc:
            raise MonitorConfigError(f"{path}: {dotted}: {v!r} is not a fraction") from exc
    # decimal: a YAML int or float, or a numeric string; str() keeps a float as written.
    if isinstance(v, bool) or not isinstance(v, (int, float, str)):
        raise MonitorConfigError(f"{path}: {dotted}: {v!r} is not a number")
    try:
        d = Decimal(str(v).strip())
    except InvalidOperation as exc:
        raise MonitorConfigError(f"{path}: {dotted}: {v!r} is not a number") from exc
    if not d.is_finite():
        raise MonitorConfigError(f"{path}: {dotted}: {v!r} is not a finite number")
    return d


def _check_agreement(t: Mapping[str, MonitorThreshold], path: Path) -> None:
    def v(p):
        return t[p].value

    problems = []
    if v("row_count.refuse_drop_rows") <= v("row_count.notice_drop_rows"):
        problems.append("row_count.refuse_drop_rows must be above notice_drop_rows")
    if not v("reset_mwpl.band_low") < 1 < v("reset_mwpl.band_high"):
        problems.append("reset_mwpl band must straddle 1 (band_low < 1 < band_high)")
    if not Fraction(v("split.min_mwpl_ratio")) > v("reset_mwpl.band_high"):
        problems.append("split.min_mwpl_ratio must sit above reset_mwpl.band_high, or the split "
                        "rule could exempt a reset stock (#029 item 2)")
    if v("futeq_jump.expiry_pts") < v("futeq_jump.normal_pts"):
        problems.append("futeq_jump.expiry_pts must not be below normal_pts")
    if not 0 < v("split.oi_ratio_tolerance") < 1:
        problems.append("split.oi_ratio_tolerance must lie strictly between 0 and 1")
    if v("reset_mwpl.rounding_shares") < 0:
        problems.append("reset_mwpl.rounding_shares must not be negative")
    if v("circulars.warn_after_sessions") < 1:
        problems.append("circulars.warn_after_sessions must be at least 1: zero would warn on "
                        "every day, a current one included (#031 item 5)")
    for key in ("alerts.connect_timeout_s", "alerts.read_timeout_s"):
        if v(key) < 1:
            problems.append(f"{key} must be at least 1 second")
    if not 200 <= v("alerts.max_message_chars") <= 4096:
        problems.append("alerts.max_message_chars must be from 200 (room for the header and "
                        "the cut line) to 4096 (Telegram's limit)")
    if problems:
        raise MonitorConfigError(f"{path}: " + "; ".join(problems))
