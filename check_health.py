#!/usr/bin/env python3
"""Health-check po scrape: porovná počty reštaurácií s predchádzajúcou verziou (git HEAD).

- FAIL (exit 1): počet reštaurácií v meste klesol o >30 % alebo na 0.
- WARN: počet reštaurácií s menu na dnes/ďalej klesol o >40 % (môže byť aj víkend/obdobie).
Výstup ide do GITHUB_STEP_SUMMARY (ak beží v Actions).
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DATA = ROOT / "data"
TODAY = date.today().isoformat()


def _counts(obj: dict) -> tuple[int, int]:
    rests = obj.get("restaurants") or []
    with_menu = 0
    for r in rests:
        for iso, day in (r.get("days") or {}).items():
            if iso < TODAY:
                continue
            dishes = [d for g in (day.get("groups") or []) for d in (g.get("dishes") or [])]
            if any((d.get("name") or "").strip() for d in dishes):
                with_menu += 1
                break
    return len(rests), with_menu


def _previous(key: str) -> tuple[int, int] | None:
    try:
        raw = subprocess.check_output(
            ["git", "show", f"HEAD:data/menus-{key}.json"],
            cwd=str(ROOT), stderr=subprocess.DEVNULL,
        )
        return _counts(json.loads(raw.decode("utf-8")))
    except Exception:
        return None


def main() -> int:
    rows, warnings, failures = [], [], []
    for path in sorted(DATA.glob("menus-*.json")):
        key = path.stem[len("menus-"):]
        if key == "menus":  # legacy menus.json
            continue
        try:
            cur = json.loads(path.read_text(encoding="utf-8"))
        except Exception as exc:  # noqa: BLE001
            failures.append(f"{key}: neplatný JSON ({exc})")
            continue
        total, with_menu = _counts(cur)
        prev = _previous(key)
        ptotal, pmenu = prev if prev else (None, None)
        status = "ok"
        if prev:
            if total == 0 or (ptotal and total < ptotal * 0.70):
                status = "FAIL"
                failures.append(f"{key}: reštaurácie {ptotal} → {total} (>30 % pokles)")
            elif pmenu and with_menu < pmenu * 0.60:
                status = "WARN"
                warnings.append(f"{key}: s menu {pmenu} → {with_menu} (>40 % pokles)")
        rows.append((key, total, ptotal, with_menu, pmenu, status))

    lines = ["| Mesto | Reštaurácie | Predtým | S menu dnes+ | Predtým | Stav |",
             "|---|---:|---:|---:|---:|---|"]
    for key, total, ptotal, wm, pm, st in rows:
        lines.append(f"| {key} | {total} | {ptotal if ptotal is not None else '–'} | {wm} | {pm if pm is not None else '–'} | {st} |")
    report = "\n".join(lines)
    print(report)
    for w in warnings:
        print(f"::warning::{w}")
    for f in failures:
        print(f"::error::{f}")
    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary:
        with open(summary, "a", encoding="utf-8") as fh:
            fh.write("### Kontrola dát (health-check)\n\n" + report + "\n\n")
            if failures:
                fh.write("**Zlyhania:**\n" + "\n".join(f"- {x}" for x in failures) + "\n")
            if warnings:
                fh.write("**Upozornenia:**\n" + "\n".join(f"- {x}" for x in warnings) + "\n")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
