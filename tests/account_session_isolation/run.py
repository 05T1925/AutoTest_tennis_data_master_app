"""Run the offline account regressions and keep Node evidence outside Git."""

import argparse
import hashlib
import json
import os
import subprocess
import tempfile
import xml.etree.ElementTree as ET
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path


HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
PRODUCT_FILES = (
    "app/auth/accountScope.ts",
    "app/auth/AuthProvider.tsx",
    "app/auth/storage.ts",
    "app/api/messageOutbox.ts",
    "app/api/messageSync.ts",
    "app/app/chat/[id].tsx",
)


def fingerprint(repo, paths):
    return {
        "head": subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=repo, text=True).strip(),
        "sha256": {str(p): hashlib.sha256((repo / p).read_bytes()).hexdigest() for p in paths},
    }


def read_cases(report):
    cases = []
    for case in ET.parse(report).iter("testcase"):
        status = "passed"
        if case.find("failure") is not None or case.find("error") is not None:
            status = "failed"
        elif case.find("skipped") is not None:
            status = "skipped"
        cases.append({"name": case.attrib["name"], "status": status})
    return cases


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--app-repo", type=Path, required=True)
    parser.add_argument("--node", default="node")
    args = parser.parse_args()
    product = args.app_repo.expanduser().resolve(strict=True)
    inputs = [path.relative_to(ROOT) for path in sorted(HERE.glob("*.cjs"))]
    inputs.append(Path(__file__).resolve().relative_to(ROOT))
    tests = [str(path) for path in inputs if path.name.endswith(".test.cjs")]
    if not tests:
        parser.error("No account isolation tests found")
    start = datetime.now(timezone.utc)
    base = ROOT / "artifacts" / "account-session-isolation"
    base.mkdir(parents=True, exist_ok=True)
    run = Path(tempfile.mkdtemp(prefix=start.strftime("%Y%m%dT%H%M%SZ-"), dir=base))
    print(run, flush=True)
    report = run / "node.junit.xml"
    command = [
        args.node, "--test", "--test-timeout=10000",
        "--test-reporter=spec", "--test-reporter-destination=stdout",
        "--test-reporter=junit", f"--test-reporter-destination={report}", *tests,
    ]
    receipt = {
        "evidence": "Node product modules, React probes and source checks with synthetic dependencies",
        "started_utc": start.isoformat(),
        "product": fingerprint(product, PRODUCT_FILES),
        "autotest": fingerprint(ROOT, inputs),
        "node": subprocess.check_output([args.node, "--version"], text=True).strip(),
        "cwd": str(ROOT),
        "APP_REPO": str(product),
        "command": command,
    }
    path = run / "run.json"
    path.write_text(json.dumps(receipt, indent=2) + "\n", encoding="utf-8")
    try:
        with (run / "node.log").open("w", encoding="utf-8") as log:
            result = subprocess.run(
                command, cwd=ROOT, env={**os.environ, "APP_REPO": str(product), "NODE_ENV": "test"},
                stdout=log, stderr=subprocess.STDOUT, timeout=45, check=False,
            )
        receipt["exit_code"] = result.returncode
        cases = read_cases(report)
        receipt["cases"] = cases
        receipt["counts"] = Counter(case["status"] for case in cases)
        receipt["same_inputs"] = (
            fingerprint(product, PRODUCT_FILES) == receipt["product"]
            and fingerprint(ROOT, inputs) == receipt["autotest"]
        )
        print(dict(receipt["counts"]))
        if not cases or not receipt["same_inputs"]:
            return 2
        return result.returncode or int(any(case["status"] != "passed" for case in cases))
    except (OSError, ET.ParseError, subprocess.SubprocessError) as error:
        receipt["error"] = str(error)
        return 2
    finally:
        receipt["ended_utc"] = datetime.now(timezone.utc).isoformat()
        path.write_text(json.dumps(receipt, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    raise SystemExit(main())
