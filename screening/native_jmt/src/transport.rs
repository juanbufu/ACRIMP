//! The cached transport losslessly reconstructs the crate's native Borsh proof.
//! The two ends maintain separate deterministic tables, reset together on reconnect.
use anyhow::{ensure, Result};
use jmt::RootHash;
use sha2::{Digest, Sha256};
use std::mem::size_of;

pub type Addr = [u8; 20];
pub type Hash = [u8; 32];

pub fn take<'a>(buf: &mut &'a [u8], n: usize) -> Result<&'a [u8]> {
    ensure!(buf.len() >= n, "truncated frame");
    let (out, rest) = buf.split_at(n);
    *buf = rest;
    Ok(out)
}
fn byte(buf: &mut &[u8]) -> Result<u8> {
    Ok(take(buf, 1)?[0])
}

#[derive(Clone, Copy)]
struct Answer {
    addr: Addr,
    root: RootHash,
    value: u64,
}
const PAGE: usize = 32;
// Sample the system allocator size class and account for every live page and pointer array.
// The published runs use macOS's system allocator. Linux uses glibc malloc_usable_size.
fn allocated<T>(ptr: *const T) -> usize {
    #[cfg(target_os = "macos")]
    unsafe {
        libc::malloc_size(ptr.cast())
    }
    #[cfg(target_os = "linux")]
    unsafe {
        libc::malloc_usable_size(ptr.cast_mut().cast())
    }
}
struct Slots<T: Copy> {
    pages: Vec<Option<Box<[Option<T>; PAGE]>>>,
    live_bytes: usize,
}
impl<T: Copy> Slots<T> {
    fn new(bytes: usize) -> Self {
        let sample = Box::new([None::<T>; PAGE]);
        let page_bytes = allocated(sample.as_ptr());
        let mut count = bytes / (size_of::<usize>() + page_bytes);
        loop {
            assert!(count > 0);
            let pages: Vec<Option<Box<[Option<T>; PAGE]>>> = vec![None; count];
            let live_bytes = allocated(pages.as_ptr());
            if live_bytes + count * page_bytes <= bytes {
                return Self { pages, live_bytes };
            }
            count = (bytes - live_bytes) / page_bytes;
        }
    }
    fn len(&self) -> usize {
        self.pages.len() * PAGE
    }
    fn get(&self, idx: usize) -> Option<T> {
        self.pages.get(idx / PAGE)?.as_ref()?[idx % PAGE]
    }
    fn set(&mut self, idx: usize, value: T) {
        let page = self.pages[idx / PAGE].get_or_insert_with(|| {
            let page = Box::new([None; PAGE]);
            self.live_bytes += allocated(page.as_ptr());
            page
        });
        page[idx % PAGE] = Some(value);
    }
    fn used(&self) -> usize {
        self.live_bytes
    }
}
fn write_slot(slot: usize, out: &mut Vec<u8>) {
    if slot < 32768 {
        out.extend((slot as u16 | 0x8000).to_be_bytes());
    } else {
        assert!(slot < (127 << 16));
        out.push((1 + (slot >> 16)) as u8);
        out.extend((slot as u16).to_be_bytes());
    }
}
fn read_slot(op: u8, r: &mut &[u8]) -> Result<usize> {
    if (1..128).contains(&op) {
        Ok(((op as usize - 1) << 16) | u16::from_be_bytes(take(r, 2)?.try_into()?) as usize)
    } else {
        ensure!(op >= 128);
        Ok(u16::from_be_bytes([op & 127, byte(r)?]) as usize)
    }
}
pub struct Cache {
    answers: Slots<Answer>,
    hashes: Slots<Hash>,
    pub hits: usize,
    pub references: usize,
}
impl Cache {
    pub fn new(limit: usize) -> Self {
        // Fixed packed arrays. Lower bound on remaining margin covers session id and map bucket.
        let room = limit.saturating_sub(512);
        let answers = Slots::new(room / 4);
        let hashes = Slots::new(room * 3 / 4);
        Self {
            answers,
            hashes,
            hits: 0,
            references: 0,
        }
    }
    pub fn dimensions(&self) -> (usize, usize) {
        (self.answers.len(), self.hashes.len())
    }
    pub fn reserved(&self) -> usize {
        256 + size_of::<Self>() + self.answers.used() + self.hashes.used()
    }
    fn slot(&self, key: &Addr) -> usize {
        u32::from_be_bytes(key[16..].try_into().unwrap()) as usize % self.answers.len()
    }
    fn entry(&self, key: &Addr) -> Option<Answer> {
        self.answers.get(self.slot(key)).filter(|a| a.addr == *key)
    }
    pub fn value(&self, key: &Addr, root: RootHash) -> Option<u64> {
        self.entry(key).filter(|a| a.root == root).map(|a| a.value)
    }
    pub fn remember(&mut self, addr: Addr, root: RootHash, value: u64) {
        let idx = self.slot(&addr);
        self.answers.set(idx, Answer { addr, root, value });
    }
    pub fn encode_keys(&self, keys: &[Addr], output: &mut Vec<u8>) {
        let mut bitmap = vec![0; keys.len().div_ceil(8)];
        let mut vals = Vec::new();
        for (i, key) in keys.iter().enumerate() {
            if self.entry(key).is_some() {
                bitmap[i / 8] |= 1 << (i % 8);
                write_slot(self.slot(key), &mut vals);
            } else {
                vals.extend_from_slice(key);
            }
        }
        if bitmap.len() + vals.len() < keys.len() * 20 {
            output.push(1);
            output.extend(bitmap);
            output.extend(vals);
        } else {
            output.push(0);
            for k in keys {
                output.extend(k);
            }
        }
    }
    pub fn decode_keys(&self, r: &mut &[u8], count: usize) -> Result<Vec<Addr>> {
        let flag = byte(r)?;
        ensure!(flag <= 1);
        let bitmap = if flag == 1 {
            take(r, count.div_ceil(8))?
        } else {
            &[]
        };
        (0..count)
            .map(|i| {
                if flag == 1 && (bitmap[i / 8] >> (i % 8)) & 1 == 1 {
                    let idx = read_slot(byte(r)?, r)?;
                    Ok(self
                        .answers
                        .get(idx)
                        .ok_or_else(|| anyhow::anyhow!("unbound key slot"))?
                        .addr)
                } else {
                    Ok(take(r, 20)?.try_into()?)
                }
            })
            .collect()
    }
    fn chunk_slot(&self, data: &Hash) -> usize {
        u32::from_be_bytes(data[..4].try_into().unwrap()) as usize % self.hashes.len()
    }
    fn chunk_out(&mut self, r: &mut &[u8], out: &mut Vec<u8>) -> Result<()> {
        let h: Hash = take(r, 32)?.try_into()?;
        let slot = self.chunk_slot(&h);
        if self.hashes.get(slot) == Some(h) {
            write_slot(slot, out);
            self.references += 1;
        } else {
            self.hashes.set(slot, h);
            out.push(0);
            out.extend(h);
        }
        Ok(())
    }
    fn chunk_in(&mut self, r: &mut &[u8], out: &mut Vec<u8>) -> Result<()> {
        let op = byte(r)?;
        if op == 0 {
            let hash: Hash = take(r, 32)?.try_into()?;
            let slot = self.chunk_slot(&hash);
            self.hashes.set(slot, hash);
            out.extend(hash);
        } else {
            let slot = read_slot(op, r)?;
            out.extend(
                self.hashes
                    .get(slot)
                    .ok_or_else(|| anyhow::anyhow!("unbound proof slot"))?,
            );
        }
        Ok(())
    }
    pub fn pack_proof(
        &mut self,
        raw: &[u8],
        value: &[u8],
        key: &Addr,
        out: &mut Vec<u8>,
    ) -> Result<()> {
        let mut r = raw;
        let leaf = byte(&mut r)?;
        if !value.is_empty() {
            ensure!(
                leaf == 1
                    && take(&mut r, 32)? == Sha256::digest(key).as_slice()
                    && take(&mut r, 32)? == Sha256::digest(value).as_slice()
            );
            out.push(2);
        } else {
            ensure!(leaf <= 1);
            out.push(leaf);
            if leaf == 1 {
                for _ in 0..2 {
                    self.chunk_out(&mut r, out)?;
                }
            }
        }
        let levels = u32::from_le_bytes(take(&mut r, 4)?.try_into()?);
        ensure!(levels <= 256);
        out.extend((levels as u16).to_be_bytes());
        for _ in 0..levels {
            let kind = byte(&mut r)?;
            ensure!(kind <= 2);
            out.push(kind);
            if kind > 0 {
                for _ in 0..2 {
                    self.chunk_out(&mut r, out)?;
                }
            }
        }
        ensure!(r.is_empty());
        Ok(())
    }
    pub fn unpack_proof(&mut self, r: &mut &[u8], value: &[u8], key: &Addr) -> Result<Vec<u8>> {
        let mut out = Vec::new();
        let leaf = byte(r)?;
        ensure!(leaf <= 2);
        if leaf == 2 {
            ensure!(!value.is_empty());
            out.push(1);
            out.extend(Sha256::digest(key));
            out.extend(Sha256::digest(value));
        } else {
            out.push(leaf);
            if leaf == 1 {
                for _ in 0..2 {
                    self.chunk_in(r, &mut out)?;
                }
            }
        }
        let levels = u16::from_be_bytes(take(r, 2)?.try_into()?);
        ensure!(levels <= 256);
        out.extend((levels as u32).to_le_bytes());
        for _ in 0..levels {
            let kind = byte(r)?;
            ensure!(kind <= 2);
            out.push(kind);
            if kind > 0 {
                for _ in 0..2 {
                    self.chunk_in(r, &mut out)?;
                }
            }
        }
        Ok(out)
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use jmt::{mock::MockTreeStore, KeyHash, Sha256Jmt};

    #[test]
    fn borsh_frames_survive_literal_and_cached_transport() -> Result<()> {
        let store = MockTreeStore::default();
        let tree = Sha256Jmt::new(&store);
        let (_, batch) = tree.put_value_set(
            (1..=12).map(|i| (KeyHash::with::<Sha256>([i; 20]), Some(vec![i]))),
            0,
        )?;
        store.write_tree_update_batch(batch)?;
        for budget in [64 << 10, 1 << 20, 32 << 20] {
            let mut server = Cache::new(budget);
            let mut client = Cache::new(budget);
            for _ in 0..2 {
                for i in 1..=24 {
                    let key = [i; 20];
                    let (value, proof) = tree.get_with_proof(KeyHash::with::<Sha256>(key), 0)?;
                    let raw = borsh::to_vec(&proof)?;
                    let data = value.as_deref().unwrap_or_default();
                    let mut wire = Vec::new();
                    server.pack_proof(&raw, data, &key, &mut wire)?;
                    let mut reader = wire.as_slice();
                    assert_eq!(client.unpack_proof(&mut reader, data, &key)?, raw);
                    assert!(reader.is_empty());
                }
            }
            assert!(server.references > 0 && client.reserved() <= budget);
        }
        Ok(())
    }
}
