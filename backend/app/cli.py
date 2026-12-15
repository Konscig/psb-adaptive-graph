"""Offline command-line entry point for the local demo."""

import argparse
import json
import sys
from pathlib import Path

from app import __version__
from app.persistence.database import SessionLocal
from app.persistence.models import SystemEvent
from app.services.public_seed_loader import (
    load_public_seed_package,
    read_public_seed_package,
    validate_public_seed_package,
)
from app.services.performance_profile import profile_synthetic_sizes
from app.services.synthetic_seed import load_seed_package, validate_seed_package, write_seed_package
from sqlalchemy import delete, func, select, text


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
    validate_public = subparsers.add_parser("validate-public-package", help="Validate the separate public facts package")
    validate_public.add_argument("--path", type=Path, default=Path("data"))
    load_public = subparsers.add_parser("load-public-package", help="Load only the separate public facts package")
    load_public.add_argument("--path", type=Path, default=Path("data"))
    profile = subparsers.add_parser("profile-performance", help="Profile deterministic in-memory synthetic graph sizes")
    profile.add_argument("--sizes", default="1000,10000,100000")
    profile.add_argument("--seed", type=int, default=20261130)
    profile.add_argument("--output", type=Path)
    evaluate_ai = subparsers.add_parser("evaluate-ai", help="Run the preregistered offline synthetic-note AI experiment")
    evaluate_ai.add_argument("--model", default="qwen3:4b")
    evaluate_ai.add_argument("--ollama-url", default="http://127.0.0.1:11434")
    evaluate_ai.add_argument("--seed", type=int, default=20261130)
    evaluate_ai.add_argument("--criterion-presented", action="store_true", help="Confirm the criterion is recorded in ai_experiments/protocol.md")
    cleanup = subparsers.add_parser("clear-demo-history", help="Delete the persistent local event journal")
    cleanup.add_argument("--confirm", action="store_true", help="Confirm permanent deletion of journal events")
    return parser


def clear_demo_history(session) -> int:
    """Delete only the append-only event journal; leave snapshots and source packages intact."""
    count = session.scalar(select(func.count()).select_from(SystemEvent)) or 0
    if session.get_bind().dialect.name == "postgresql":
        session.execute(text("SET LOCAL app.demo_cleanup = 'on'"))
    session.execute(delete(SystemEvent))
    session.commit()
    return count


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
    if args.command == "profile-performance":
        try:
            sizes = [int(value.strip()) for value in args.sizes.split(",") if value.strip()]
            report = profile_synthetic_sizes(sizes, seed=args.seed)
        except ValueError as exc:
            print(f"Performance profile failed: {exc}", file=sys.stderr)
            return 2
        output = json.dumps(report, ensure_ascii=False, indent=2)
        if args.output:
            output_path = args.output
            if not output_path.is_absolute():
                output_path = Path(__file__).resolve().parents[2] / output_path
            output_path.parent.mkdir(parents=True, exist_ok=True)
            output_path.write_text(output + "\n", encoding="utf-8")
        print(output)
        return 0
    if args.command == "evaluate-ai":
        repo_root = Path(__file__).resolve().parents[2]
        if str(repo_root) not in sys.path:
            sys.path.insert(0, str(repo_root))
        from ai_experiments.scripts.evaluate_extraction import evaluate_candidate, load_cases
        from app.services.ai_experiment_service import record_ai_experiment

        try:
            cases, dataset_hash = load_cases()
            result = evaluate_candidate(
                cases=cases,
                dataset_hash=dataset_hash,
                model=args.model,
                base_url=args.ollama_url,
                seed=args.seed,
                criterion_presented=args.criterion_presented,
            )
        except PermissionError as exc:
            print(str(exc), file=sys.stderr)
            return 2
        with SessionLocal() as session:
            report = record_ai_experiment(session, result)
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 0 if report["decision"] in {"accepted", "rejected"} else 1
    if args.command == "clear-demo-history":
        if not args.confirm:
            print("Permanent event-journal deletion requires --confirm", file=sys.stderr)
            return 2
        with SessionLocal() as session:
            removed = clear_demo_history(session)
        print(f"Deleted {removed} journal events")
        return 0
    if args.command in {"validate-package", "load-demo-package", "validate-public-package", "load-public-package"}:
        data_root = args.path
        if not data_root.is_absolute():
            project_relative = Path(__file__).resolve().parents[2] / data_root
            data_root = data_root if data_root.exists() else project_relative
        if args.command in {"validate-package", "load-demo-package"}:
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
        if args.command in {"validate-package", "load-demo-package", "validate-public-package", "load-public-package"}:
            try:
                public_package, public_sources, public_manifest = read_public_seed_package(data_root)
                validate_public_seed_package(public_package, public_sources, public_manifest)
            except (OSError, json.JSONDecodeError, ValueError) as exc:
                print(f"Public package validation failed: {exc}", file=sys.stderr)
                return 1
            print(f"Public package {public_package['package_version']} valid; manifest SHA-256 {public_manifest['manifest_sha256']}")
        if args.command in {"load-demo-package", "load-public-package"}:
            with SessionLocal() as session:
                results = {}
                if args.command == "load-demo-package":
                    results["synthetic"] = load_seed_package(session, package)
                results["public"] = load_public_seed_package(session, data_root)
            print(json.dumps(results, sort_keys=True))
        return 0
    build_parser().print_help()
    return 0 if args.command is None else 2


if __name__ == "__main__":
    sys.exit(main())
