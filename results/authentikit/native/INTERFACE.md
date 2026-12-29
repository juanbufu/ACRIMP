# Native Authentikit adapter

Build: `python3 build.py` inside this directory with ocamlopt in PATH. It obtains
the exact Git objects at veri-auth commit 24c41ec37e5f12f75a40b00c65b787dea63810b0
and the opam-registered SHA-256 release archive (ocaml-sha 1.15.4, digest checked).
An existing pinned checkout can be supplied via AUTHENTIKIT_SRC. The measured
build used ocamlopt 5.5.2 (arm64 macOS); authors document 4.14.2. No proof,
serialization or hashing algorithm is reimplemented by the build script.
The author's compiler-level/test utilities requiring Rocq and Batteries are not
needed to compile the measured subset. `python3 check.py` verifies both paths.

**Original code.** Both endpoints execute the authors' Merkle functor,
projection (de)serializers and SHA-256 over each serialized node. Specialized
uses Merkle_retrieve_prover/verifier via retrieve_list_magic; the selected arm
includes the stock matching verifier and generates a 366 B specialized proof
before reversible transport coding for an eight-level directory and 32 B value.
Buffered uses the native generic retrieve_list with the authors' content-keyed
prover/verification paths: internal misses serialize to 73 B, leaf misses to 36 B.
The strongest path on this workload is determined by actual measured bytes.

**Adaptation.** Driver schedules ordered updates by rebuilding only changed paths
with upstream make_leaf/make_branch, over the common 256 shard roots. Index and
HMAC-authenticated versioned commits use the author's root, not a fake substitute
for the monthly arm's differently hashed top tree. Python provides common ordered
dictionary, nonmembership and query transport. Private control pipes communicate
between measurement components, not the two simulated endpoints over the network.
Verifier takes only a target root, shard paths, author proof stream and own
session cache; no access to the proving tree, sender cache or ground truth.
For §6, build.py adds run_in to expose input/output cache state over several
run calls, rejects unconsumed proof, and journals successful insertions for
bounded, endpoint-local FIFO eviction. The original run, retrieval, unauth,
wire serialization, hashing, and proofs stay intact. This deployment's session
limit/eviction are not security properties inherited from the Rocq proof.

**API (native/bridge.py)**: Native(buffered=False, buf_cap=768*1024),
initialize(256 32B leaves), update(dict[shard,32B]), prove(shards),
verify(root,shards,proofs). For buffered, construct Native(buffered=True) and
call prove_buf(sid,shards)/verify_buf(sid,root,shards,proofs) with integer sid.
Both verify calls return 32B shard roots or reject. Reset daily via reset_buf(sid)
or drop_all_buf(); close() ends the native subprocess. Only for pending uses,
read n.cpu_ns (cumulative child proof operation CPU), n.last_cpu_ns (last op).
Read measured n.peak_buf_B, n.evictions (individual FIFO entries, not global
clears); n.buf_bytes(sid) reports 224 B per retained projection plus 256 B per
nonempty session (covers OCaml Map node, 32B key string, max 73B payload string,
endpoint-local FIFO cell, small session overhead). The byte cap is configurable
at construction or via equal available= supplied to both ends; the common
client's retained cache must be counted separately to check the joint 1 MiB
limit. FIFO removes the minimum number required to reserve possible new path
objects near the limit, without consulting future queries. Ordinary early
clearing is not used. Initial and daily reset are separate; no proof state is
shared between callers.

Native time is sampled from the child's process CPU clock around each operation.
It excludes native request parsing, response framing, pipe waiting, and Python
time. Parent-side real process CPU must be added; parent queue/pipe handling
counts against this deployment. Transport and OCaml implementation overhead
are not algorithm-only CPU. Current machine build is ignored in .build/.
