#!/usr/bin/env python3
"""Quante citta', monumenti e regioni del mondo hanno gli indizi per un quiz? (Wikidata, CC0)

Uso (dal proprio computer, serve Internet; solo libreria standard di Python 3.9+):
    python conta_geografia.py                 # tutte e tre le categorie
    python conta_geografia.py --solo citta    # citta | monumenti | regioni
    python conta_geografia.py --selftest

Per ogni categoria interroga Wikidata a fasce di notorieta' (numero di pagine Wikipedia in tutte le lingue: piu' pagine = piu' noto),
e conta quante voci hanno gli indizi. Scrive geografia-conteggi.json (riassunto) e geografia-grezzo.json (le voci, per la fase successiva).
Se una fascia va in timeout viene saltata e segnalata: si puo' rilanciare con --solo.
"""
import argparse, collections, json, sys, time, urllib.parse, urllib.request

ENDPOINT = 'https://query.wikidata.org/sparql'
UA = 'GeoQuizDataBuilder/0.1 (info.fc.developer@gmail.com)'

# Ogni categoria: tipo (classe Wikidata), fasce di pagine Wikipedia, indizi (nome -> proprieta') e regola per "completa".
CATEGORIE = {
    'citta': {
        'tipi': ['Q515', 'Q1549591', 'Q5119'],   # citta', grande citta', capitale
        'fasce': [(60, 9999), (40, 59), (30, 39), (22, 29)],
        'indizi': {'paese': 'P17', 'popolazione': 'P1082', 'coordinate': 'P625', 'fondazione': 'P571', 'altitudine': 'P2044',
                   'superficie': 'P2046', 'regione': 'P131', 'fiume_mare': 'P206'},
        # completa: paese, coordinate, popolazione e almeno un altro tra fondazione, altitudine, superficie
        'completa': lambda f: f['paese'] and f['coordinate'] and f['popolazione'] and (f['fondazione'] or f['altitudine'] or f['superficie']),
    },
    'monumenti': {
        'tipi': ['Q811979', 'Q4989906', 'Q570116'],   # struttura architettonica, monumento, attrazione turistica
        'fasce': [(60, 9999), (40, 59), (30, 39)],
        'indizi': {'paese': 'P17', 'coordinate': 'P625', 'costruzione': 'P571', 'architetto': 'P84', 'stile': 'P149', 'altezza': 'P2048',
                   'luogo': 'P131', 'unesco': 'P757'},
        # completa: paese, coordinate, anno e almeno un altro tra architetto, stile, altezza
        'completa': lambda f: f['paese'] and f['coordinate'] and f['costruzione'] and (f['architetto'] or f['stile'] or f['altezza']),
    },
    'regioni': {
        'tipi': ['Q10864048', 'Q13220204'],   # divisione amministrativa di primo livello (e di secondo livello)
        'fasce': [(40, 9999), (25, 39), (15, 24), (10, 14)],
        'indizi': {'paese': 'P17', 'popolazione': 'P1082', 'superficie': 'P2046', 'capoluogo': 'P36', 'coordinate': 'P625', 'codice': 'P300'},
        # completa: paese, popolazione, superficie e capoluogo
        'completa': lambda f: f['paese'] and f['popolazione'] and f['superficie'] and f['capoluogo'],
    },
}


def query(cat, fascia):
    lo, hi = fascia
    tipi = ' '.join('wd:' + t for t in cat['tipi'])
    esiste = ' '.join(f'(EXISTS {{ ?x wdt:{p} ?v{i} }} AS ?{n})' for i, (n, p) in enumerate(cat['indizi'].items()))
    return ('SELECT ?x ?xLabel ?links ' + esiste + ' WHERE { '
            f'VALUES ?tipo {{ {tipi} }} ?x wdt:P31/wdt:P279* ?tipo . ?x wikibase:sitelinks ?links . FILTER(?links >= {lo} && ?links <= {hi}) '
            'SERVICE wikibase:label { bd:serviceParam wikibase:language "en". } }')


def sparql(q, tries=3):
    url = ENDPOINT + '?format=json&query=' + urllib.parse.quote(q, safe='')
    for n in range(tries):
        try:
            req = urllib.request.Request(url, headers={'User-Agent': UA, 'Accept': 'application/sparql-results+json'})
            with urllib.request.urlopen(req, timeout=150) as r:
                return json.load(r)['results']['bindings']
        except Exception as e:
            print(f'    tentativo {n + 1} fallito ({str(e)[:80]}); riprovo tra {10 * (n + 1)}s', file=sys.stderr)
            time.sleep(10 * (n + 1))
    return None


