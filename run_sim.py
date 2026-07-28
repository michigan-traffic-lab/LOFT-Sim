import sys

from loft.cli import main


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:], prog="run_sim.py", default_command="run"))
