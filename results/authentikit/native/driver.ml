module P = Prover_rev.Prover_rev
module V = Verifier.Verifier
module MP = Merkle.Merkle(P)(Merkle.Merkle_retrieve_prover)
module MV = Merkle.Merkle(V)(Merkle.Merkle_retrieve_verifier)
module BP = Prover_buf.Prover_buf
module BV = Verifier_buf.Verifier_buf
module MBP = Merkle.Merkle(BP)(Merkle.Merkle_retrieve_prover)
module MBV = Merkle.Merkle(BV)(Merkle.Merkle_retrieve_verifier)
let path k = List.init 8 (fun d -> if (k land (128 lsr d))=0 then Merkle.Path.Lp else Merkle.Path.Rp)
let paths = Array.init 256 path
let active = ref false
let node = Array.make 512 None
let get i = Option.get node.(i)
let put i t = node.(i) <- Some t
let parent i = put i (MP.make_branch (get (i*2)) (get (i*2+1)))
let root () = P.get_hash (get 1)
let init leaves =
  Array.iteri (fun k x -> put (256+k) (MP.make_leaf x)) leaves;
  for k=255 downto 1 do parent k done; active := true; root ()
let update xs =
  List.iter (fun (k,x) ->
    let i = ref (256+k) in put !i (MP.make_leaf x);
    while !i>1 do i:= !i/2; parent !i done) xs;
  root ()
let ic = stdin and oc = stdout
let u8 () = input_byte ic
let u16 () = let a=u8 () in (a lsl 8) lor u8 ()
let i32 () = input_binary_int ic
let bytes n = really_input_string ic n
let batch f = List.init (u16 ()) (fun _ -> f ())
let buf_sessions = Hashtbl.create 16
let session sid = match Hashtbl.find_opt buf_sessions sid with
| Some o -> o
| None -> let o=(ref Utils.SSet.empty,ref Utils.SMap.empty,Queue.create (),Queue.create ()) in Hashtbl.add buf_sessions sid o; o
let put32 b n = Buffer.add_int32_be b (Int32.of_int n)
let pack xs =
  let b=Buffer.create 512 in
  List.iter(fun s->put32 b (String.length s); Buffer.add_string b s) xs;
  Buffer.contents b
let unpacked_shards s = List.init (String.length s) (fun i->paths.(Char.code s.[i]))
let read_paths () = let n=u16 () in if n=0 || n>256 then failwith "invalid shard count";
  unpacked_shards(bytes n)
let read_proofs () = batch(fun () -> let n=i32 () in if n<0 || n>1000000 then failwith "bad IPC size"; bytes n)
let leaves xs = match xs with
| Some vs when List.for_all (function Some v->String.length v=32|None->false) vs ->
    String.concat "" (List.map Option.get vs)
| _ -> invalid_arg "proof rejected"
(* The two checked-in upstream Provers expose different abstract OCaml types
   for the same representation. Instead of a cast, reconstruct a BP directory
   with its own public constructors ONLY in a buffered-arm process. *)
let bnodes = Array.make 512 None
let bg i = Option.get bnodes.(i)
let bp i = bnodes.(i)<-Some(MBP.make_branch (bg (i*2)) (bg (i*2+1)))
let binit leaves = Array.iteri(fun k x->bnodes.(k+256)<-Some(MBP.make_leaf x)) leaves;
  for k=255 downto 1 do bp k done; active:=true;BP.get_hash(bg 1)
let bupdate xs = List.iter(fun(k,x)->let i=ref(k+256) in bnodes.(!i)<-Some(MBP.make_leaf x);
  while !i>1 do i:= !i/2;bp !i done) xs; BP.get_hash(bg 1)
let buffered = ref false
let do_cmd = function
| 'I' | 'B' as c -> let a=Array.init 256 (fun _->bytes 32) in fun () ->
  Hashtbl.clear buf_sessions; buffered:= c='B'; if !buffered then binit a else init a
| 'U' -> let xs=batch(fun()->let k=u8 () in let v=bytes 32 in k,v) in fun () -> if !buffered then bupdate xs else update xs
| 'P' -> let ps=read_paths () in fun () -> let proofs,_=P.run (MP.retrieve_list_magic ps (get 1)) in pack proofs
| 'V' -> let h=bytes 32 in let ps=read_paths () in let ws=read_proofs () in fun () ->
  if List.length ps <> List.length ws then invalid_arg "proof count";
  leaves (V.run (MV.retrieve_list_magic ps h) ws)
| 'G' -> let sid=i32 () in let trim=i32 () in let ps=read_paths () in fun () ->
  let tx,_,order,_=session sid in
  for _=1 to trim do tx:=Utils.SSet.remove (Queue.take order) !tx done;
  Utils.inserts := [];
  let cache,proofs,_=BP.run_in !tx (MBP.retrieve_list ps (bg 1)) in
  tx:=cache;
  List.iter(fun k->Queue.add k order)(List.rev !Utils.inserts); Utils.inserts:=[];
  pack proofs
| 'W' -> let sid=i32 () in let trim=i32 () in let h=bytes 32 in let ps=read_paths () in let ws=read_proofs () in fun () ->
  let _,rx,_,order=session sid in
  for _=1 to trim do rx:=Utils.SMap.remove (Queue.take order) !rx done;
  Utils.inserts:=[];
  (match BV.run_in !rx (MBV.retrieve_list ps h) ws with
  | Some(cache,vs)->let checked=leaves(Some vs) in rx:=cache;
    List.iter(fun k->Queue.add k order)(List.rev !Utils.inserts);
    Utils.inserts:=[];checked
  | None->Utils.inserts:=[];invalid_arg "proof rejected")
| 'R' -> let sid=i32 () in fun () -> Hashtbl.remove buf_sessions sid; ""
| 'D' -> (fun () -> Hashtbl.clear buf_sessions; "")
| _ -> failwith "invalid IPC opcode"
let () = try while true do
  let c = input_char ic in
  let f=do_cmd c in
  let t=Sys.time () in
  let ok,payload=try true,f() with Invalid_argument _ | Failure _ | Not_found -> false,"rejected" in
  let us=int_of_float ((Sys.time() -. t)*.1e6+.0.5) in
  output_byte oc (if ok then 1 else 0); output_binary_int oc us;
  output_binary_int oc (String.length payload); output_string oc payload; flush oc
done with End_of_file -> ()
