"""Offline command-line entry point for the local demo."""

import argparse
import sys

from app import __version__


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="psb-adaptive-graph")
    parser.add_argument("--version", action="version", version=__version__)
    subparsers = parser.add_subparsers(dest="command")
    subparsers.add_parser("version", help="Print the installed application version")
    return parser


def main() -> int:
    args = build_parser().parse_args()
    if args.command == "version":
        print(__version__)
        return 0
    build_parser().print_help()
    return 0 if args.command is None else 2


if __name__ == "__main__":
    sys.exit(main())
