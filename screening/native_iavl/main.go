package main

import (
	"bufio"
	"crypto/sha256"
	"encoding/binary"
	"encoding/hex"
	"encoding/json"
	"flag"
	"fmt"
	"github.com/cosmos/iavl"
	"github.com/cosmos/iavl/db"
	"os"
	"strconv"
	"strings"
	"syscall"
)

type pair struct {
	k addr
	v uint64
}
type query struct {
	P pos
	C addr
	K []addr
	V []uint64
}
type event struct {
	w []pair
	q query
}

func dec(s string, n int) []byte { b := get(hex.DecodeString(s)); must(len(b) == n); return b }
func readInput(path string) ([]pair, []event) {
	fd := get(os.Open(path))
	defer fd.Close()
	var initial []pair
	var ev []event
	sc := bufio.NewScanner(fd)
	for sc.Scan() {
		a := strings.Split(sc.Text(), "\t")
		switch a[0] {
		case "I":
			must(len(ev) == 0 && len(a) == 3)
			initial = append(initial, pair{addr(dec(a[1], 20)), get(strconv.ParseUint(a[2], 10, 64))})
		case "W", "Q":
			var e event
			str := a[len(a)-1]
			if a[0] == "Q" {
				must(len(a) == 5)
				e.q.P = pos(dec(a[1], 12))
				e.q.C = addr(dec(a[2], 20))
			} else {
				must(len(a) == 2)
			}
			for _, part := range strings.Split(str, ",") {
				k, v, ok := strings.Cut(part, "=")
				must(ok)
				p := pair{addr(dec(k, 20)), get(strconv.ParseUint(v, 10, 64))}
				if a[0] == "Q" {
					e.q.K = append(e.q.K, p.k)
					e.q.V = append(e.q.V, p.v)
				} else {
					e.w = append(e.w, p)
				}
			}
			ev = append(ev, e)
		default:
			panic("unknown input")
		}
	}
	ck(sc.Err())
	return initial, ev
}
func ticks() int64 {
	var r syscall.Rusage
	ck(syscall.Getrusage(syscall.RUSAGE_SELF, &r))
	return r.Utime.Nano() + r.Stime.Nano()
}
func changes(t *iavl.MutableTree, ws []pair) {
	for _, p := range ws {
		if p.v == 0 {
			_, _, e := t.Remove(p.k[:])
			ck(e)
		} else {
			_, e := t.Set(p.k[:], val(p.v))
			ck(e)
		}
	}
}
func commit(t *iavl.MutableTree) (digest, *iavl.ImmutableTree) {
	r, v, e := t.SaveVersion()
	ck(e)
	return digest(r), get(t.GetImmutable(v))
}

type session struct{ server, client cache }

func main() {
	input := flag.String("input", "", "frozen TSV")
	ledger := flag.String("ledger", "", "per-query CSV")
	flag.Parse()
	must(*input != "" && *ledger != "")
	ini, events := readInput(*input)
	file := get(os.Create(*ledger))
	w := bufio.NewWriter(file)
	fmt.Fprintln(w, "index,position,day,request_B,reply_B,query_cpu_ns")
	start := ticks()
	tree := iavl.NewMutableTree(db.NewMemDB(), 10000, true, iavl.NewNopLogger())
	changes(tree, ini)
	r, snapshot := commit(tree)
	first := r
	init := ticks() - start
	sessions := map[addr]*session{}
	epoch := 0
	var updateCPU, queryCPU int64
	var writes, reads, keys, present, reqB, repB, peak, hits, refs int
	ah := sha256.New()
	rh := sha256.New()
	accumulate := func() {
		for _, s := range sessions {
			peak = max(peak, s.client.size())
			hits += s.server.H
			refs += s.server.R
		}
	}
	for _, e := range events {
		if e.w != nil {
			st := ticks()
			changes(tree, e.w)
			r, snapshot = commit(tree)
			updateCPU += ticks() - st
			writes++
			continue
		}
		q := e.q
		st := ticks()
		block := binary.BigEndian.Uint32(q.P[:4])
		must(block >= 112034650)
		day := int((block - 112034650) / 43200)
		must(day >= epoch)
		if epoch != day {
			accumulate()
			sessions = map[addr]*session{}
			epoch = day
		}
		s := sessions[q.C]
		if s == nil {
			s = new(session)
			sessions[q.C] = s
		}
		req := request(q, &s.client)
		resp := response(req, &s.server, snapshot, r, q.P)
		values := receive(q, resp, &s.client)
		elapsed := ticks() - st
		queryCPU += elapsed
		reqB += len(req)
		repB += len(resp)
		reads++
		keys += len(q.K)
		must(len(q.K) < 256)
		ah.Write(q.P[:])
		ah.Write([]byte{byte(len(q.K))})
		rh.Write(q.P[:])
		rh.Write(r[:])
		for j, k := range q.K {
			must(values[j] == q.V[j])
			ah.Write(k[:])
			ah.Write(binary.BigEndian.AppendUint64(nil, values[j]))
			if values[j] != 0 {
				present++
			}
		}
		fmt.Fprintf(w, "%d,%x,%d,%d,%d,%d\n", reads, q.P, day, len(req), len(resp), elapsed)
	}
	accumulate()
	ck(w.Flush())
	ck(file.Close())
	must(peak <= 1<<20)
	ck(json.NewEncoder(os.Stdout).Encode(map[string]any{"queries": reads, "key_reads": keys, "write_groups": writes, "present": present, "request_B": reqB, "reply_B": repB, "bytes": reqB + repB, "init_ns": init, "updates_ns": updateCPU, "query_ns": queryCPU, "total_ns": init + updateCPU + queryCPU, "peak_client_B": peak, "exact_hits": hits, "op_refs": refs, "answer_digest": hex.EncodeToString(ah.Sum(nil)), "root_digest": hex.EncodeToString(rh.Sum(nil)), "initial_root": hex.EncodeToString(first[:]), "final_root": hex.EncodeToString(r[:])}))
}
