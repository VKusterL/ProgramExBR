"""Offline, reproducible reanalysis of the archived release (no API/MongoDB).

Usage: python scripts/21_audita_release.py
Requires numpy. Inputs are never modified. Outputs go to out/revisao/.
All primary category comparisons use run 1 and the full 1,734-record reference;
missing, invalid and empty predictions count as empty sets. Conditional scores
are retained separately. Percentile intervals resample stored problem clusters,
2,000 times, seed 20260915. These are exploratory sampling intervals, not
corrections for adaptive model/prompt selection or for faulty duplicate links.
"""
import argparse
from collections import Counter, defaultdict
import gzip
import hashlib
import itertools
import json
import math
from pathlib import Path
import re
import unicodedata

import numpy as np
from agreement import agreement_group

SEED = 20260915
BASE = "pt|estrita|canonica"
SUB = "pt|canonica|unico|foco|desamb"
ORD = {d: i for i, d in enumerate(["very easy", "easy", "medium", "hard", "very hard"])}


def read_jsonl(path):
    op = gzip.open if path.suffix == ".gz" else open
    with op(path, "rt", encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


def stats(pairs, labels):
    if not pairs:
        return None
    support, tp, fp, fn = (Counter() for _ in range(4))
    for gold, pred in pairs:
        support.update(gold); tp.update(gold & pred)
        fp.update(pred - gold); fn.update(gold - pred)
    def f1(t, p, n):
        return 2*t/(2*t+p+n) if 2*t+p+n else 0.0
    by = {c: {"support": support[c], "tp": tp[c], "fp": fp[c], "fn": fn[c],
              "f1": f1(tp[c], fp[c], fn[c])} for c in labels}
    eligible = [c for c in labels if support[c] >= 5]
    t, p, n = sum(tp.values()), sum(fp.values()), sum(fn.values())
    return {"n": len(pairs), "jaccard": float(np.mean([jaccard(g,p) for g,p in pairs])),
            "exact": float(np.mean([g == p for g,p in pairs])),
            "f1_micro": f1(t,p,n), "precision": t/(t+p) if t+p else 0.,
            "recall": t/(t+n) if t+n else 0.,
            "macro_all": float(np.mean([by[c]['f1'] for c in labels])),
            "macro_support5": float(np.mean([by[c]['f1'] for c in eligible])) if eligible else None,
            "n_support5": len(eligible),
            "card_gold": float(np.mean([len(g) for g,p in pairs])),
            "card_pred": float(np.mean([len(p) for g,p in pairs])),
            "by_label": by}


def jaccard(a, b):
    return len(a & b) / len(a | b) if a | b else 1.0


def contributions(pairs):
    return np.array([[len(g & p), len(p-g), len(g-p), jaccard(g,p), int(g == p), 1]
                     for g,p in pairs], dtype=float)


def micro_from_sum(s):
    return np.divide(2*s[...,0], 2*s[...,0]+s[...,1]+s[...,2],
                     out=np.zeros_like(s[...,0]), where=(2*s[...,0]+s[...,1]+s[...,2]) != 0)


def interval(pairs, groups, metric="jaccard", other=None, draws=2000):
    """Cluster bootstrap; with other, paired difference (other minus pairs)."""
    unique = sorted(set(groups)); ix = {g: i for i,g in enumerate(unique)}
    a = np.zeros((len(unique), 6)); b = np.zeros_like(a)
    for group, row in zip(groups, contributions(pairs)):
        a[ix[group]] += row
    if other is not None:
        for group, row in zip(groups, contributions(other)):
            b[ix[group]] += row
    rng = np.random.default_rng(SEED)
    vals = []
    for _ in range(draws):
        ind = rng.integers(0, len(unique), size=len(unique))
        sa = a[ind].sum(axis=0)
        def value(s):
            return float(micro_from_sum(s)) if metric == "f1" else s[3]/s[5]
        val = value(sa)
        if other is not None:
            val = value(b[ind].sum(axis=0)) - val
        vals.append(val)
    return {"low": float(np.quantile(vals,.025)), "high": float(np.quantile(vals,.975)),
            "clusters": len(unique), "draws": draws, "seed": SEED}


def shingles(doc):
    t = " ".join(doc.get(k) or "" for k in ["statement_md", "input_spec", "output_spec"])
    t = "".join(c for c in unicodedata.normalize("NFKD", t) if not unicodedata.combining(c)).lower()
    t = re.sub(r"\$[^$]*\$", " ", t)
    w = re.sub(r"[^a-z\s]", " ", t).split()
    return {tuple(w[i:i+5]) for i in range(max(0,len(w)-4))}


def prompt_text(doc):
    parts = [f"Título: {doc.get('titulo','')}"]
    for label, field in [("Enunciado","statement_md"),("Entrada","input_spec"),
                         ("Saída","output_spec"),("Restrições","constraints")]:
        v = (doc.get(field) or "").strip()
        if v:
            parts.append(f"{label}: {v}")
    return "\n".join(parts)


def lexical_nearest_neighbor(texts, train, test):
    """Fixed TF-IDF 1-NN baseline, fitted exclusively on selection records.

    Unigrams/bigrams of >=2 word characters; min_df=2; sublinear TF;
    smoothed IDF; L2 normalization; cosine similarity; lexicographic ID ties.
    No label-dependent tuning and no access to evaluation documents during fit.
    """
    def terms(text):
        words = re.findall(r"\b\w\w+\b", text.lower())
        return Counter(words + [a+' '+b for a,b in zip(words,words[1:])])
    counts = {i:terms(texts[i]) for i in train}
    df = Counter(term for c in counts.values() for term in c)
    idf = {t:math.log((1+len(train))/(1+n))+1 for t,n in df.items() if n>=2}
    def vector(c):
        v = {t:(1+math.log(n))*idf[t] for t,n in c.items() if t in idf}
        norm = math.sqrt(sum(x*x for x in v.values()))
        return {t:x/norm for t,x in v.items()} if norm else {}
    postings = defaultdict(list)
    for row,i in enumerate(train):
        for t,x in vector(counts[i]).items(): postings[t].append((row,x))
    matches = {}
    for i in test:
        scores = np.zeros(len(train))
        for t,x in vector(terms(texts[i])).items():
            for row,y in postings[t]: scores[row] += x*y
        row = int(np.argmax(scores))
        matches[i] = {'neighbor':train[row] if scores[row]>0 else None,'cosine':float(scores[row])}
    return matches, len(idf)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[1])
    args = parser.parse_args(); root = args.root; out = root / "out/revisao"; out.mkdir(exist_ok=True)
    data = root / "release/dados"
    docs = read_jsonl(data/'exercises.jsonl'); runs = read_jsonl(data/'label_runs.jsonl.gz')
    tax = read_jsonl(data/'taxonomy.jsonl'); E = {d['_id']: d for d in docs}
    assert len(E) == len(docs)
    keys = [(r['model'],r['task'],r['prompt_variant'],r.get('run',1),r['exercise_id']) for r in runs]
    assert len(set(keys)) == len(runs), "Duplicate execution keys"
    assert all(r['exercise_id'] in E for r in runs)
    C = sorted(t['rotulo'] for t in tax if t['tipo']=='categoria')
    S = sorted(t['rotulo'] for t in tax if t['tipo']=='assunto')
    parent = {t['rotulo']: t['categoria'] for t in tax if t['tipo']=='assunto'}
    G, A, D = {}, {}, {}
    for eid,d in E.items():
        gt = d.get('labels',{}).get('ground_truth',{})
        if gt.get('rotulado'):
            G[eid] = set(gt['categorias'])
            A[eid] = {a['rotulo'] for a in gt['assuntos']}
        if d['plataforma']=='neps' and d.get('difficulty') in ORD:
            D[eid] = {d['difficulty']}
    ids = sorted(G)
    group = {i: str(d.get('dedup',{}).get('cluster_id') or i) for i,d in E.items()}
    clusters = defaultdict(list)
    for i,g in group.items(): clusters[g].append(i)
    cfg = defaultdict(dict)
    for r in runs: cfg[(r['model'],r['task'],r['prompt_variant'],r.get('run',1))][r['exercise_id']] = r
    def preds(m, task, var, rep=1):
        universe = set(C if task=='categoria' else S if task=='assunto' else ORD)
        return {i:set(r['prediction']) for i,r in cfg.get((m,task,var,rep),{}).items()
                if r.get('parsed_ok') and r.get('prediction') and set(r['prediction']) <= universe}
    def pairs(ref, pred, chosen): return [(ref[i],pred.get(i,set())) for i in chosen]
    def evaluate(ref, pred, chosen, labels, ci=False):
        pp = pairs(ref,pred,chosen); result = stats(pp,labels)
        result['valid'] = sum(i in pred for i in chosen)
        if ci: result['ci_jaccard'] = interval(pp,[group[i] for i in chosen])
        return result
    result = {"method": {"seed":SEED,"draws":2000,"category_run":1,
                          "missing_policy":"empty prediction in full-denominator metrics",
                          "split_status":"exploratory; no claim of untouched test"},
              "sha256":{f.name:hashlib.sha256(f.read_bytes()).hexdigest() for f in data.glob('*.jsonl*')},
              "records":len(E),"runs":len(runs),"invalid_runs":sum(not r['parsed_ok'] for r in runs),
              "dates":[min(r['created_at'] for r in runs), max(r['created_at'] for r in runs)]}
    result['configurations'] = []
    # Historical unit prices encoded in the archived experimental code,
    # USD per million tokens after 50% batch discount; not current quotations.
    prices = {'gpt-4.1-mini':(.20,.80),'gpt-4.1-nano':(.05,.20),
              'gpt-4o-mini':(.075,.30),'gpt-5-mini':(.125,1.),
              'gpt-5-nano':(.025,.20),'gpt-5.1':(.625,5.)}
    for (m,t,v,rep), rr in sorted(cfg.items()):
        result['configurations'].append({'model':m,'task':t,'variant':v,'run':rep,
            'n':len(rr),'parsed_ok':sum(bool(r['parsed_ok']) for r in rr.values()),
            'recorded_cost_usd':sum(r['cost_usd'] for r in rr.values()) if all(r.get('cost_usd') is not None for r in rr.values()) else None,
            'estimated_api_usd':sum((r.get('tokens_in',0)*prices[m][0]+r.get('tokens_out',0)*prices[m][1])/1e6 for r in rr.values()) if m in prices else None,
            'tokens_in':sum(r.get('tokens_in') or 0 for r in rr.values()),
            'tokens_out':sum(r.get('tokens_out') or 0 for r in rr.values())})
    result['corpus'] = {}
    for plat in ['neps','obi','spoj']:
        dd = [d for d in docs if d['plataforma']==plat]
        samples = [s for d in dd for s in d.get('samples',[])]
        lengths = [len((d.get('statement_md') or '').split()) for d in dd]
        result['corpus'][plat] = {'n':len(dd),'samples':len(samples),
            'with_samples':sum(bool(d.get('samples')) for d in dd),
            'multiline_any':sum('\n' in ((s.get('input') or '')+(s.get('output') or '')) for s in samples),
            'multiline_internal':sum('\n' in (s.get('input') or '').strip() or '\n' in (s.get('output') or '').strip() for s in samples),
            'empty_statement':sum(not d.get('statement_md') for d in dd),
            'not_free':sum(d.get('is_free') is False for d in dd),
            'statement_words_median':float(np.median(lengths)),
            'statement_words_q1_q3':np.quantile(lengths,[.25,.75]).tolist(),
            'input_spec':sum(bool(d.get('input_spec')) for d in dd),
            'output_spec':sum(bool(d.get('output_spec')) for d in dd),
            'constraints':sum(bool(d.get('constraints')) for d in dd),
            'truncated_4000':sum(len(prompt_text(d))>4000 for d in dd)}
    select = sorted(i for i in ids if E[i].get('split')=='selecao')
    test = sorted(i for i in ids if E[i].get('split')=='teste')
    gsel, gtst = {group[i] for i in select}, {group[i] for i in test}
    overlap = gsel & gtst
    clean = [i for i in test if group[i] not in overlap]
    support = {k:Counter(a for i in vv for a in A[i]) for k,vv in [('all',ids),('selection',select),('test',test)]}
    result['split'] = {'selection':len(select),'test':len(test), 'overlap_clusters':len(overlap),
        'test_overlap_records':[i for i in test if group[i] in overlap], 'disjoint_test':len(clean),
        'support':{k:dict(v) for k,v in support.items()},
        'absent_test':sorted(set(S)-set(support['test'])),
        'absent_all':sorted(set(S)-set(support['all']))}
    result['category'] = {}
    for m in sorted({m for m,t,v,r in cfg if t=='categoria' and v==BASE}):
        pr = preds(m,'categoria',BASE); rr = evaluate(G,pr,ids,C)
        rr['conditional'] = stats(pairs(G,pr,sorted(set(ids)&pr.keys())),C)
        rr['ci_f1'] = interval(pairs(G,pr,ids),[group[i] for i in ids],metric='f1')
        result['category'][m] = rr
    cat_counts = Counter(c for g in G.values() for c in g)
    majority_cat = cat_counts.most_common(1)[0][0]
    result['category_baseline'] = stats([(G[i],{majority_cat}) for i in ids],C)
    result['category_ablations'] = {}
    pr0 = preds('gpt-5-mini','categoria',BASE)
    for var in [BASE,'en|estrita|canonica','pt|estrita|inversa','pt|livre|canonica']:
        pr = preds('gpt-5-mini','categoria',var)
        rr = evaluate(G,pr,ids,C)
        rr['ci_delta_f1'] = interval(pairs(G,pr0,ids),[group[i] for i in ids],metric='f1',other=pairs(G,pr,ids))
        result['category_ablations'][var] = rr
    result['subjects'] = {}
    for m,t,v,rep in sorted(cfg):
        if t!='assunto' or rep!=1 or 'neps+obi+spoj' in v: continue
        pr = preds(m,t,v)
        # Partial pilots remain explicitly separate from full-denominator evaluations.
        targeted = set(cfg[(m,t,v,rep)])
        if len(targeted)<1000: continue
        result['subjects'][m+'::'+v] = {name:evaluate(A,pr,ii,S,ci=(v==SUB and name=='test'))
                         for name,ii in [('selection',select),('test',test),('disjoint_test',clean)]}
    winner = preds('gpt-4.1-mini','assunto',SUB)
    contender = preds('gpt-4o-mini','assunto',SUB)
    common = [i for i in test if i in winner and i in contender]
    result['subject_comparison'] = {'paired_n':len(common),
        'ci_delta_jaccard':interval(pairs(A,contender,common),[group[i] for i in common],other=pairs(A,winner,common)),
        'paired_winner':evaluate(A,winner,common,S), 'paired_contender':evaluate(A,contender,common,S)}
    derived = {i:{parent[a] for a in p} for i,p in winner.items()}
    result['derived_categories'] = evaluate(G,derived,test,C,ci=True)
    result['granularity'] = Counter('subject_exact' if A[i]==winner.get(i,set()) else
        'category_only_exact' if G[i]==derived.get(i,set()) else 'category_mismatch' for i in test)
    nn, vocab = lexical_nearest_neighbor({i:prompt_text(E[i])[:4000] for i in ids},select,clean)
    nn_subject = {i:A[n['neighbor']] if n['neighbor'] else set() for i,n in nn.items()}
    nn_cat = {i:G[n['neighbor']] if n['neighbor'] else set() for i,n in nn.items()}
    result['lexical_baseline'] = {'fit_n':len(select),'evaluation_n':len(clean),'vocabulary':vocab,
        'subjects':evaluate(A,nn_subject,clean,S,ci=True), 'categories':evaluate(G,nn_cat,clean,C,ci=True),
        'llm_subjects':evaluate(A,winner,clean,S,ci=True),
        'llm_categories':evaluate(G,pr0,clean,C,ci=True),
        'ci_delta_subject_jaccard':interval(pairs(A,nn_subject,clean),[group[i] for i in clean],other=pairs(A,winner,clean)),
        'ci_delta_category_f1':interval(pairs(G,nn_cat,clean),[group[i] for i in clean],metric='f1',other=pairs(G,pr0,clean)),
        'matches':nn}
    fullwinner = dict(preds('gpt-4.1-mini','assunto',SUB.replace('|unico|','|unico|neps+obi+spoj|')))
    other_winner = dict(fullwinner)
    fullwinner.update(winner) # Explicit priority: Neps benchmark configuration for overlaps.
    metadata = []; buckets = defaultdict(list); allgroups = Counter(); legacy_changes = Counter()
    for i in sorted(E):
        p = fullwinner.get(i,set())
        votes = [p] if i in fullwinner else []
        if i in contender: votes.append(contender[i])
        band = agreement_group(p,votes); allgroups[band] += 1
        old = E[i].get('labels',{}).get('predito',{})
        if band != old.get('confianca'): legacy_changes[(str(old.get('confianca')),band)] += 1
        if i in test: buckets[band].append(i)
        metadata.append({'exercise_id':i,'assuntos':sorted(p),'categorias':sorted({parent[a] for a in p}),
            'agreement_group':band,'models_available':len(votes),
            'models_exactly_agreeing':sum(v==p for v in votes),
            'model':'gpt-4.1-mini','variant':SUB if i in winner else SUB.replace('|unico|','|unico|neps+obi+spoj|'),
            'run':1, 'revision':'offline-2026-09-15'})
    result['agreement'] = {'corpus_counts':dict(allgroups),
        'changes':{a+' -> '+b:n for (a,b),n in legacy_changes.items()},
        'test':{b:evaluate(A,winner,ii,S,ci=True) for b,ii in buckets.items()},
        'prediction_changes_from_archive':sum(set(x['assuntos']) != set(E[x['exercise_id']]['labels']['predito']['assuntos']) for x in metadata),
        'overlapping_variants':len(set(winner)&set(other_winner)),
        'disagreeing_overlapping_variants':sum(winner[i]!=other_winner[i] for i in set(winner)&set(other_winner))}
    (out/'rotulos_revisados.jsonl').write_text(''.join(json.dumps(d,ensure_ascii=False)+'\n' for d in metadata),encoding='utf-8')
    result['difficulty'] = {}
    for m,t,v,rep in sorted(cfg):
        if t!='dificuldade' or v!=BASE or rep!=1: continue
        pr = preds(m,t,v); eligible = [i for i in ids if i in D]
        usable = [i for i in eligible if i in pr and len(pr[i])==1]
        mat = np.zeros((5,5),dtype=int)
        for i in usable: mat[ORD[next(iter(D[i]))],ORD[next(iter(pr[i]))]] += 1
        n = int(mat.sum()); weights = (np.arange(5)[:,None]-np.arange(5)[None,:])**2
        expected = np.outer(mat.sum(axis=1),mat.sum(axis=0))/n
        exact = int(np.trace(mat)); within1 = int(sum(mat[a,b] for a in range(5) for b in range(5) if abs(a-b)<=1))
        result['difficulty'][m] = {'eligible':len(eligible),'valid':n, 'exact':exact/n,
            'exact_full':exact/len(eligible),'within1':within1/n,
            'mae':float(sum(mat[a,b]*abs(a-b) for a in range(5) for b in range(5))/n),
            'quadratic_kappa':float(1-(weights*mat).sum()/(weights*expected).sum()), 'confusion':mat.tolist()}
    dup = []
    for members in clusters.values():
        for a,b in itertools.combinations([i for i in members if i in G],2):
            sa,sb = shingles(E[a]),shingles(E[b]); sim=jaccard(sa,sb) if sa and sb else 0.
            dup.append({'a':a,'b':b,'text_jaccard':sim,'category_exact':G[a]==G[b],
                'subject_exact':A[a]==A[b],'subject_jaccard':jaccard(A[a],A[b]),
                'difficulty_comparable':a in D and b in D,
                'difficulty_exact':D.get(a)==D.get(b) if a in D and b in D else None})
    high = [d for d in dup if d['text_jaccard']>=.8]
    result['duplicates'] = {'all_pairs':len(dup),'high_similarity_pairs':len(high),
        'category_equal':sum(d['category_exact'] for d in high),
        'subject_equal':sum(d['subject_exact'] for d in high),
        'subject_jaccard':float(np.mean([d['subject_jaccard'] for d in high])),
        'difficulty_n':sum(d['difficulty_comparable'] for d in high),
        'difficulty_equal':sum(d['difficulty_exact'] is True for d in high), 'pairs':dup}
    # Equal weight per problem: each target pair receives 1/number of targets
    # in its cluster. Ambiguous reference clusters are excluded conservatively.
    transfer_pairs=[]; ambiguous=[]
    for g,mem in clusters.items():
        src=sorted(i for i in mem if i in G); dst=sorted(i for i in mem if E[i]['plataforma']!='neps')
        if not src or not dst: continue
        if len({frozenset(G[i]) for i in src})!=1:
            ambiguous.append(g); continue
        transfer_pairs.extend((g,src[0],j,len(dst)) for j in dst)
    result['transfer'] = {'ambiguous_clusters_excluded':ambiguous,
        'clusters':len({x[0] for x in transfer_pairs}),'target_records':len(transfer_pairs),'models':{}}
    for m in ['gpt-5-mini','gpt-5.1','qwen2.5:7b']:
        pa=preds(m,'categoria',BASE); pb=preds(m,'categoria',BASE+'|obi+spoj')
        valid=[x for x in transfer_pairs if x[1] in pa and x[2] in pb]
        grouped=defaultdict(lambda:np.zeros((2,3)))
        for g,a,b,n in valid:
            for j,p in enumerate([pa[a],pb[b]]):
                grouped[g][j] += np.array([len(G[a]&p),len(p-G[a]),len(G[a]-p)])/n
        ar=np.array([grouped[g] for g in sorted(grouped)])
        val=micro_from_sum(ar.sum(axis=0)); rng=np.random.default_rng(SEED); bs=[]
        for _ in range(2000):
            vals=micro_from_sum(ar[rng.integers(0,len(ar),len(ar))].sum(axis=0)); bs.append(vals[1]-vals[0])
        result['transfer']['models'][m]={'pairs':len(valid),'clusters':len(ar),'f1_neps':float(val[0]),
            'f1_target':float(val[1]),'delta':float(val[1]-val[0]),'ci_delta':np.quantile(bs,[.025,.975]).tolist()}
    reps=[preds('gpt-5-mini','categoria',BASE,r) for r in [1,2,3]]
    complete=sorted(set(ids)&set(reps[0])&set(reps[1])&set(reps[2])); voted={}; exactpairs=[]; jacs=[]; dice=[]
    for i in complete:
        vv=[p[i] for p in reps]; cc=Counter(a for p in vv for a in p)
        voted[i]={a for a,n in cc.items() if n>=2}
        if not voted[i] and cc: voted[i]={min(cc,key=lambda a:(-cc[a],a))}
        for a,b in itertools.combinations(vv,2):
            exactpairs.append(a==b); jacs.append(jaccard(a,b)); dice.append(2*len(a&b)/(len(a)+len(b)) if a or b else 1.)
    result['repetitions']={'complete_three':len(complete),'pair_agreement':float(np.mean(exactpairs)),
        'all_three_equal':float(np.mean([reps[0][i]==reps[1][i]==reps[2][i] for i in complete])),
        'jaccard':float(np.mean(jacs)),'dice':float(np.mean(dice)),
        'single':evaluate(G,reps[0],complete,C),'vote':evaluate(G,voted,complete,C),
        'ci_delta_f1':interval(pairs(G,reps[0],complete),[group[i] for i in complete],metric='f1',other=pairs(G,voted,complete))}
    # The archived inverse subject prompt changes enum order only, not prose.
    def batch_map(name):
        p=root/'out'/name
        return {r['custom_id'].split('|')[0]:r['body'] for r in read_jsonl(p)}
    ca=batch_map('batch_gpt-4.1-mini_assunto_pt-canonica-unico-foco-desamb.jsonl')
    inv=batch_map('batch_gpt-4.1-mini_assunto_pt-inversa-unico-foco-desamb.jsonl')
    both=sorted(set(ca)&set(inv)); invpred=preds('gpt-4.1-mini','assunto','pt|inversa|unico|foco|desamb')
    result['subject_order']={'requests_compared':len(both),
        'identical_messages':sum(ca[i]['messages']==inv[i]['messages'] for i in both),
        'different_schemas':sum(ca[i]['response_format']!=inv[i]['response_format'] for i in both),
        'prediction_pairs':len(set(winner)&set(invpred)),
        'identical_predictions':sum(winner[i]==invpred[i] for i in set(winner)&set(invpred)),
        'test_delta_ci':interval(pairs(A,winner,test),[group[i] for i in test],other=pairs(A,invpred,test))}
    origins=[r for r in runs if r['task']=='origem']; od={r['exercise_id']:r['prediction'][0] for r in origins if r['parsed_ok'] and r['prediction']}
    og={i:E[i]['source_ref']['titulo'] for i in od}; correct=[i for i in od if od[i]==og[i]]
    abstain=sum(p=='DESCONHECIDO' for p in od.values()); cnt=Counter(og.values())
    result['origin']={'n':len(od),'competitions':len(cnt),'correct':len(correct),'abstain':abstain,
        'attempted':len(od)-abstain,'largest_class':cnt.most_common(1),
        'frequency_chance':sum(n*n for n in cnt.values())/len(od)**2,
        'correct_ids':correct,'class_counts':dict(cnt),
        'recognized_category':evaluate(G,pr0,[i for i in correct if i in G],C),
        'other_category':evaluate(G,pr0,[i for i in od if i in G and i not in correct],C)}
    (out/'auditoria.json').write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    print(json.dumps({'output':str(out),'records':len(E),'runs':len(runs),
        'invalid':result['invalid_runs'],'test':len(test),'disjoint_test':len(clean),
        'agreement':result['agreement']['corpus_counts'],'transfer_clusters':result['transfer']['clusters']},ensure_ascii=False,indent=2))


if __name__=='__main__':
    main()
