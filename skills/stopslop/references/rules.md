# Rules

Source of truth: `stopslop --list-rules`. Run it for names, groups, tiers and defaults; do not recite rule names from memory.

The `GROUP` column lists the groups usable in `--select` and `--ignore`. The `DEFAULT` column shows which rules are off by default.

`ALL` selects every rule except the `opinionated` group and SLOP010:

- `opinionated` is a house policy (no docstrings, short comments, short files). Add it with `--extend-select opinionated` only when the user asks for it. A `stopslop.toml` may already turn it on: check the `ACTIVE` column.
- SLOP010 needs `--check-imports`.

Tiers are explained in `cli.md`.

Codes and prefixes both work: `--ignore SLOP01` covers the SLOP01x range.
