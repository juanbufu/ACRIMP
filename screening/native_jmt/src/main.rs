mod transport;
use anyhow::{ensure, Context, Result};
use borsh::BorshDeserialize;
use hmac::{Hmac, Mac};
use jmt::{mock::MockTreeStore, proof::SparseMerkleProof, KeyHash, RootHash, Sha256Jmt};
use sha2::{Digest, Sha256};
use std::{
    collections::HashMap,
    fs::File,
    io::{BufRead, BufReader},
};
use transport::{take, Addr, Cache};

type HmacSha256 = Hmac<Sha256>;
const SIGNING_KEY: &[u8] = b"benchmark-only-independent-publisher-key";
struct Query {
    pos: [u8; 12],
    caller: Addr,
    payer: Addr,
    keys: Vec<Addr>,
    truth: Vec<u64>,
}
type Pairs = Vec<(Addr, u64)>;
enum Event {
    Read(Query),
    Write(Pairs),
}
fn pairs(s: &str) -> Result<Pairs> {
    s.split(',')
        .map(|p| {
            let (k, v) = p.split_once('=').context("key=value")?;
            Ok((hex::decode(k)?.try_into().unwrap(), v.parse()?))
        })
        .collect()
}
fn load(path: &str) -> Result<(Pairs, Vec<Event>)> {
    let mut initial = Vec::new();
    let mut events = Vec::new();
    for line in BufReader::new(File::open(path)?).lines() {
        let s = line?;
        let parts: Vec<_> = s.split('\t').collect();
        match parts.as_slice() {
            ["I", k, v] => {
                ensure!(events.is_empty());
                initial.push((hex::decode(k)?.try_into().unwrap(), v.parse()?));
            }
            ["W", w] => events.push(Event::Write(pairs(w)?)),
            ["Q", p, c, a, q] => {
                let (keys, truth) = pairs(q)?.into_iter().unzip();
                events.push(Event::Read(Query {
                    pos: hex::decode(p)?.try_into().unwrap(),
                    caller: hex::decode(c)?.try_into().unwrap(),
                    payer: hex::decode(a)?.try_into().unwrap(),
                    keys,
                    truth,
                }));
            }
            _ => anyhow::bail!("unknown row"),
        }
    }
    Ok((initial, events))
}
fn wire_value(value: u64) -> Vec<u8> {
    let buf = value.to_be_bytes();
    buf[(value.leading_zeros() / 8) as usize..].to_vec()
}
fn number(bytes: &[u8]) -> Result<u64> {
    ensure!(bytes.len() <= 8 && bytes.first() != Some(&0));
    let mut n = [0; 8];
    n[8 - bytes.len()..].copy_from_slice(bytes);
    Ok(u64::from_be_bytes(n))
}
fn ticks() -> u64 {
    unsafe {
        let mut t = libc::timespec {
            tv_sec: 0,
            tv_nsec: 0,
        };
        assert_eq!(
            libc::clock_gettime(libc::CLOCK_PROCESS_CPUTIME_ID, &mut t),
            0
        );
        t.tv_sec as u64 * 1_000_000_000 + t.tv_nsec as u64
    }
}
fn mac(domain: &[u8], msg: &[u8]) -> HmacSha256 {
    let mut m = HmacSha256::new_from_slice(SIGNING_KEY).unwrap();
    m.update(domain);
    m.update(msg);
    m
}
struct Session {
    client: Cache,
    server: Cache,
}
struct Packet {
    req: Vec<u8>,
    reply: Vec<u8>,
    values: Vec<u64>,
    server_ns: u64,
    client_ns: u64,
}
fn query(
    q: &Query,
    tree: &Sha256Jmt<MockTreeStore>,
    version: u64,
    root: RootHash,
    domain: &[u8],
    mut session: Option<&mut Session>,
) -> Result<Packet> {
    let start = ticks();
    let mut req = q.pos.to_vec();
    req.extend((q.keys.len() as u16).to_be_bytes());
    if let Some(s) = session.as_deref() {
        s.client.encode_keys(&q.keys, &mut req);
    } else {
        for k in &q.keys {
            req.extend(k);
        }
    }
    let server_start = ticks();
    let mut reader = req.as_slice();
    let position = take(&mut reader, 12)?;
    let n = u16::from_be_bytes(take(&mut reader, 2)?.try_into()?) as usize;
    let keys: Vec<Addr> = if let Some(s) = session.as_deref() {
        s.server.decode_keys(&mut reader, n)?
    } else {
        (0..n)
            .map(|_| Ok(take(&mut reader, 20)?.try_into()?))
            .collect::<Result<_>>()?
    };
    ensure!(reader.is_empty() && position == q.pos);
    let mut reply = position.to_vec();
    reply.extend(root.0);
    let signature = mac(domain, &reply).finalize().into_bytes();
    reply.extend(signature);
    for key in &keys {
        if let Some(s) = session.as_deref_mut() {
            if s.server.value(key, root).is_some() {
                reply.push(1);
                s.server.hits += 1;
                continue;
            }
            reply.push(0);
        }
        let (value, proof) = tree.get_with_proof(KeyHash::with::<Sha256>(key), version)?;
        let data = value.as_deref().unwrap_or_default();
        reply.push(data.len() as u8);
        reply.extend(data);
        let raw = borsh::to_vec(&proof)?;
        if let Some(s) = session.as_deref_mut() {
            s.server.pack_proof(&raw, data, key, &mut reply)?;
            s.server.remember(*key, root, number(data)?);
        } else {
            reply.extend(raw);
        }
    }
    let received = ticks();
    let values = receive(q, &reply, domain, session.map(|s| &mut s.client))?;
    let end = ticks();
    Ok(Packet {
        req,
        reply,
        values,
        server_ns: received - server_start,
        client_ns: server_start - start + end - received,
    })
}
// An error aborts and drops both session states. Only a verified result is exposed.
fn receive(
    q: &Query,
    reply: &[u8],
    domain: &[u8],
    mut session: Option<&mut Cache>,
) -> Result<Vec<u64>> {
    let mut reader = reply;
    let header = take(&mut reader, 44)?;
    ensure!(header[..12] == q.pos);
    mac(domain, header).verify_slice(take(&mut reader, 32)?)?;
    let current = RootHash(header[12..44].try_into()?);
    let mut values = Vec::with_capacity(q.keys.len());
    for key in &q.keys {
        if let Some(s) = session.as_deref() {
            match take(&mut reader, 1)?[0] {
                1 => {
                    values.push(s.value(key, current).context("stale cached answer")?);
                    continue;
                }
                0 => {}
                _ => anyhow::bail!("invalid answer marker"),
            }
        }
        let width = take(&mut reader, 1)?[0] as usize;
        let data = take(&mut reader, width)?;
        let proof = if let Some(s) = session.as_deref_mut() {
            SparseMerkleProof::<Sha256>::try_from_slice(&s.unpack_proof(&mut reader, data, key)?)?
        } else {
            SparseMerkleProof::<Sha256>::deserialize(&mut reader)?
        };
        proof.verify(
            current,
            KeyHash::with::<Sha256>(key),
            (!data.is_empty()).then_some(data),
        )?;
        let value = number(data)?;
        if let Some(s) = session.as_deref_mut() {
            s.remember(*key, current, value);
        }
        values.push(value);
    }
    ensure!(reader.is_empty());
    Ok(values)
}
fn main() -> Result<()> {
    let args: Vec<_> = std::env::args().collect();
    ensure!(
        args.len() == 6,
        "usage: <tsv> <farcaster|usdc> <caller|payer> <raw|cache> <budget_B>"
    );
    let (initial, events) = load(&args[1])?;
    let dataset = args[2].as_str();
    let deploy = args[3].as_str();
    let arm = args[4].as_str();
    let budget: usize = args[5].parse()?;
    ensure!(
        ["caller", "payer"].contains(&deploy) && ["raw", "cache"].contains(&arm) && budget >= 65536
    );
    let domain = match dataset {
        "farcaster" => {
            b"binding-v1:10:0x00000000fc6c5f01fc30151999387bb99a9f489b/jmt-v1".as_slice()
        }
        "usdc" => {
            b"binding-v1:1:0xa0b86991c6218b36c1d19d4a2e9eb0ce3606eb48:blacklisted/jmt-v1".as_slice()
        }
        _ => anyhow::bail!("unknown workload"),
    };
    let start = ticks();
    let store = MockTreeStore::default();
    let tree = Sha256Jmt::new(&store);
    let kvs = initial
        .iter()
        .map(|(k, v)| (KeyHash::with::<Sha256>(k), wire_value(*v)))
        .collect();
    let (roots, batch) = tree.batch_put_value_sets(vec![kvs], None, 0)?;
    store.write_tree_update_batch(batch)?;
    let init_ns = ticks() - start;
    let mut root = roots[0];
    let first_root = root;
    let mut version = 0;
    let mut sessions = HashMap::new();
    let mut audit = Sha256::new();
    let mut root_audit = Sha256::new();
    let (mut req, mut rep, mut update_ns, mut server_ns, mut client_ns, mut setup_ns) =
        (0, 0, 0, 0, 0, 0);
    let (mut n, mut keys, mut present, mut peak) = (0, 0, 0, 0);
    for e in events {
        match e {
            Event::Write(w) => {
                let start = ticks();
                version += 1;
                let writes = w
                    .into_iter()
                    .map(|(k, v)| (KeyHash::with::<Sha256>(k), (v != 0).then(|| wire_value(v))));
                let (r, batch) = tree.put_value_set(writes, version)?;
                store.write_tree_update_batch(batch)?;
                root = r;
                update_ns += ticks() - start;
            }
            Event::Read(q) => {
                let start = ticks();
                let id = if deploy == "caller" {
                    q.caller
                } else {
                    q.payer
                };
                let s = if arm == "cache" {
                    Some(sessions.entry(id).or_insert_with(|| Session {
                        client: Cache::new(budget),
                        server: Cache::new(budget),
                    }))
                } else {
                    None
                };
                setup_ns += ticks() - start;
                let p = query(&q, &tree, version, root, domain, s)?;
                req += p.req.len();
                rep += p.reply.len();
                server_ns += p.server_ns;
                client_ns += p.client_ns;
                ensure!(q.truth == p.values, "mismatched business answer");
                audit.update(q.pos);
                audit.update([q.keys.len() as u8]);
                root_audit.update(q.pos);
                root_audit.update(root.0);
                for (k, v) in q.keys.iter().zip(p.values) {
                    audit.update(k);
                    audit.update(v.to_be_bytes());
                    present += usize::from(v != 0);
                }
                keys += q.keys.len();
                n += 1;
            }
        }
    }
    let mut dims = (0, 0);
    let mut hits = 0;
    let mut refs = 0;
    for s in sessions.values() {
        peak = peak.max(s.client.reserved());
        dims = s.client.dimensions();
        hits += s.server.hits;
        refs += s.server.references;
    }
    ensure!(peak <= budget);
    let total_ns = init_ns + update_ns + server_ns + client_ns + setup_ns;
    println!("workload,deployment,arm,budget_B,queries,key_reads,present,write_groups,request_B,reply_B,bytes,init_ns,updates_ns,server_ns,client_ns,session_setup_ns,total_ns,peak_client_B,exact_hits,hash_refs,answer_digest,root_digest,initial_root,final_root,answer_slots,hash_slots");
    println!("{dataset},{deploy},{arm},{budget},{n},{keys},{present},{version},{req},{rep},{},{init_ns},{update_ns},{server_ns},{client_ns},{setup_ns},{total_ns},{peak},{hits},{refs},{},{},{},{},{},{}",req+rep,hex::encode(audit.finalize()),hex::encode(root_audit.finalize()),hex::encode(first_root.0),hex::encode(root.0),dims.0,dims.1);
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn reject_tampered_proofs_and_false_reuse() -> Result<()> {
        let store = MockTreeStore::default();
        let tree = Sha256Jmt::new(&store);
        let (root, batch) = tree.put_value_set(
            [
                (KeyHash::with::<Sha256>([1; 20]), Some(vec![5])),
                (KeyHash::with::<Sha256>([2; 20]), Some(vec![7])),
            ],
            0,
        )?;
        store.write_tree_update_batch(batch)?;
        let mut q = Query {
            pos: [1; 12],
            caller: [0; 20],
            payer: [0; 20],
            keys: vec![[1; 20], [3; 20]],
            truth: vec![5, 0],
        };
        let fresh = || Cache::new(1 << 20);
        let mut sides = Session {
            client: fresh(),
            server: fresh(),
        };
        let domain = b"security-check";
        let good = query(&q, &tree, 0, root, domain, Some(&mut sides))?;
        assert_eq!(good.values, q.truth);
        // Decode the exact same message with independent empty client state.
        assert_eq!(
            receive(&q, &good.reply, domain, Some(&mut fresh()))?,
            q.truth
        );
        let mut invalid = good.reply.clone();
        invalid[44] ^= 1;
        assert!(receive(&q, &invalid, domain, Some(&mut fresh())).is_err());
        let mut invalid = good.reply.clone();
        invalid[78] ^= 1; // membership value
        assert!(receive(&q, &invalid, domain, Some(&mut fresh())).is_err());
        let mut invalid = good.reply.clone();
        *invalid.last_mut().unwrap() ^= 1;
        assert!(receive(&q, &invalid, domain, Some(&mut fresh())).is_err());
        let mut forged = good.reply[..76].to_vec();
        forged.extend([1, 1]); // claim both results are already authenticated
        assert!(receive(&q, &forged, domain, Some(&mut fresh())).is_err());
        assert_eq!(
            receive(&q, &forged, domain, Some(&mut sides.client))?,
            q.truth
        );
        q.pos[0] = 2;
        assert!(receive(&q, &good.reply, domain, Some(&mut fresh())).is_err());
        let mut wrong_root = q.pos.to_vec();
        wrong_root.extend([1; 32]);
        wrong_root.extend(mac(domain, &wrong_root).finalize().into_bytes());
        wrong_root.extend([1, 1]);
        assert!(receive(&q, &wrong_root, domain, Some(&mut sides.client)).is_err());
        Ok(())
    }
}
