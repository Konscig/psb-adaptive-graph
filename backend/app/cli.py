"""Offline command-line entry point for the local demo."""

import argparse
import json
import sys
from pathlib import Path

from app import __version__
from app.persistence.database import SessionLocal
from app.services.synthetic_seed import load_seed_package, validate_seed_package, write_seed_package


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="psb-adaptive-graph")
    parser.add_argument("--version", action="version", version=__version__)
    subparsers = parser.add_subparsers(dest="command")
    subparsers.add_parser("version", help="Print the installed application version")
    generate = subparsers.add_parser("generate-demo-package", help="Write the deterministic synthetic demo package")
    generate.add_argument("--seed", type=int, default=20261130)
    validate = subparsers.add_parser("validate-package", help="Validate local synthetic package and manifest hashes")
    validate.add_argument("--path", type=Path, default=Path("data"))
    load = subparsers.add_parser("load-demo-package", help="Load the synthetic demo package into the local database")
    load.add_argument("--path", type=Path, default=Path("data"))
    return parser


def main() -> int:
    args = build_parser().parse_args()
    if args.command == "version":
        print(__version__)
        return 0
    if args.command == "generate-demo-package":
        package_path, manifest_path = write_seed_package(seed=args.seed)
        print(f"Synthetic package: {package_path}")
        print(f"Synthetic manifest: {manifest_path}")
        return 0
    if args.command in {"validate-package", "load-demo-package"}:
        data_root = args.path
        if not data_root.is_absolute():
            project_relative = Path(__file__).resolve().parents[2] / data_root
            data_root = data_root if data_root.exists() else project_relative
        package_path = data_root / "synthetic" / "v1" / "seed.json"
        manifest_path = data_root / "manifests" / "v1" / "synthetic.json"
        try:
            package = json.loads(package_path.read_text(encoding="utf-8"))
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            validate_seed_package(package, manifest)
        except (OSError, json.JSONDecodeError, ValueError) as exc:
            print(f"Synthetic package validation failed: {exc}", file=sys.stderr)
            return 1
        print(f"Synthetic package {package['package_version']} valid; manifest SHA-256 {manifest['manifest_sha256']}")
        if args.command == "load-demo-package":
            with SessionLocal() as session:
                result = load_seed_package(session, package)
            print(json.dumps(result, sort_keys=True))
        return 0
    build_parser().print_help()
    return 0 if args.command is None else 2


if __name__ == "__main__":
    sys.exit(main())
