#!/usr/bin/env bash
# Daily monitor: runs `trust monitor <slug>` for every client program. Prints only what trust prints.
export PATH="$HOME/.local/bin:$PATH"
root="${TRUST_HOME:-$HOME/compliance}/clients"
for prog in "$root"/*/program.yaml; do
  [ -f "$prog" ] || continue
  slug="$(basename "$(dirname "$prog")")"
  trust monitor "$slug" || echo "[$slug] monitor exited non-zero"
done
exit 0
