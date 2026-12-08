"""Record an operator-attested co-generated grid/zonal snapshot; no data edits."""
import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.datasets.provenance import make_manifest


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-dir", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--confirm-co-generated", action="store_true",
                        help="Attest that these grid and zonal files belong to the same processed snapshot.")
    args = parser.parse_args()
    if not args.confirm_co_generated:
        parser.error("Confirm co-generation only after checking the processing provenance; hashes cannot infer it.")
    manifest = make_manifest(args.data_dir)
    with args.output.open("x") as stream:
        stream.write(json.dumps(manifest, indent=2) + "\n")
    print(f"Wrote manifest for {len(manifest['grid_files'])} grid files; input data unchanged.")


if __name__ == "__main__":
    main()
