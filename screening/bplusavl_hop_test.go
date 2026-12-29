//go:build integration

// Copy into the pinned upstream bplusavl package; run with -tags=integration.
// This checks upstream code on Hop values, not a cross-language speed contest.
package bplusavl

import (
 "bytes"
 "encoding/csv"
 "encoding/hex"
 "encoding/json"
 "os"
 "strings"
 "testing"
 "time"
)

func TestHopRealData(t *testing.T) {
 f, err := os.Open(os.Getenv("HOP_CSV")); if err != nil { t.Fatal(err) }; defer f.Close()
 rows, err := csv.NewReader(f).ReadAll(); if err != nil { t.Fatal(err) }
 keys, values := make([][]byte,len(rows)-1),make([][]byte,len(rows)-1)
 for i,row := range rows[1:] {
  keys[i],err=hex.DecodeString(strings.TrimPrefix(row[0],"0x")); if err!=nil || len(keys[i])!=20 {t.Fatal("invalid key",i,err)}
  values[i],err=json.Marshal(row[1:]); if err!=nil {t.Fatal(err)}
 }
 output:=[]map[string]interface{}{}
 for _,width:=range []int32{64,256} {
  started:=time.Now(); tree:=NewIAVL(width,20)
  for i,key:=range keys {tree.Set(key,values[i])}
  buildMs:=float64(time.Since(started).Nanoseconds())/1e6
  root:=tree.GetRootHash(); chunks:=tree.GetNumberOfChunks()
  var proofBytes,chunkBytes,records int
  started=time.Now()
  for i:=0;i<chunks;i++ {
   p,node,e:=tree.GetChunkProof(i); if e!=nil {t.Fatal(e)}
   if !bytes.Equal(p.ValidateProof(node.GetLeafHash()),root) {t.Fatalf("chunk proof failed %d",i)}
   bad:=append([]byte(nil),node.GetLeafHash()...);bad[0]^=1
   if bytes.Equal(p.ValidateProof(bad),root) {t.Fatal("altered chunk hash accepted")}
   var proof,body bytes.Buffer
   if e=p.SerializeProof(&proof);e!=nil {t.Fatal(e)}
   if e=tree.SerializeLeafChunk(i,&body);e!=nil {t.Fatal(e)}
   proofBytes+=proof.Len();chunkBytes+=body.Len();records+=int(node.GetChunkSize())
  }
  chunkMs:=float64(time.Since(started).Nanoseconds())/1e6
  if records!=len(keys) {t.Fatalf("record count %d != %d",records,len(keys))}
  sampled:=0
  for i:=0;i<len(keys);i+=143 {
   p,e:=tree.GetElementProof(keys[i]);if e!=nil {t.Fatal(e)}
   if !bytes.Equal(p.ValidateProof(keys[i],values[i]),root) {t.Fatal("element proof failed",i)}
   bad:=append([]byte(nil),values[i]...);bad[0]^=1
   if bytes.Equal(p.ValidateProof(keys[i],bad),root) {t.Fatal("altered value accepted")};sampled++
  }
  output=append(output,map[string]interface{}{"records":len(keys),"chunk_limit":width,"chunks":chunks,"build_ms":buildMs,"chunk_serialize_verify_ms":chunkMs,"chunk_serialized_bytes":chunkBytes,"chunk_proofs_bytes":proofBytes,"element_proofs_checked":sampled,"all_chunk_proofs_checked":true,"altered_hashes_rejected":true,"root_hex":hex.EncodeToString(root)})
 }
 encoded,err:=json.MarshalIndent(output,"","  ");if err!=nil {t.Fatal(err)}
 if err=os.WriteFile(os.Getenv("HOP_RESULT"),encoded,0644);err!=nil {t.Fatal(err)}
}
