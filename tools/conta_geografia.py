#!/usr/bin/env python3
"""Quante citta', monumenti e regioni del mondo hanno gli indizi per un quiz? (Wikidata, CC0)

Uso (dal proprio computer, serve Internet; solo libreria standard di Python 3.9+):
    python conta_geografia.py                 # tutte e tre le categorie
    python conta_geografia.py --solo citta    # citta | monumenti | regioni
    python conta_geografia.py --selftest

Wikidata interrompe le query che durano piu' di 60 secondi, quindi il lavoro e' diviso in richieste piccole:
  1. per ogni classe (citta', capitale, castello, regione...) l'elenco delle voci con abbastanza pagine Wikipedia (piu' pagine = piu' noto);
  2. per ogni indizio (popolazione, anno, architetto...) quali di quelle voci lo hanno, a gruppi di 400 voci.
Tutto quello che scarica resta in geografia-conta-cache.json: se si interrompe o una richiesta fallisce basta rilanciare, riparte da li'.
Scrive geografia-conteggi.json (riassunto) e geografia-grezzo.json (le voci, per estrai_geografia.py).
"""
import argparse, json, os, re, sys, time, urllib.parse, urllib.request

ENDPOINT = 'https://query.wikidata.org/sparql'
UA = 'GeoQuizDataBuilder/0.2 (info.fc.developer@gmail.com)'
GRUPPO = 400

# Ogni categoria: classi Wikidata (si prendono le istanze della classe e delle sue sottoclassi dirette), soglia di pagine Wikipedia
# (minimo delle fasce), fasce per il riassunto, indizi (nome -> proprieta') e regola per "completa".
CATEGORIE = {
    'citta': {
        'classi': ['Q515', 'Q1549591', 'Q5119', 'Q1637706', 'Q200250', 'Q747074', 'Q484170', 'Q262166', 'Q2074737', 'Q3957'],
        'fasce': [(60, 9999), (40, 59), (30, 39), (22, 29)],
        'indizi': {'paese': 'P17', 'popolazione': 'P1082', 'coordinate': 'P625', 'fondazione': 'P571', 'altitudine': 'P2044',
                   'superficie': 'P2046', 'regione': 'P131', 'fiume_mare': 'P206'},
        # completa: paese, coordinate, popolazione e almeno un altro tra fondazione, altitudine, superficie
        'completa': lambda f: f['paese'] and f['coordinate'] and f['popolazione'] and (f['fondazione'] or f['altitudine'] or f['superficie']),
    },
    'monumenti': {
        'classi': ['Q570116', 'Q4989906', 'Q839954', 'Q16560', 'Q23413', 'Q2977', 'Q16970', 'Q44539', 'Q12518', 'Q12280', 'Q11303', 'Q179700',
                   'Q1081138', 'Q9259'],
        'fasce': [(60, 9999), (40, 59), (30, 39)],
        'indizi': {'paese': 'P17', 'coordinate': 'P625', 'costruzione': 'P571', 'architetto': 'P84', 'stile': 'P149', 'altezza': 'P2048',
                   'luogo': 'P131', 'unesco': 'P757'},
        # completa: paese, coordinate, anno e almeno un altro tra architetto, stile, altezza
        'completa': lambda f: f['paese'] and f['coordinate'] and f['costruzione'] and (f['architetto'] or f['stile'] or f['altezza']),
    },
    'regioni': {
        'classi': ['Q10864048', 'Q13220204'],   # divisione amministrativa di primo (e di secondo) livello, con le sottoclassi dirette
        'fasce': [(40, 9999), (25, 39), (15, 24), (10, 14)],
        'indizi': {'paese': 'P17', 'popolazione': 'P1082', 'superficie': 'P2046', 'capoluogo': 'P36', 'coordinate': 'P625', 'codice': 'P300'},
        # completa: paese, popolazione, superficie e capoluogo
        'completa': lambda f: f['paese'] and f['popolazione'] and f['superficie'] and f['capoluogo'],
    },
}


def sparql(q, tries=3):
    data = urllib.parse.urlencode({'query': q}).encode()
    for n in range(tries):
        try:
            req = urllib.request.Request(ENDPOINT + '?format=json', data=data, headers={
                'User-Agent': UA, 'Accept': 'application/sparql-results+json', 'Content-Type': 'application/x-www-form-urlencoded'})
            with urllib.request.urlopen(req, timeout=100) as r:
                return json.load(r)['results']['bindings']
        except Exception as e:
            print(f'    tentativo {n + 1} fallito ({str(e)[:80]}); riprovo tra {10 * (n + 1)}s', file=sys.stderr)
            time.sleep(10 * (n + 1))
    return None


