"""Generate or validate a sha256sum-compatible manifest for the two Windows assets."""
import argparse
import hashlib
import json
from pathlib import Path


def checksums(directory: Path, product: str, *, check: bool = False) -> None:
    entries = []
    for suffix in ("Setup", "Portable"):
        asset = directory / f"{product}-{suffix}.exe"
        if not asset.is_file() or not asset.stat().st_size:
            raise ValueError(f"Missing or empty release asset: {asset}")
        with asset.open("rb") as src:
            digest = hashlib.file_digest(src, "sha256").hexdigest()
        entries.append(f"{digest}  {asset.name}\n")
    manifest = directory / "SHA256SUMS.txt"
    contents = "".join(entries).encode("utf-8")
    if check:
        if manifest.read_bytes() != contents:
            raise ValueError("SHA256SUMS.txt does not match the release executables")
    else:
        manifest.write_bytes(contents)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    product = json.loads((root / "src-tauri/tauri.conf.json").read_text())["productName"]
    checksums(root / "release", product, check=args.check)