def righe_in_voci(righe, cat):
    """Righe SPARQL -> {id: {nome, links, indizio: bool...}}, senza doppioni."""
    voci = {}
    for r in righe:
        i = r['x']['value'].rsplit('/', 1)[-1]
        nome = r.get('xLabel', {}).get('value', '')
        if not nome or (nome[0] == 'Q' and nome[1:].isdigit()):
            continue   # senza nome in inglese
        voci[i] = {'nome': nome, 'links': int(r['links']['value']), **{n: r.get(n, {}).get('value') == 'true' for n in cat['indizi']}}
    return voci


def conta(nome, cat):
    print(f'\n== {nome} ==')
    tutte, saltate = {}, []
    for fascia in cat['fasce']:
        print(f'  pagine Wikipedia {fascia[0]}-{fascia[1] if fascia[1] < 9999 else "oltre"} ...', flush=True)
        righe = sparql(query(cat, fascia))
        if righe is None:
            saltate.append(fascia)
            print('    SALTATA (timeout)')
            continue
        voci = righe_in_voci(righe, cat)
        tutte.update(voci)
        comp = sum(1 for v in voci.values() if cat['completa'](v))
        print(f'    {len(voci)} voci, {comp} complete')
        time.sleep(2)
    return tutte, saltate


def riassunto(voci, cat):
    out = {'voci': len(voci), 'complete': sum(1 for v in voci.values() if cat['completa'](v)), 'per_indizio': {}, 'per_fascia': {}}
    for n in cat['indizi']:
        out['per_indizio'][n] = sum(1 for v in voci.values() if v[n])
    for lo, hi in cat['fasce']:
        sel = [v for v in voci.values() if lo <= v['links'] <= hi]
        out['per_fascia'][f'{lo}-{hi if hi < 9999 else "oltre"}'] = {'voci': len(sel), 'complete': sum(1 for v in sel if cat['completa'](v))}
    return out


def selftest():
    cat = CATEGORIE['regioni']
    q = query(cat, (10, 14))
    assert 'FILTER(?links >= 10 && ?links <= 14)' in q and 'wdt:P1082' in q and 'wd:Q10864048' in q, q
    righe = [{'x': {'value': 'http://www.wikidata.org/entity/Q1'}, 'xLabel': {'value': 'Tuscany'}, 'links': {'value': '150'},
              **{n: {'value': 'true'} for n in cat['indizi']}},
             {'x': {'value': 'http://www.wikidata.org/entity/Q2'}, 'xLabel': {'value': 'Q2'}, 'links': {'value': '20'}},
             {'x': {'value': 'http://www.wikidata.org/entity/Q3'}, 'xLabel': {'value': 'Foo'}, 'links': {'value': '12'},
              'paese': {'value': 'true'}}]
    voci = righe_in_voci(righe, cat)
    assert set(voci) == {'Q1', 'Q3'} and cat['completa'](voci['Q1']) and not cat['completa'](voci['Q3'])
    r = riassunto(voci, cat)
    assert r['voci'] == 2 and r['complete'] == 1 and r['per_fascia']['10-14']['voci'] == 1, r
    print('ok')


if __name__ == '__main__':
    ap = argparse.ArgumentParser()
    ap.add_argument('--solo', choices=list(CATEGORIE))
    ap.add_argument('--out', default='geografia-conteggi.json')
    ap.add_argument('--grezzo', default='geografia-grezzo.json')
    ap.add_argument('--selftest', action='store_true')
    a = ap.parse_args()
    if a.selftest:
        selftest()
        sys.exit(0)
    riass, grezzo = {}, {}
    for nome, cat in CATEGORIE.items():
        if a.solo and a.solo != nome:
            continue
        voci, saltate = conta(nome, cat)
        riass[nome] = dict(riassunto(voci, cat), fasce_saltate=[list(f) for f in saltate])
        grezzo[nome] = voci
    json.dump(riass, open(a.out, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    json.dump(grezzo, open(a.grezzo, 'w', encoding='utf-8'), ensure_ascii=False, separators=(',', ':'))
    print('\nRIASSUNTO')
    for nome, r in riass.items():
        print(f"  {nome}: {r['voci']} voci, {r['complete']} con gli indizi completi; per indizio {r['per_indizio']}")
        if r['fasce_saltate']:
            print('    fasce saltate:', r['fasce_saltate'])
    print(f'Salvati {a.out} e {a.grezzo}')