def qid(uri):
    m = re.search(r'/(Q\d+)$', uri or '')
    return m.group(1) if m else None


def soglia(cat):
    return min(lo for lo, _ in cat['fasce'])


def query_classe(classe, minimo, con_sottoclassi=True):
    """Istanze di una classe (e delle sue sottoclassi dirette) con almeno `minimo` pagine Wikipedia. L'ordine e' forzato: prima la classe."""
    via = 'wdt:P31/wdt:P279?' if con_sottoclassi else 'wdt:P31'
    return ('SELECT ?x ?links WHERE { hint:Query hint:optimizer "None" . '
            f'?x {via} wd:{classe} . ?x wikibase:sitelinks ?links . FILTER(?links >= {minimo}) }}')


def query_proprieta(prop, ids):
    return 'SELECT DISTINCT ?x WHERE { VALUES ?x { ' + ' '.join('wd:' + i for i in ids) + f' }} ?x wdt:{prop} ?v }}'


def salva(cache):
    json.dump(cache, open(cache['_file'], 'w', encoding='utf-8'), separators=(',', ':'))


def nuova_cache(nome):
    c = json.load(open(nome, encoding='utf-8')) if os.path.exists(nome) else {}
    c.setdefault('liste', {})
    c.setdefault('prop', {})
    c['_file'] = nome
    return c


def elenca(cache, nome, cat):
    """Passo 1: voci di ogni classe. Se la query con le sottoclassi va in timeout riprova solo con la classe esatta."""
    liste = cache['liste'].setdefault(nome, {})
    for classe in cat['classi']:
        if classe in liste:
            continue
        print(f'  classe {classe} ...', flush=True)
        righe = sparql(query_classe(classe, soglia(cat)), tries=2)
        if righe is None:
            print('    timeout: riprovo solo con la classe esatta (senza sottoclassi)')
            righe = sparql(query_classe(classe, soglia(cat), False), tries=2)
        if righe is None:
            print('    SALTATA (timeout anche cosi\')')
            continue
        liste[classe] = {qid(r['x']['value']): int(r['links']['value']) for r in righe if qid(r['x']['value'])}
        print(f'    {len(liste[classe])} voci')
        salva(cache)
        time.sleep(2)
    voci = {}
    for classe in liste.values():
        voci.update(classe)
    return voci, [c for c in cat['classi'] if c not in liste]


def controlla_indizi(cache, nome, cat, voci):
    """Passo 2: per ogni indizio, quali voci lo hanno. Restituisce {id: {indizio: bool}} e gli indizi con gruppi mancanti."""
    fatti = cache['prop'].setdefault(nome, {})
    incompleti = set()
    ids = sorted(voci)
    for ind, prop in cat['indizi'].items():
        has = fatti.setdefault(prop, {})
        mancanti = [i for i in ids if i not in has]
        if mancanti:
            print(f'  indizio {ind} ({prop}): {len(mancanti)} voci da controllare ...', flush=True)
        for k in range(0, len(mancanti), GRUPPO):
            g = mancanti[k:k + GRUPPO]
            righe = sparql(query_proprieta(prop, g))
            if righe is None:
                incompleti.add(ind)
                print(f'    gruppo saltato per {ind}')
                continue
            ce = {qid(r['x']['value']) for r in righe}
            for i in g:
                has[i] = i in ce
            salva(cache)
            time.sleep(1.5)
    flag = {i: {ind: bool(fatti.get(prop, {}).get(i)) for ind, prop in cat['indizi'].items()} for i in ids}
    return flag, sorted(incompleti)


