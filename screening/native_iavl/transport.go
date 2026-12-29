package main

import (
	"bytes"
	"crypto/hmac"
	"crypto/sha256"
	"encoding/binary"
	"math/bits"
	"unsafe"

	"github.com/cosmos/iavl"
	ics "github.com/cosmos/ics23/go"
)

type addr [20]byte
type digest [32]byte
type pos [12]byte
type answer struct {
	K     addr
	R     digest
	Valid bool
	V     uint64
}
type step struct {
	S      digest
	Meta   [30]byte
	L, Dir byte
}

const answers = 63 * 64
const steps = 191 * 64

type cache struct {
	A           [answers / 64]*[64]answer
	O           [steps / 64]*[64]step
	Pages, H, R int
}

func must(b bool) {
	if !b {
		panic("invalid replay or proof frame")
	}
}
func ck(e error) {
	if e != nil {
		panic(e)
	}
}
func get[T any](v T, e error) T { ck(e); return v }
func (c *cache) size() int {
	// Both page types are exactly one 4096-byte Go allocator size class.
	// 4096 also generously covers this struct, session key and map bookkeeping.
	must(unsafe.Sizeof([64]answer{}) == 4096 && unsafe.Sizeof([64]step{}) == 4096 && unsafe.Sizeof(*c) < 3072)
	return 4096 * (1 + c.Pages)
}
func slot(k addr) int { return int(binary.BigEndian.Uint32(k[16:])) % answers }
func (c *cache) ans(i int) answer {
	if i >= answers || c.A[i/64] == nil {
		return answer{}
	}
	return c.A[i/64][i%64]
}
func (c *cache) entry(k addr) answer {
	a := c.ans(slot(k))
	if a.Valid && a.K == k {
		return a
	}
	return answer{}
}
func (c *cache) remember(k addr, r digest, v uint64) {
	i := slot(k)
	if c.A[i/64] == nil {
		c.A[i/64] = new([64]answer)
		c.Pages++
	}
	c.A[i/64][i%64] = answer{k, r, true, v}
}
func (c *cache) step(i int) step {
	must(i < steps)
	if c.O[i/64] == nil {
		return step{}
	}
	return c.O[i/64][i%64]
}
func (c *cache) save(s step) {
	i := int(binary.BigEndian.Uint32(s.S[:4])) % steps
	if c.O[i/64] == nil {
		c.O[i/64] = new([64]step)
		c.Pages++
	}
	c.O[i/64][i%64] = s
}

type frame []byte

func (f *frame) take(n int) []byte {
	must(n >= 0 && n <= len(*f))
	b := (*f)[:n:n]
	*f = (*f)[n:]
	return b
}
func (f *frame) b() byte       { return f.take(1)[0] }
func (f *frame) field() []byte { return f.take(int(f.b())) }
func field(w, b []byte) []byte {
	must(len(b) < 256)
	w = append(w, byte(len(b)))
	return append(w, b...)
}
func u16(w []byte, n int) []byte {
	must(n >= 0 && n <= 65535)
	return binary.BigEndian.AppendUint16(w, uint16(n))
}
func (f *frame) ref() int { return int(binary.BigEndian.Uint16(f.take(2))) }
func val(n uint64) []byte {
	b := binary.BigEndian.AppendUint64(nil, n)
	return b[bits.LeadingZeros64(n)/8:]
}
func num(b []byte) uint64 {
	must(len(b) <= 8 && (len(b) == 0 || b[0] != 0))
	var n uint64
	for _, x := range b {
		n = n<<8 | uint64(x)
	}
	return n
}

