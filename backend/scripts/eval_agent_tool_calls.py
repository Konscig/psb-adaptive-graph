"""Run golden tool-calling cases against the local agent API.

Example: python scripts/eval_agent_tool_calls.py --card-id <UUID> --limit 2
"""

import argparse
import json
from pathlib import Path
from urllib.request import Request, urlopen


def evaluate_case(case: dict, result: dict) -> list[str]:
    steps = [step for step in result.get("trace", []) if step.get("tool")]
    tools = {step["tool"] for step in steps}
    model_tools = {step["tool"] for step in steps if step.get("initiator") == "model"}
    errors = []
    for name in case.get("required_tools", []):
        if name not in tools:
            errors.append(f"missing tool {name}")
    for name in case.get("required_model_tools", []):
        if name not in model_tools:
            errors.append(f"model did not choose {name}")
    for name in case.get("forbidden_tools", []):
        if name in tools:
            errors.append(f"forbidden tool {name}")
    code = case.get("required_product_code")
    if code and not any(step.get("arguments", {}).get("product_code") == code for step in steps):
        errors.append(f"missing product_code {code}")
    if len(result.get("summary", "")) > case.get("max_summary_chars", 280):
        errors.append("summary too long")
    if result.get("status") != "succeeded":
        errors.append(f"structured response did not succeed: {result.get('status')}")
    return errors


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--card-id", required=True, help="Synthetic evidence card UUID")
    parser.add_argument("--base-url", default="http://127.0.0.1:8000")
    parser.add_argument("--limit", type=int, default=0, help="Run only the first N cases")
    parser.add_argument("--case", help="Run one case by ID")
    args = parser.parse_args()
    dataset = json.loads((Path(__file__).resolve().parents[1] / "tests" / "golden" / "agent_tool_calling.json").read_text(encoding="utf-8"))
    cases = dataset["cases"]
    if args.case:
        cases = [item for item in cases if item["id"] == args.case]
    if args.limit:
        cases = cases[:args.limit]
    failures = 0
    for case in cases:
        body = json.dumps({"question": case["question"]}, ensure_ascii=False).encode()
        request = Request(f"{args.base_url}/api/v1/cards/{args.card_id}/agent-chat", data=body,
                          headers={"Content-Type": "application/json", "Origin": args.base_url}, method="POST")
        try:
            with urlopen(request, timeout=240) as response:
                result = json.load(response)
            errors = evaluate_case(case, result)
        except Exception as exc:
            result = {}
            errors = [f"request failed: {exc}"]
        failures += bool(errors)
        print(json.dumps({"case": case["id"], "ok": not errors, "errors": errors,
                          "run_id": result.get("run_id"), "manual_check": case.get("manual_check")}, ensure_ascii=False))
    print(f"{len(cases) - failures}/{len(cases)} golden cases passed automated checks")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
