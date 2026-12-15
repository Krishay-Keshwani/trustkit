---
name: trustkit-catalog-framework-authoring
description: Use when adding trustkit frameworks. Generate YAML.
---
# Authoring trustkit catalog frameworks + mappings

## Workflow
1. Read docs/CONTRACTS.md, src/trustkit/models.py, catalog.py. `validate()` errors if any control is not mapped to some framework, so new controls must ship with a mapping in the same commit.
2. Author data in a scratch Python module (not the repo): per framework a block of lines `ID | title | CTRL CTRL` (empty third field = unmapped). A generator inverts to `mappings/<fw>.yaml` and writes `frameworks/<fw>.yaml`; coverage gaps are visible in the source.
3. Dump with a yaml.SafeDumper subclass: requirement IDs as a str subclass forced to double quotes (numeric-looking IDs like "4.10" would otherwise load as floats); mapping values as flow lists; strings with commas double-quoted; width=10000.
4. `uv run trust catalog validate` + `uv run trust catalog list --mapped` for coverage; `trust catalog coverage <fw>` lists UNMAPPED reqs.
5. To answer which controls satisfy a requirement, use `uv run trust catalog show <ID> --framework <fw>`. It merges every mapping file for the framework; a framework's mappings are split across files, so grepping one `mappings/<fw>.yaml` reports false gaps.

## Pitfalls
- tests/test_catalog.py and tests/test_cli.py originally asserted exact global totals (19 controls, '2 frameworks'); any stream adding catalog files breaks them. Relax to lower bounds.
- Parallel subagents share $TMPDIR: never redirect pytest output to a generic name like pt.txt; use a stream-unique filename or you read another stream's results. Trust the captured `$?`, not the tail.
- Wording test (no 'compliant'/'certified') also catches official titles (e.g. ENS op.pl.5) - rephrase.
- To prove each commit green, temporarily move later-commit files out of the tree, run pytest+validate, commit, move back.
