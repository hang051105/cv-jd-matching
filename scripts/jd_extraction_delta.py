"""Structural deltas independent of unstable IDs; no correctness labels inferred."""
import argparse,collections,json
from pathlib import Path
def signatures(value):
    mentions={m['id']:m for m in value.get('mentions',[])}
    def evidence(ev):
        return tuple((e.get('start'),e.get('end'),e.get('text')) for e in (ev if isinstance(ev,list) else [ev]) if e)
    def mention(m):return (m['surface'],m['entity_type'],m.get('concept_id'),m.get('canonical_name'),
        m.get('normalization_method'),m.get('normalization_score'),evidence(m.get('evidence')))
    atoms={a['id']:a for a in value.get('requirement_atoms',[])}
    def atom(a):return (a['category'],tuple(mention(mentions[mid]) for mid in a['mention_ids']),json.dumps({k:v for k,v in a.items() if k not in ('id','mention_ids','category','evidence')},sort_keys=True),evidence(a.get('evidence')))
    def tree(n):return (n['type'],atom(atoms[n['atom_id']]) if n.get('atom_id') in atoms else None,n.get('min_count'),tuple(tree(c) for c in n.get('children',[]))) if n else None
    return {'mentions':[mention(m) for m in mentions.values()], 'atoms':[atom(a) for a in atoms.values()], 'clauses':[(c['requiredness'],c.get('scope'),evidence(c.get('evidence')),tree(c['expression'])) for c in value.get('requirement_clauses',[])], 'tree':[tree(value.get('requirement_tree'))]}
def compare(before,after):
    left,right=signatures(before),signatures(after);out={}
    for key in left:
        a=collections.Counter(json.dumps(x,ensure_ascii=False,sort_keys=True) for x in left[key]);b=collections.Counter(json.dumps(x,ensure_ascii=False,sort_keys=True) for x in right[key])
        out[key]={'removed':[json.loads(x) for x in (a-b).elements()],'added':[json.loads(x) for x in (b-a).elements()]}
    return out
if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('before',type=Path);p.add_argument('after',type=Path);p.add_argument('output',type=Path);args=p.parse_args()
    def load(path):
        value=json.loads(path.read_text(encoding='utf8'));return value.get('extraction',value)
    if args.output.exists():raise FileExistsError(args.output)
    args.output.write_text(json.dumps(compare(load(args.before),load(args.after)),ensure_ascii=False,indent=2),encoding='utf8')
