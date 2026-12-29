package main

import (
	"bytes"
	"github.com/cosmos/iavl"
	"github.com/cosmos/iavl/db"
	ics "github.com/cosmos/ics23/go"
	"testing"
)

func reject(t *testing.T, fn func()) {
	t.Helper()
	defer func() {
		if recover() == nil {
			t.Fatal("unverified frame accepted")
		}
	}()
	fn()
}
func TestWireAndTamper(t *testing.T) {
	tr := iavl.NewMutableTree(db.NewMemDB(), 100, true, iavl.NewNopLogger())
	q := query{P: pos{1}}
	for i := 1; i <= 16; i++ {
		k := addr{19: byte(i * 2)}
		changes(tr, []pair{{k, uint64(i)}})
	}
	r, view := commit(tr)
	// Test lossless reconstruction of real neighbors including both one-sided boundaries.
	var enc, recv cache
	for i := 1; i <= 34; i++ {
		k := addr{19: byte(i)}
		p := get(view.GetProof(k[:]))
		var paths []*ics.ExistenceProof
		if e := p.GetExist(); e != nil {
			paths = append(paths, e)
		} else {
			a := p.GetNonexist()
			paths = []*ics.ExistenceProof{a.Left, a.Right}
		}
		for _, path := range paths {
			if path == nil {
				continue
			}
			buf := enc.packExist(nil, path, true)
			f := frame(buf)
			round := recv.unpackExist(&f, nil, true)
			if len(f) != 0 || !bytes.Equal(get(path.Marshal()), get(round.Marshal())) {
				t.Fatal("native witness changed")
			}
		}
	}
	if enc.R == 0 {
		t.Fatal("no reused witness components")
	}
	q.K = []addr{{19: 6}, {19: 9}}
	if err := get(view.GetProof(q.K[1][:])).GetNonexist().Verify(ics.IavlSpec, r[:], q.K[1][:]); err != nil {
		t.Fatal(err)
	}
	var a, b cache
	req := request(q, &a)
	resp := response(req, &b, view, r, q.P)
	if v := receive(q, resp, &a); v[0] != 3 || v[1] != 0 {
		t.Fatal(v)
	}
	// Signed position, authentication tag, membership data and absent neighbor must all be bound.
	for _, i := range []int{0, 45, 78, len(resp) - 1} {
		bad := append([]byte(nil), resp...)
		bad[i] ^= 1
		reject(t, func() { receive(q, bad, new(cache)) })
	}
	again := response(request(q, &a), &b, view, r, q.P)
	if b.H != 2 || len(again) != 78 {
		t.Fatal("cache hit not taken")
	}
	reject(t, func() { receive(q, again, new(cache)) })
	changes(tr, []pair{{addr{19: 6}, 8}})
	r2, view2 := commit(tr)
	forged := append([]byte(nil), again...)
	copy(forged[12:44], r2[:])
	copy(forged[44:76], tag(forged[:44]))
	reject(t, func() { receive(q, forged, &a) })
	good := response(request(q, &a), &b, view2, r2, q.P)
	if vals := receive(q, good, &a); vals[0] != 8 || vals[1] != 0 {
		t.Fatal(vals)
	}
}