func request(q query, c *cache) []byte {
	w := u16(append([]byte(nil), q.P[:]...), len(q.K))
	bm := make([]byte, (len(q.K)+7)/8)
	var keys []byte
	for j, k := range q.K {
		if c.entry(k).Valid {
			bm[j/8] |= 1 << uint(j%8)
			keys = u16(keys, slot(k))
		} else {
			keys = append(keys, k[:]...)
		}
	}
	if len(bm)+len(keys) < 20*len(q.K) {
		w = append(w, 1)
		w = append(w, bm...)
		return append(w, keys...)
	}
	w = append(w, 0)
	for _, k := range q.K {
		w = append(w, k[:]...)
	}
	return w
}
func readReq(buf []byte, c *cache) (pos, []addr) {
	f := frame(buf)
	p := pos(f.take(12))
	n := f.ref()
	must(n > 0 && n < 256)
	ks := make([]addr, n)
	flag := f.b()
	must(flag <= 1)
	var bm []byte
	if flag == 1 {
		bm = f.take((n + 7) / 8)
	}
	for i := range ks {
		if flag == 1 && bm[i/8]&(1<<uint(i%8)) != 0 {
			a := c.ans(f.ref())
			must(a.Valid)
			ks[i] = a.K
		} else {
			ks[i] = addr(f.take(20))
		}
	}
	must(len(f) == 0)
	return p, ks
}

// Preserve all IAVL inner operation bytes, stripping only fixed IAVL separators.
// Same digest AND metadata: send short reference. Same digest with a new version:
// send the metadata and a digest reference. Otherwise send the digest once.
func toStep(op *ics.InnerOp) step {
	must(op.Hash == ics.HashOp_SHA256)
	s := step{}
	m := op.Prefix
	if len(op.Suffix) > 0 {
		must(len(op.Suffix) == 33 && op.Suffix[0] == 32 && m[len(m)-1] == 32)
		s.S = digest(op.Suffix[1:])
		m = m[:len(m)-1]
	} else {
		must(len(m) >= 34 && m[len(m)-34] == 32 && m[len(m)-1] == 32)
		s.Dir = 1
		s.S = digest(m[len(m)-33 : len(m)-1])
		m = m[:len(m)-34]
	}
	must(len(m) > 0 && len(m) <= 30)
	s.L = byte(len(m))
	copy(s.Meta[:], m)
	return s
}
func toOp(s step) *ics.InnerOp {
	p := append([]byte(nil), s.Meta[:s.L]...)
	p = append(p, 32)
	op := &ics.InnerOp{Hash: ics.HashOp_SHA256}
	if s.Dir == 1 {
		p = append(p, s.S[:]...)
		p = append(p, 32)
	} else {
		op.Suffix = append([]byte{32}, s.S[:]...)
	}
	op.Prefix = p
	return op
}
func (c *cache) packStep(w []byte, s step) []byte {
	i := int(binary.BigEndian.Uint32(s.S[:4])) % steps
	old := c.step(i)
	if old == s {
		c.R++
		return u16(w, i|32768)
	}
	h := s.L | (s.Dir << 5)
	c.save(s)
	if old.L != 0 && old.S == s.S {
		c.R++
		w = append(w, h|64)
		w = append(w, s.Meta[:s.L]...)
		return u16(w, i)
	}
	w = append(w, h)
	w = append(w, s.Meta[:s.L]...)
	return append(w, s.S[:]...)
}
func (c *cache) unpackStep(f *frame) step {
	h := f.b()
	if h&128 != 0 {
		i := int(h&127)<<8 | int(f.b())
		s := c.step(i)
		must(s.L > 0)
		return s
	}
	s := step{L: h & 31, Dir: (h >> 5) & 1}
	must(s.L > 0 && s.L <= 30)
	copy(s.Meta[:], f.take(int(s.L)))
	if h&64 != 0 {
		old := c.step(f.ref())
		must(old.L > 0)
		s.S = old.S
	} else {
		s.S = digest(f.take(32))
	}
	c.save(s)
	return s
}
func (c *cache) packExist(w []byte, e *ics.ExistenceProof, neighbor bool) []byte {
	if neighbor {
		must(len(e.Key) == 20)
		w = append(w, e.Key...)
	}
	w = field(w, e.Value)
	l := e.Leaf
	must(l.Hash == ics.HashOp_SHA256 && l.PrehashKey == ics.HashOp_NO_HASH && l.PrehashValue == ics.HashOp_SHA256 && l.Length == ics.LengthOp_VAR_PROTO)
	w = field(w, l.Prefix)
	must(len(e.Path) < 256)
	w = append(w, byte(len(e.Path)))
	for _, op := range e.Path {
		w = c.packStep(w, toStep(op))
	}
	return w
}
func (c *cache) unpackExist(f *frame, k []byte, neighbor bool) *ics.ExistenceProof {
	if neighbor {
		k = f.take(20)
	}
	e := &ics.ExistenceProof{Key: k, Value: f.field()}
	must(len(e.Value) > 0)
	e.Leaf = &ics.LeafOp{Hash: ics.HashOp_SHA256, PrehashValue: ics.HashOp_SHA256, Length: ics.LengthOp_VAR_PROTO, Prefix: f.field()}
	n := int(f.b())
	for i := 0; i < n; i++ {
		e.Path = append(e.Path, toOp(c.unpackStep(f)))
	}
	return e
}