def riassunto(voci, flag, cat):
    ok = {i for i in voci if cat['completa'](flag[i])}
    out = {'voci': len(voci), 'complete': len(ok), 'per_indizio': {n: sum(1 for i in voci if flag[i][n]) for n in cat['indizi']}, 'per_fascia': {}}
    for lo, hi in cat['fasce']:
        sel = [i for i, l in voci.items() if lo <= l <= hi]
        out['per_fascia'][f'{lo}-{hi if hi < 9999 else "oltre"}'] = {'voci': len(sel), 'complete': sum(1 for i in sel if i in ok)}
    return out


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('--solo', choices=list(CATEGORIE))
    ap.add_argument('--out', default='geografia-conteggi.json')
    ap.add_argument('--grezzo', default='geografia-grezzo.json')
    ap.add_argument('--cache', default='geografia-conta-cache.json')
    ap.add_argument('--selftest', action='store_true')
    a = ap.parse_args(argv)
    if a.selftest:
        return selftest()
    cache = nuova_cache(a.cache)
    riass = json.load(open(a.out, encoding='utf-8')) if os.path.exists(a.out) else {}
    grezzo = json.load(open(a.grezzo, encoding='utf-8')) if os.path.exists(a.grezzo) else {}
    for nome, cat in CATEGORIE.items():
        if a.solo and a.solo != nome:
            continue
        print(f'\n== {nome} ==')
        voci, classi_saltate = elenca(cache, nome, cat)
        flag, indizi_incompleti = controlla_indizi(cache, nome, cat, voci)
        riass[nome] = dict(riassunto(voci, flag, cat), classi_saltate=classi_saltate, indizi_incompleti=indizi_incompleti)
        grezzo[nome] = {i: {'nome': '', 'links': l, **flag[i]} for i, l in voci.items()}
        print(f"  {riass[nome]['voci']} voci, {riass[nome]['complete']} con gli indizi completi")
    json.dump(riass, open(a.out, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    json.dump(grezzo, open(a.grezzo, 'w', encoding='utf-8'), ensure_ascii=False, separators=(',', ':'))
    print('\nRIASSUNTO')
    for nome, r in riass.items():
        print(f"  {nome}: {r['voci']} voci, {r['complete']} con gli indizi completi; per indizio {r['per_indizio']}")
        print(f"    per fascia: {r['per_fascia']}")
        if r['classi_saltate'] or r['indizi_incompleti']:
            print('    DA RIFARE (rilancia lo script): classi saltate', r['classi_saltate'], '- indizi incompleti', r['indizi_incompleti'])
    print(f'Salvati {a.out} e {a.grezzo}')


def selftest():
    cat = CATEGORIE['regioni']
    q = query_classe('Q10864048', 10)
    assert q.index('wd:Q10864048') < q.index('wikibase:sitelinks') and 'FILTER(?links >= 10)' in q and 'wdt:P31/wdt:P279?' in q, q
    assert 'wdt:P279' not in query_classe('Q515', 22, False)
    assert 'VALUES ?x { wd:Q1 wd:Q2 }' in query_proprieta('P1082', ['Q1', 'Q2'])
    assert soglia(cat) == 10 and soglia(CATEGORIE['citta']) == 22

    ent = lambda i: {'value': 'http://www.wikidata.org/entity/' + i}
    liste = {'Q10864048': {'Q1': 150, 'Q3': 12}, 'Q13220204': {'Q1': 150, 'Q4': 30}}
    ha = {'P17': {'Q1', 'Q3', 'Q4'}, 'P1082': {'Q1', 'Q4'}, 'P2046': {'Q1', 'Q4'}, 'P36': {'Q1'}, 'P625': {'Q1'}, 'P300': set()}

    def finto(q, tries=3):
        if 'wikibase:sitelinks' in q:
            c = re.search(r'wd:(Q\d+) \. \?x wikibase', q).group(1)
            return [{'x': ent(i), 'links': {'value': str(l)}} for i, l in liste[c].items()]
        p = re.search(r'wdt:(P\d+)', q).group(1)
        return [{'x': ent(i)} for i in re.findall(r'wd:(Q\d+)', q) if i in ha[p]]
    globals()['sparql'] = finto
    globals()['time'] = type('T', (), {'sleep': staticmethod(lambda s: None)})
    cache = nuova_cache('/tmp/geo-conta-selftest.json')
    cache['_file'] = '/tmp/geo-conta-selftest.json'
    voci, saltate = elenca(cache, 'regioni', cat)
    assert voci == {'Q1': 150, 'Q3': 12, 'Q4': 30} and saltate == [], (voci, saltate)
    flag, incompleti = controlla_indizi(cache, 'regioni', cat, voci)
    assert incompleti == [] and cat['completa'](flag['Q1']) and not cat['completa'](flag['Q3']) and not cat['completa'](flag['Q4'])
    r = riassunto(voci, flag, cat)
    assert r['voci'] == 3 and r['complete'] == 1 and r['per_fascia']['40-oltre'] == {'voci': 1, 'complete': 1}, r
    assert r['per_fascia']['10-14'] == {'voci': 1, 'complete': 0}, r
    os.remove('/tmp/geo-conta-selftest.json')
    print('ok')


if __name__ == '__main__':
    main()
