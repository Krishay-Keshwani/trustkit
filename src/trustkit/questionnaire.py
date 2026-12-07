"""Fill security questionnaires (XLSX/CSV) from the answer bank. Deterministic, no LLM, never invents.

Each question is answered only when it matches a backed entry (passing control or approved policy) above a
threshold; otherwise the answer cell reads `NEEDS HUMAN: <best lead>`. Every answered row carries citations.
"""
from __future__ import annotations

import csv
import re
from pathlib import Path

from .answerbank import Bank, citation_text

NEW_COLS = ("Confidence", "Citations", "Review")
_FORMULA = ("=", "+", "-", "@", "\t", "\r")


def safe_text(s: str) -> str:
    """Neutralise spreadsheet formula injection: text from kb/policies must never execute in Excel."""
    return "'" + s if s.startswith(_FORMULA) else s


def col_index(header: list[str], spec: str, *, create: bool = False) -> int:
    """0-based column from a header name or a column letter. With create=True an unknown name is appended."""
    names = [str(h).strip().lower() if h is not None else "" for h in header]
    if spec.strip().lower() in names:
        return names.index(spec.strip().lower())
    if re.fullmatch(r"[A-Za-z]{1,3}", spec.strip()):
        n = 0
        for ch in spec.strip().upper():
            n = n * 26 + ord(ch) - 64
        return n - 1
    if create:
        return len(header)
    raise ValueError(f"column {spec!r} not found; headers are: {', '.join(h for h in header if h)}")


def _answer_row(bank: Bank, question: str, threshold: float) -> dict:
    r = bank.answer(question, threshold)
    if r["outcome"] == "answered" and not any(r["citations"].values()):      # belt and braces: never uncited
        r = bank._needs_human("answer had no citations", r["lead"], [])
    return r


def _review(r: dict) -> str:
    if r["outcome"] == "needs_human":
        return "NEEDS HUMAN"
    if r["outcome"] == "attributed":
        return "REVIEW: quoted from a published source; no passing control or approved policy backs it"
    return ""


def fill_rows(rows: list[list], bank: Bank, *, question_col: str, answer_col: str, threshold: float,
              header_row: int = 1, overwrite: bool = False) -> tuple[list[list], list[dict]]:
    """Pure function over a grid of cell values (list of rows). Returns (new grid, per-question results)."""
    if len(rows) < header_row:
        raise ValueError("sheet has no header row")
    grid = [list(r) for r in rows]
    header = grid[header_row - 1]
    qi = col_index(header, question_col)
    ai = col_index(header, answer_col, create=True)
    base = max(len(header), ai + 1)
    extra = {}
    for k, name in enumerate(NEW_COLS):
        existing = [str(h).strip().lower() if h is not None else "" for h in header]
        extra[name] = existing.index(name.lower()) if name.lower() in existing else base + k
    width = max(extra.values()) + 1
    for r in grid:
        r.extend([None] * (width - len(r)))
    for name, idx in extra.items():
        header[idx] = name
    if header[ai] in (None, ""):
        header[ai] = answer_col if not re.fullmatch(r"[A-Za-z]{1,3}", answer_col.strip()) else "Answer"
    results = []
    for n, row in enumerate(grid[header_row:], start=header_row + 1):
        q = row[qi]
        if q is None or not str(q).strip():
            continue
        if row[ai] not in (None, "") and not overwrite:
            results.append({"row": n, "question": str(q), "outcome": "kept", "confidence": None, "citations": ""})
            continue
        r = _answer_row(bank, str(q), threshold)
        cit = citation_text(r["citations"])
        row[ai] = safe_text(r["answer"])
        row[extra["Confidence"]] = r["confidence"]
        row[extra["Citations"]] = safe_text(cit) if cit else ""
        row[extra["Review"]] = _review(r)
        results.append({"row": n, "question": str(q), "outcome": r["outcome"], "confidence": r["confidence"],
                        "citations": cit, "entries": r["entries"]})
    return grid, results


def summarize(results: list[dict]) -> dict:
    out = {"questions": len(results)}
    for k in ("answered", "attributed", "needs_human", "kept"):
        out[k] = sum(1 for r in results if r["outcome"] == k)
    return out


def fill_file(src: Path, out: Path, bank: Bank, *, question_col: str, answer_col: str, sheet: str | None = None,
              threshold: float, header_row: int = 1, overwrite: bool = False) -> list[dict]:
    src, out = Path(src), Path(out)
    suffix = src.suffix.lower()
    if suffix == ".csv":
        if out.suffix.lower() != ".csv":
            raise ValueError("a CSV input must be written to a .csv output")
        with src.open(newline="", encoding="utf-8-sig") as fh:
            rows = [list(r) for r in csv.reader(fh)]
        grid, results = fill_rows(rows, bank, question_col=question_col, answer_col=answer_col, threshold=threshold,
                                  header_row=header_row, overwrite=overwrite)
        with out.open("w", newline="", encoding="utf-8") as fh:
            csv.writer(fh).writerows([["" if v is None else v for v in r] for r in grid])
        return results
    if suffix in (".xlsx", ".xlsm"):
        if out.suffix.lower() != ".xlsx":
            raise ValueError("an XLSX input must be written to a .xlsx output")
        from openpyxl import load_workbook

        wb = load_workbook(src)
        if sheet is not None and sheet not in wb.sheetnames:
            raise ValueError(f"sheet {sheet!r} not found; sheets are: {', '.join(wb.sheetnames)}")
        ws = wb[sheet] if sheet else wb.active
        if ws is None:
            raise ValueError("workbook has no sheets")
        rows = [[c.value for c in r] for r in ws.iter_rows()]
        grid, results = fill_rows(rows, bank, question_col=question_col, answer_col=answer_col, threshold=threshold,
                                  header_row=header_row, overwrite=overwrite)
        for r_i, row in enumerate(grid, start=1):
            for c_i, v in enumerate(row, start=1):
                cell = ws.cell(row=r_i, column=c_i)
                if v != cell.value:
                    cell.value = v
                    if isinstance(v, str):
                        cell.data_type = "s"           # never a formula
        wb.save(out)
        return results
    raise ValueError("input must be .xlsx or .csv")
