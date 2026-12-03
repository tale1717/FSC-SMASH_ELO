"""Append confirmed Fall #7 results to the current dashboard in one transaction."""
import copy
import hashlib
import json
import uuid
from datetime import datetime, timezone
from pathlib import Path
from engine import change, identity, validate_size
from game_reports import attach_reports

SLUG = 'ife8ei5'
def prepare(old, raw):
    data, src = copy.deepcopy(old), copy.deepcopy(raw)
    e = src['event']
    events = data['tournaments']
    if not events or events[-1]['slug'] != 'v3fgwg53' or any(t['slug']==SLUG or '#7' in t['name'].replace(' ', '') or str(t.get('started') or '')[:10]=='2026-12-02' for t in events):
        raise ValueError('Expected bracket #6 last and no existing #7; inspect the dashboard before importing.')
    ids={p['id']:p for p in data['players']}
    mapping={}
    aliases=data.get('aliases',{})
    for tag in src['participants']:
        name=identity(tag,aliases)
        existing=[p for p in ids.values() if p['name'].casefold()==name.casefold()]
        if len(existing)>1: raise ValueError('Ambiguous identity: '+name)
        if existing: p=existing[0]
        else:
            pid=hashlib.sha256(name.encode()).hexdigest()
            if pid in ids: raise ValueError('Conflicting identity')
            p=dict(id=pid,name=name,elo=1000,wins=0,losses=0,tournamentCount=0,tournamentIds=[])
            ids[pid]=p
        mapping[tag]=p
        p['tournamentCount']+=1
        if 'tournamentIds' in p:p['tournamentIds'].append(e['id'])
    if len({p['id'] for p in mapping.values()})!=21:raise ValueError('Duplicate entrant identity')
    assert [m['order'] for m in src['matches']]==list(range(1,42))
    known={m['id'] for m in data['matches']}
    for m in src['matches']:
        if m['id'] in known:raise ValueError('Match already exists')
        w,l=(mapping[m[k]] for k in ('winner','loser'))
        delta=change(w['elo'],l['elo'])
        w['elo']+=delta;l['elo']-=delta;w['wins']+=1;l['losses']+=1
        data['matches'].append(dict(id=m['id'],tournament=e['id'],winner=w['id'],loser=l['id'],winnerScore=m['winnerScore'],loserScore=m['loserScore'],change=delta))
        m.update(winner=w['name'],loser=l['name'])
    for r in src['reports']:
        for g in r['games']:
            g['characters']={mapping[k]['id']:v for k,v in g['characters'].items()}
            if g['winner'] is not None:g['winner']=mapping[g['winner']]['id']
    checked=attach_reports(data,src['reports'])['gameReports']
    assert len(checked)==40 and all(r['status']=='confirmed' for r in checked)
    partial=[r for r in src['reports'] if r['status']=='partial']
    assert len(partial)==1 and partial[0]['match'].endswith(':34')
    # Keep unsequenced details on the event so future imports preserve them.
    e['partialGameReports']=partial
    src['reports']=checked
    data['gameReports']=data.get('gameReports',[])+checked
    src['placements']={mapping[k]['name']:v for k,v in src['placements'].items()}
    src['participants']=[p['name'] for p in mapping.values()]
    events.append(dict(e,sets=41,skipped=0,placements={mapping[k]['id']:v for k,v in raw['placements'].items()}))
    data['players']=sorted(ids.values(),key=lambda p:(-p['elo'],p['name']))
    data['updatedAt']=datetime.now(timezone.utc).isoformat();data['revision']=uuid.uuid4().hex
    validate_size(data);validate_size(src)
    return data,src

def main():
    from google.cloud import firestore
    db=firestore.Client(project='fsc-smash-elo')
    ref=db.document('public/dashboard')
    override=db.document('organizerOverrides/'+SLUG)
    raw=json.loads(Path(__file__).with_name('bracket-7.json').read_text())
    @firestore.transactional
    def run(tx):
        old=ref.get(transaction=tx).to_dict()
        if override.get(transaction=tx).exists:raise ValueError('Bracket override exists; stopped before writing.')
        data,src=prepare(old,raw)
        tx.create(db.document('dashboardBackups/'+data['revision']),old)
        tx.create(override,dict(source=src,updatedAt=data['updatedAt'],note='Confirmed Fall #7 bracket order'))
        tx.set(ref,data)
        return data
    expected=run(db.transaction())
    if ref.get().to_dict()!=expected:raise RuntimeError('Read-back differs; inspect before retrying.')
    print('Verified 41 new rated sets, 21 placements, 101 sequenced games and 4 with unknown winner order.')
if __name__=='__main__':main()
