"""Run the agent evals: `python tools/run_evals.py [--dry-run --answers FILE] [--record FILE]`. See trustkit.evals."""
import sys

from trustkit.evals import main

if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
