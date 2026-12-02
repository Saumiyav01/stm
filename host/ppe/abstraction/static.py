"""Static equivalence classes of sites (proposal 3.3 applied before any run): two sites are
equivalent when they share the class, the drop flag and the cleanup of their function."""
from __future__ import annotations

from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass

from ppe.campaign.cleanup import CleanupMap, type_key
from ppe.scanner.inventory import SiteRec

StaticKey = tuple[str, bool, tuple[str, ...]]


def static_key(s: SiteRec, cm: CleanupMap) -> StaticKey:
    c = cm.by_name.get(s.func)
    return (s.cls, s.in_drop, c.drops if c else ())


@dataclass(frozen=True)
class StaticReport:
    sites: int
    classes: int
    by_class: dict[str, tuple[int, int]]  # site class -> (sites, static classes)

    @property
    def reduction(self) -> float:
        return 1 - self.classes / self.sites if self.sites else 0.0


def static_report(sites: Iterable[SiteRec], cm: CleanupMap) -> StaticReport:
    ss = list(sites)
    keys = {s: static_key(s, cm) for s in ss}
    per: dict[str, set[StaticKey]] = {}
    for s, k in keys.items():
        per.setdefault(s.cls, set()).add(k)
    n: Counter[str] = Counter(s.cls for s in ss)
    return StaticReport(len(ss), len(set(keys.values())),
                        {c: (n[c], len(per[c])) for c in sorted(per)})


__all__ = ["StaticKey", "StaticReport", "static_key", "static_report", "type_key"]
