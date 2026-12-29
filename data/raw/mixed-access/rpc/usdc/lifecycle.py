"""Reconstruct USDC pause-list membership by EVM log position. Run from this directory."""
from pathlib import Path
import json
TOKEN='0xa0b86991c6218b36c1d19d4a2e9eb0ce3606eb48'
def quantity(value):
    return int(value[2:] or '0',16)
def position(r):
    return (r['block'],r['tx_index'],r['log_index'])
def main():
    updates=[]
    canonical=json.loads(Path('canonical-events.json').read_text())
    signatures=[json.loads(Path(f'0-{i}.json').read_text())['result'][0]['topics'][0] for i in (0,1)]
    for sig,add in zip(signatures,(True,False)):
        for entry in (r for r in canonical if r['topics'][0]==sig):
            topics=entry['topics']; assert len(topics)==2 and topics[1].startswith('0x'+'0'*24)
            updates.append(dict(block=quantity(entry['blockNumber']),tx_index=quantity(entry['transactionIndex']),
                log_index=quantity(entry['logIndex']),tx=entry['transactionHash'],address='0x'+topics[1][-40:],add=add,origin='event'))
    upgrades=json.loads(Path('0-2.json').read_text())['result']
    v21=next(r for r in upgrades if quantity(r['blockNumber'])==12317814)
    # The V2.1 upgrader performs an internal blacklist(this) after upgrading the proxy.
    # Check the same proxy state either side of the upgrade in archive-calls.json.
    updates.append(dict(block=12317814,tx_index=quantity(v21['transactionIndex']),log_index=quantity(v21['logIndex']),
        tx=v21['transactionHash'],address=TOKEN,add=True,origin='v21_initialize_self'))
    updates.sort(key=position)
    assert len({position(r) for r in updates})==len(updates)
    state=set();snapshot=None;within=[]
    for r in updates:
        if r['block']>23264565:break
        if r['block']>22606142 and snapshot is None:snapshot=sorted(state)
        before=r['address'] in state
        if r['add']:state.add(r['address'])
        else:state.discard(r['address'])
        r['changed']=before!=r['add']
        if r['block']>22606142:within.append(r)
    assert snapshot is not None
    upgrade=next(r for r in upgrades if quantity(r['blockNumber'])==18963716)
    trace=json.loads(Path('migration.trace.json').read_text())
    init=next(r for r in trace if r['traceAddress']==[16])
    assert init['action']['to']==TOKEN and init['action']['input'].startswith('0x430239b4')
    payload=bytes.fromhex(init['action']['input'][10:])
    offset=int.from_bytes(payload[:32],'big');count=int.from_bytes(payload[offset:offset+32],'big')
    addresses=['0x'+payload[offset+32+i*32:offset+64+i*32][-20:].hex() for i in range(count)]
    old=set()
    for event in updates:
        if (event['block'],event['tx_index']) >= (18963716,quantity(upgrade['transactionIndex'])):break
        if event['add']:old.add(event['address'])
        else:old.discard(event['address'])
    assert old == set(addresses)|{TOKEN} and TOKEN not in addresses and len(addresses)==len(set(addresses))
    Path('migration-audit.json').write_text(json.dumps(dict(block=18963716,tx=upgrade['transactionHash'],
        prior_event_state_including_proxy=len(old),migrated_from_calldata=addresses,
        additional_self=TOKEN,identical_active_sets=True),indent=2)+'\n')
    assert json.loads(Path('deployment.json').read_text())['block_number']>=6000000

    for name,data in [('initial.json',snapshot),('updates.json',within),('final.json',sorted(state))]:
        Path(name).write_text(json.dumps(data,indent=2)+'\n')
    print('initial',len(snapshot),'end',len(state),'in period',len(within),'change count',sum(r['changed'] for r in within))
if __name__=='__main__':main()
