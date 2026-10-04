"""``python -m loft_edit <subcommand>`` - the entry point the JOSM plugin runs."""

from loft_edit.cli import main

if __name__ == "__main__":
    raise SystemExit(main())
