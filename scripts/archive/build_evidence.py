"""Package the existing local evidence; never fetch data or run experiments.

Run from any directory. Outputs go to ignored work/archive-2026-11-10/.
Public upstream ENS archives are indexed, not redistributed. The frozen local
derived ENS inputs are included. Git metadata paths are emitted for staging.
"""
import csv
import hashlib
import json
import tarfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "work/archive-2026-11-10"
INDEX = ROOT / "docs/archive"


def digest(path):
    with path.open("rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    sources, evidence, rows = [], [], []
    assets = json.loads((ROOT / "data/raw/ens-archives/gskril/release.json").read_text())
    urls = {x["name"]: x["browser_download_url"] for x in assets["assets"]}
    for path in sorted((ROOT / "data/raw").rglob("*")):
        if not path.is_file() or "__pycache__" in path.parts or path.name == ".DS_Store":
            continue
        assert not path.is_symlink(), path
        name = path.relative_to(ROOT).as_posix()
        upstream = "ens-archives" in path.parts and (".tar.gz" in path.name)
        metadata = (path.suffix in (".md", ".py") or path.name == "SHA256SUMS" or
                    (path.suffix == ".json" and path.stat().st_size < 262144 and
                     any(k in path.stem for k in ("input", "manifest", "protocol", "coverage",
                         "validation", "source", "release", "git-tree", "summary", "audit"))))
        storage = "upstream-download" if upstream else "git" if metadata else "evidence.tar.gz"
        if metadata and not upstream:
            sources.append(name)
        elif not upstream:
            evidence.append(path)
        url = urls.get(path.name, "")
        if upstream and not url:
            url = ("https://api.github.com/repos/gskril/ens-data/tarball/snapshot-2026-10-26"
                   if "gskril" in path.parts else
                   "https://raw.githubusercontent.com/pragseclab/ens-dropcatching/"
                   "b852c1ff9b754724b37735e2769f4e03f59e074f/all-ens-domains/domains.tar.gz")
        rows.append((name, path.stat().st_size, digest(path), storage, url))
    for path in sorted((ROOT / "results").rglob("*")):
        if not path.is_file() or "__pycache__" in path.parts or path.name == ".DS_Store":
            continue
        if path.stat().st_size > 2 * 1024 * 1024 or "raw" in path.relative_to(ROOT).parts:
            assert not path.is_symlink(), path
            evidence.append(path)
            rows.append((path.relative_to(ROOT).as_posix(), path.stat().st_size,
                         digest(path), "evidence.tar.gz", ""))
    with (INDEX / "EVIDENCE_MANIFEST.csv").open("w", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(("path", "bytes", "sha256", "storage", "upstream_url"))
        writer.writerows(rows)
    (OUT / "git-metadata-paths.txt").write_text("\n".join(sources) + "\n")
    dest = OUT / "evidence.tar.gz"
    with tarfile.open(dest, "w:gz", compresslevel=1) as archive:
        for path in evidence:
            archive.add(path, arcname=path.relative_to(ROOT).as_posix(), recursive=False)
    # Verify all packaged bytes, not just the archive member count.
    expected = {row[0]: row for row in rows if row[3] == "evidence.tar.gz"}
    with tarfile.open(dest, "r:gz") as archive:
        seen = set()
        for member in archive:
            assert member.isfile() and member.name in expected, member.name
            assert member.name not in seen, member.name
            seen.add(member.name)
            assert member.size == expected[member.name][1], member.name
            with archive.extractfile(member) as stream:
                assert hashlib.file_digest(stream, "sha256").hexdigest() == expected[member.name][2], member.name
        assert seen == set(expected)
    report = {"git_metadata_files": len(sources), "evidence_files": len(evidence),
              "evidence_bytes": dest.stat().st_size, "evidence_sha256": digest(dest),
              "upstream_files": sum(row[3] == "upstream-download" for row in rows),
              "all_packaged_members_verified": True}
    (INDEX / "PACKAGING.json").write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