var domain = []byte("binding-v1:10:0x00000000fc6c5f01fc30151999387bb99a9f489b/iavl-ics23-v1")

func tag(b []byte) []byte {
	m := hmac.New(sha256.New, []byte("benchmark-only-independent-publisher-key"))
	m.Write(domain)
	m.Write(b)
	return m.Sum(nil)
}
func response(buf []byte, c *cache, t *iavl.ImmutableTree, r digest, expected pos) []byte {
	p, ks := readReq(buf, c)
	must(p == expected)
	w := append([]byte(nil), p[:]...)
	w = append(w, r[:]...)
	w = append(w, tag(w)...)
	for _, k := range ks {
		if a := c.entry(k); a.Valid && a.R == r {
			w = append(w, 1)
			c.H++
			continue
		}
		pr := get(t.GetProof(k[:]))
		var n uint64
		if e := pr.GetExist(); e != nil {
			must(bytes.Equal(e.Key, k[:]))
			w = append(w, 0)
			w = c.packExist(w, e, false)
			n = num(e.Value)
		} else {
			x := pr.GetNonexist()
			must(x != nil && bytes.Equal(x.Key, k[:]))
			var mask byte
			if x.Left != nil {
				mask |= 2
			}
			if x.Right != nil {
				mask |= 4
			}
			must(mask != 0)
			w = append(w, mask)
			if x.Left != nil {
				w = c.packExist(w, x.Left, true)
			}
			if x.Right != nil {
				w = c.packExist(w, x.Right, true)
			}
		}
		c.remember(k, r, n)
	}
	return w
}
func receive(q query, buf []byte, c *cache) []uint64 {
	f := frame(buf)
	hdr := f.take(44)
	must(pos(hdr[:12]) == q.P && hmac.Equal(tag(hdr), f.take(32)))
	r := digest(hdr[12:])
	vs := make([]uint64, len(q.K))
	for i, k := range q.K {
		m := f.b()
		if m == 1 {
			a := c.entry(k)
			must(a.Valid && a.R == r)
			vs[i] = a.V
			continue
		}
		if m == 0 {
			e := c.unpackExist(&f, k[:], false)
			pr := &ics.CommitmentProof{Proof: &ics.CommitmentProof_Exist{Exist: e}}
			must(ics.VerifyMembership(ics.IavlSpec, r[:], pr, k[:], e.Value))
			vs[i] = num(e.Value)
		} else {
			must(m == 2 || m == 4 || m == 6)
			x := &ics.NonExistenceProof{Key: k[:]}
			if m&2 != 0 {
				x.Left = c.unpackExist(&f, nil, true)
			}
			if m&4 != 0 {
				x.Right = c.unpackExist(&f, nil, true)
			}
			pr := &ics.CommitmentProof{Proof: &ics.CommitmentProof_Nonexist{Nonexist: x}}
			must(ics.VerifyNonMembership(ics.IavlSpec, r[:], pr, k[:]))
		}
		c.remember(k, r, vs[i])
	}
	must(len(f) == 0)
	return vs
}
