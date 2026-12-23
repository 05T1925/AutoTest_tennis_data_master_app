"""Record independently verified fixture cleanup in a run manifest."""

import argparse
import json
from pathlib import Path
import sys

from run_manifest import ManifestError, finalize_manifest


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("manifest", type=Path)
    parser.add_argument("cleanup_receipt", type=Path)
    args = parser.parse_args()
    try:
        manifest = finalize_manifest(args.manifest, args.cleanup_receipt)
        print(json.dumps({"status": manifest["status"], "run_id": manifest["run_id"]}))
        return 0
    except (ManifestError, OSError, ValueError, KeyError, json.JSONDecodeError) as error:
        print(f"Run finalization: {type(error).__name__}; preserve the original manifest and receipt.", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
