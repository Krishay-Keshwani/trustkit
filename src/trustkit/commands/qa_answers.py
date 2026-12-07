"""trust answers build|ask, trust questionnaire fill, trust kb add|list|search."""
from __future__ import annotations

import json
from pathlib import Path

from .. import kb
from ..answerbank import DEFAULT_THRESHOLD, Bank, build_bank, citation_text, write_bank
from ..questionnaire import fill_file, summarize
from ._util import commit, ctx, subparsers


def register(sub) -> None:
    an = subparsers(sub, "answers", "answer bank built from passing controls, approved policies and the knowledge hub")
    b = an.add_parser("build", help="write <client>/kb/answer-bank.json")
    b.add_argument("slug")
    b.set_defaults(func=cmd_build)
    a = an.add_parser("ask", help="answer one question from the bank (deterministic)")
    a.add_argument("slug")
    a.add_argument("question")
    a.add_argument("--threshold", type=float, default=DEFAULT_THRESHOLD)
    a.add_argument("--json", action="store_true")
    a.set_defaults(func=cmd_ask)

    qn = subparsers(sub, "questionnaire", "fill security questionnaires from the answer bank")
    f = qn.add_parser("fill", help="fill an XLSX/CSV questionnaire; unbacked answers become NEEDS HUMAN")
    f.add_argument("slug")
    f.add_argument("input", help=".xlsx or .csv")
    f.add_argument("--question-col", required=True, help="header name or column letter")
    f.add_argument("--answer-col", required=True, help="header name or column letter (created if a new name)")
    f.add_argument("--sheet", default=None)
    f.add_argument("--header-row", type=int, default=1)
    f.add_argument("--threshold", type=float, default=DEFAULT_THRESHOLD)
    f.add_argument("--overwrite", action="store_true", help="replace answers already in the answer column")
    f.add_argument("--out", required=True)
    f.set_defaults(func=cmd_fill)

    kbp = subparsers(sub, "kb", "knowledge hub: public pages and documents as cited snippets")
    add = kbp.add_parser("add", help="add a file (md/txt/html) or a PUBLIC https URL")
    add.add_argument("slug")
    add.add_argument("source")
    add.add_argument("--title", default=None)
    add.set_defaults(func=cmd_kb_add)
    ls = kbp.add_parser("list")
    ls.add_argument("slug")
    ls.set_defaults(func=cmd_kb_list)
    se = kbp.add_parser("search")
    se.add_argument("slug")
    se.add_argument("query")
    se.add_argument("--limit", type=int, default=5)
    se.set_defaults(func=cmd_kb_search)


def cmd_build(args) -> int:
    c = ctx(args.slug)
    path, entries = write_bank(c)
    by = {k: sum(1 for e in entries if e["source"] == k) for k in ("control", "policy", "kb")}
    asserted = sum(1 for e in entries if e["assertive"])
    print(f"{path}: {len(entries)} entries ({by['control']} control, {by['policy']} policy, {by['kb']} kb); "
          f"{asserted} backed, {len(entries) - asserted - by['kb']} in progress")
    commit(args, args.slug, "answers: build answer bank")
    return 0


def cmd_ask(args) -> int:
    c = ctx(args.slug)
    r = Bank(build_bank(c)).answer(args.question, args.threshold)
    if args.json:
        print(json.dumps(r, indent=2))
    else:
        print(r["answer"])
        print(f"confidence {r['confidence']}  {citation_text(r['citations'])}".rstrip())
    return 0


def cmd_fill(args) -> int:
    c = ctx(args.slug)
    path, entries = write_bank(c)               # always rebuild so statuses are current
    results = fill_file(Path(args.input), Path(args.out), Bank(entries), question_col=args.question_col,
                        answer_col=args.answer_col, sheet=args.sheet, threshold=args.threshold,
                        header_row=args.header_row, overwrite=args.overwrite)
    s = summarize(results)
    print(f"{args.out}: {s['questions']} questions: {s['answered']} answered with citations, "
          f"{s['attributed']} quoted from published sources (review), {s['needs_human']} NEEDS HUMAN, {s['kept']} kept")
    commit(args, args.slug, "answers: refresh answer bank for questionnaire")
    return 0


def cmd_kb_add(args) -> int:
    c = ctx(args.slug)
    r = kb.add_source(c.dir, c.store, args.source, title=args.title)
    print(f"{r['evidence_id']} {r['source']}: {r['chunks']} snippets ({r['title']})")
    commit(args, args.slug, f"kb: add {r['source'][:80]}")
    return 0


def cmd_kb_list(args) -> int:
    c = ctx(args.slug)
    rows = kb.sources(c.dir)
    for s in rows:
        print(f"{s['evidence_id'] or '-':10} {s['chunks']:4} snippets  {s['fetched_at']}  {s['title'][:50]}  <{s['source']}>")
    print(f"{len(rows)} sources")
    return 0


def cmd_kb_search(args) -> int:
    c = ctx(args.slug)
    hits = kb.search(c.dir, args.query, args.limit)
    for h in hits:
        print(f"{h['score']:.2f} {h['id']} <{h['source']}> {h['text'][:160]}")
    print(f"{len(hits)} hits")
    return 0
