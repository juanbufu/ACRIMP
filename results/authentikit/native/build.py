"""Build the actual upstream OCaml prover/verifier: no system opam switch required."""
import hashlib
import os
from pathlib import Path
from shutil import copyfile
import subprocess
import tarfile
import urllib.request

HERE = Path(__file__).resolve().parent
B = HERE / '.build'
B.mkdir(exist_ok=True)
def run(*args):
    subprocess.run(args, cwd=B, check=True)
rev = '24c41ec37e5f12f75a40b00c65b787dea63810b0'
src = Path(os.environ.get('AUTHENTIKIT_SRC',B / 'upstream'))
if not src.is_dir():
    run('git','clone','--quiet','https://github.com/jtassarotti/veri-auth.git',src)
    run('git','-C',src,'checkout','--quiet','--detach',rev)
if subprocess.check_output(['git','-C',src,'rev-parse','HEAD']).decode().strip() != rev:
    raise SystemExit('incorrect Authentikit revision')
modules = ['utils','hash','authenticatable_base','auth','merkle','prover_rev','verifier','prover_buf','verifier_buf']
for name in modules:
    # Read the pinned Git object rather than an unstaged local source file.
    p = B/(name+'.ml')
    p.write_bytes(subprocess.check_output(['git','-C',src,'show',f'{rev}:src/basic/{name}.ml']))
# Expose an additional run entry that continues a caller's proof cache; the
# author's unauth, (de)serializers, hash, generic retrieve and specialized
# retrieve stay byte-for-byte unchanged. Ordinary upstream run is also intact.
def expose(file, sig, impl):
    p = B/(file+'.ml')
    s = p.read_text()
    assert s.count('end = struct') == 1 and s.count('  let run c') == 1
    p.write_text(s.replace('end = struct',sig+'\nend = struct').replace('  let run c',impl+'\n  let run c'))
expose('prover_buf',"""  val run_in : Utils.SSet.t -> 'a authenticated_computation -> Utils.SSet.t * string list * 'a""",
"""  let run_in cache c =
    let fin, res = c {prf=[]; cache} in (fin.cache, list_rev fin.prf, res)""")
expose('verifier_buf',"""  val run_in : string Utils.SMap.t -> 'a authenticated_computation -> proof_stream -> (string Utils.SMap.t * 'a) option""",
"""  let run_in cache c prf =
    match c {prf; cache} with
    | Some (fin, res) when fin.prf = [] -> Some (fin.cache, res)
    | _ -> None""")
# Record freshly inserted keys for an endpoint-local FIFO, preserving the
# author's hit/miss, serialization, verification, and cache lookup.
with (B/'utils.ml').open('a') as f:
    f.write("\nlet inserts : string list ref = ref []\n")
for mod, needle in [('prover_buf',"let cache' = set_add h cache in"),('verifier_buf',"let pf' = {prf = list_tail prf; cache = map_insert h p cache} in")]:
    p=B/(mod+'.ml'); s=p.read_text(); assert s.count(needle)==1
    p.write_text(s.replace(needle,'Utils.inserts := h :: !Utils.inserts; '+needle))
archive = B/'sha-1.15.4.tbz'
if not archive.exists():
    urllib.request.urlretrieve('https://github.com/djs55/ocaml-sha/releases/download/v1.15.4/sha-1.15.4.tbz',archive)
if hashlib.sha256(archive.read_bytes()).hexdigest()!='6de5b12139b1999ce9df4cc78a5a31886c2a547c9d448bf2853f8b53bcf1f1b1':
    raise SystemExit('SHA package digest mismatch')
with tarfile.open(archive) as t:
    for f in ('sha256.ml','sha256.mli','bitfn.h','sha256.h','util.h','sha256_stubs.c'):
        (B/f).write_bytes(t.extractfile('sha-1.15.4/'+f).read())
copyfile(HERE/'driver.ml',B/'driver.ml')
run('ocamlopt','-ccopt','-O3','-ccopt','-funroll-loops','-c','sha256_stubs.c')
run('ocamlopt','-c','sha256.mli')
run('ocamlopt','-w','-55-53','-o','bridge','sha256_stubs.o','sha256.ml',*[n+'.ml' for n in modules],'driver.ml')
print(B/'bridge')
