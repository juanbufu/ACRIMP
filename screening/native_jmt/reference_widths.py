"""Count three-byte slot references actually decoded; make a diagnostic copy of the frozen runner."""
import csv
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

SRC = Path(__file__).resolve().parent
OUT = SRC.parents[1] / "results/native-jmt"
TARGET = Path(os.environ.get("CARGO_TARGET_DIR", "/tmp/proofcache-jmt-target"))


def replace_once(path, old, new):
    src = path.read_text()
    assert src.count(old) == 1
    path.write_text(src.replace(old, new))


def main():
    raw = list(csv.DictReader((OUT / "raw-runs.csv").open()))
    selected = [r for r in raw if r["rep"] == "0" and r["workload"] == "usdc" and
                r["arm"] == "cache" and int(r["budget_B"]) >= 1048576]
    with tempfile.TemporaryDirectory() as tmp:
        copy = Path(tmp)
        for path in ["Cargo.toml", "Cargo.lock"]:
            shutil.copy2(SRC / path, copy / path)
            replace_once(copy / path, 'name = "proofcache-native-jmt"', 'name = "jmt-width-diagnostic"')
        shutil.copytree(SRC / "src", copy / "src")
        rust = copy / "src/transport.rs"
        signature = 'fn read_slot(op: u8, r: &mut &[u8]) -> Result<usize> {'
        replace_once(rust, signature, '''use std::sync::atomic::{AtomicUsize,Ordering};
pub static LONG_KEYS:AtomicUsize=AtomicUsize::new(0);
pub static LONG_HASHES:AtomicUsize=AtomicUsize::new(0);
fn read_slot(op:u8,r:&mut &[u8],counter:&AtomicUsize)->Result<usize>{
    if (1..128).contains(&op) {counter.fetch_add(1,Ordering::Relaxed);}
''')
        replace_once(rust, 'read_slot(byte(r)?, r)?', 'read_slot(byte(r)?, r, &LONG_KEYS)?')
        replace_once(rust, 'read_slot(op, r)?', 'read_slot(op, r, &LONG_HASHES)?')
        end = '    Ok(())\n}\n\n#[cfg(test)]'
        replace_once(copy / "src/main.rs", end,
                     '    eprintln!("{},{}", transport::LONG_KEYS.load(std::sync::atomic::Ordering::Relaxed), transport::LONG_HASHES.load(std::sync::atomic::Ordering::Relaxed));\n' + end)
        subprocess.run(["cargo","build","--release","--locked","--offline","--manifest-path",copy/"Cargo.toml"],
                       env=dict(os.environ, CARGO_TARGET_DIR=str(TARGET)),check=True)
        out = []
        for r in selected:
            args = [TARGET/"release/jmt-width-diagnostic", OUT/"inputs-usdc.tsv","usdc",r["deployment"],"cache",r["budget_B"]]
            run = subprocess.run(args, text=True, capture_output=True,check=True)
            row, = csv.DictReader(run.stdout.splitlines())
            for field in ("request_B","reply_B","hash_refs","exact_hits","answer_digest","root_digest"):
                assert row[field] == r[field]
            long_keys,long_hashes = map(int, run.stderr.strip().split(","))
            out.append({k:r[k] for k in ("deployment","budget_B","request_B","reply_B","bytes","exact_hits","hash_refs")}
                       | dict(long_key_refs=long_keys, long_digest_refs=long_hashes,
                              extra_B_for_three_byte_refs=long_keys+long_hashes))
    with (OUT / "raw-reference-widths.csv").open("w",newline="") as out_f:
        writer=csv.DictWriter(out_f, fieldnames=list(out[0]));writer.writeheader();writer.writerows(out)


if __name__=="__main__":
    main()
