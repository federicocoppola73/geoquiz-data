#!/usr/bin/env python3
"""Quante citta', monumenti, regioni e luoghi naturali del mondo hanno gli indizi per un quiz? (dati di Wikidata, CC0)

Uso (dal proprio computer, serve Internet; solo libreria standard di Python 3.9+):
    python conta_geografia.py                 # tutte e tre le categorie
    python conta_geografia.py --solo citta    # citta | monumenti | regioni | montagne | vulcani | laghi | fiumi | isole | deserti | cascate
    python conta_geografia.py --solo natura   # le sette categorie di geografia fisica insieme
    python conta_geografia.py --selftest

Le richieste vanno a QLever (https://qlever.dev, copia di Wikidata aggiornata ogni tanto, molto piu' veloce del servizio ufficiale che
interrompe queste query dopo 60 secondi). Per ogni categoria: una richiesta con l'elenco delle voci (con il numero di pagine Wikipedia:
piu' pagine = piu' noto) e una per ogni indizio (popolazione, anno, architetto...) con le voci che lo hanno.
Tutto quello che scarica resta in geografia-cache-conteggio.json: se una richiesta fallisce basta rilanciare, riparte da li'.
Scrive geografia-conteggi.json (riassunto) e geografia-grezzo.json (le voci, per estrai_geografia.py).
"""
import argparse, json, os, re, sys, time, urllib.parse, urllib.request

ENDPOINT = 'https://qlever.dev/api/wikidata'
UA = 'GeoQuizDataBuilder/0.3 (info.fc.developer@gmail.com)'
PREFISSI = ('PREFIX wd: <http://www.wikidata.org/entity/> PREFIX wdt: <http://www.wikidata.org/prop/direct/> '
            'PREFIX wikibase: <http://wikiba.se/ontology#> PREFIX rdfs: <http://www.w3.org/2000/01/rdf-schema#> ')

# Ogni categoria: classi Wikidata (si prendono le istanze della classe e di tutte le sue sottoclassi), fasce di pagine Wikipedia
# (la piu' bassa e' la soglia), indizi (nome -> proprieta') e regola per "completa".
CATEGORIE = {
    'citta': {
        'classi': ['Q515', 'Q1549591', 'Q5119', 'Q1637706', 'Q200250'],   # citta', grande citta', capitale, citta' con milioni di abitanti, metropoli
        'fasce': [(60, 9999), (40, 59), (30, 39), (22, 29)],
        'indizi': {'paese': 'P17', 'popolazione': 'P1082', 'coordinate': 'P625', 'fondazione': 'P571', 'altitudine': 'P2044',
                   'superficie': 'P2046', 'regione': 'P131', 'fiume_mare': 'P206'},
        # completa: paese, coordinate, popolazione e almeno un altro tra fondazione, altitudine, superficie
        'completa': lambda f: f['paese'] and f['coordinate'] and f['popolazione'] and (f['fondazione'] or f['altitudine'] or f['superficie']),
    },
    'monumenti': {
        # classi da monumento (non "struttura architettonica" o "attrazione turistica": troppo larghe, fanno entrare stadi, aeroporti, strade e citta')
        'classi': ['Q4989906', 'Q23413', 'Q16560', 'Q2977', 'Q16970', 'Q32815', 'Q44539', 'Q34627', 'Q12518', 'Q12280', 'Q11303', 'Q179700',
                   'Q839954', 'Q57821', 'Q109607', 'Q5003624', 'Q12323', 'Q42948', 'Q12284', 'Q33506', 'Q1081138'],
        'fasce': [(60, 9999), (40, 59), (30, 39)],
        # tipologia mostrata come indizio: la prima che corrisponde, dalla piu' specifica alla piu' generica (una cattedrale e' anche una chiesa)
        'tipi': ['Q12280', 'Q11303', 'Q12518', 'Q2977', 'Q32815', 'Q34627', 'Q44539', 'Q16970', 'Q23413', 'Q16560', 'Q57821', 'Q42948', 'Q12323',
                 'Q12284', 'Q179700', 'Q33506', 'Q5003624', 'Q109607', 'Q839954', 'Q1081138', 'Q4989906'],
        # luogo = dove si trova (di solito la citta'); regione = un livello sopra (regione o provincia); misure: altezza, lunghezza o superficie
        'indizi': {'paese': 'P17', 'coordinate': 'P625', 'costruzione': 'P571', 'architetto': 'P84', 'stile': 'P149', 'altezza': 'P2048',
                   'luogo': 'P131', 'unesco': 'P757', 'lunghezza': 'P2043', 'superficie': 'P2046', 'regione': 'P131/wdt:P131'},
        # completa: il paese e almeno altri 4 indizi tra coordinate, anno, architetto, stile, misure, luogo, regione, UNESCO
        'completa': lambda f: f['paese'] and sum(1 for n in ('coordinate', 'costruzione', 'architetto', 'stile', 'altezza', 'lunghezza', 'superficie', 'luogo', 'regione', 'unesco') if f[n]) >= 4,
    },
    'regioni': {
        'classi': ['Q10864048', 'Q13220204'],   # divisione amministrativa di primo livello (e di secondo livello)
        'fasce': [(40, 9999), (25, 39), (15, 24), (10, 14)],
        'indizi': {'paese': 'P17', 'popolazione': 'P1082', 'superficie': 'P2046', 'capoluogo': 'P36', 'coordinate': 'P625', 'codice': 'P300'},
        # completa: paese, popolazione, superficie e capoluogo
        'completa': lambda f: f['paese'] and f['popolazione'] and f['superficie'] and f['capoluogo'],
    },

    # --- Geografia fisica (quarta sfida "Natura ID"): una categoria per tipo di luogo; l'app le fonde in un'unica sfida ---
    'montagne': {
        'classi': ['Q8502'],   # montagna
        'fasce': [(50, 9999), (35, 49), (25, 34), (18, 24), (12, 17)],
        'indizi': {'paese': 'P17', 'coordinate': 'P625', 'altitudine': 'P2044', 'prominenza': 'P2660', 'catena': 'P4552', 'regione': 'P131'},
        # completa: paese, altitudine e almeno un altro tra prominenza, catena, regione
        'completa': lambda f: f['paese'] and f['coordinate'] and f['altitudine'] and (f['prominenza'] or f['catena'] or f['regione']),
    },
    'vulcani': {
        'classi': ['Q8072'],   # vulcano
        'fasce': [(30, 9999), (20, 29), (12, 19)],
        'indizi': {'paese': 'P17', 'coordinate': 'P625', 'altitudine': 'P2044', 'prominenza': 'P2660', 'catena': 'P4552', 'regione': 'P131'},
        'completa': lambda f: f['paese'] and f['coordinate'] and f['altitudine'] and (f['prominenza'] or f['catena'] or f['regione']),
    },
    'laghi': {
        'classi': ['Q23397'],   # lago
        'fasce': [(40, 9999), (30, 39), (22, 29), (15, 21), (12, 14)],
        'indizi': {'paese': 'P17', 'coordinate': 'P625', 'superficie': 'P2046', 'profondita': 'P4511', 'altitudine': 'P2044', 'emissario': 'P201', 'regione': 'P131'},
        # completa: paese, superficie e almeno un altro tra profondita', altitudine, emissario
        'completa': lambda f: f['paese'] and f['coordinate'] and f['superficie'] and (f['profondita'] or f['altitudine'] or f['emissario']),
    },
    'fiumi': {
        'classi': ['Q4022'],   # fiume
        'fasce': [(50, 9999), (35, 49), (25, 34), (18, 24), (12, 17)],
        'indizi': {'paese': 'P17', 'coordinate': 'P625', 'lunghezza': 'P2043', 'bacino': 'P2053', 'portata': 'P2225', 'sorgente': 'P885', 'foce': 'P403'},
        # completa: paese, lunghezza e almeno un altro tra foce, sorgente, bacino, portata
        'completa': lambda f: f['paese'] and f['coordinate'] and f['lunghezza'] and (f['foce'] or f['sorgente'] or f['bacino'] or f['portata']),
    },
    'isole': {
        'classi': ['Q23442'],   # isola
        'fasce': [(40, 9999), (30, 39), (22, 29), (15, 21), (12, 14)],
        'indizi': {'paese': 'P17', 'coordinate': 'P625', 'superficie': 'P2046', 'popolazione': 'P1082', 'altitudine': 'P2044', 'arcipelago': 'P361'},
        # completa: paese, superficie e almeno un altro tra popolazione, altitudine, arcipelago
        'completa': lambda f: f['paese'] and f['coordinate'] and f['superficie'] and (f['popolazione'] or f['altitudine'] or f['arcipelago']),
    },
    'deserti': {
        'classi': ['Q8514'],   # deserto
        'fasce': [(25, 9999), (18, 24), (12, 17)],
        'indizi': {'paese': 'P17', 'coordinate': 'P625', 'superficie': 'P2046', 'regione': 'P131'},
        # completa: paese, coordinate e almeno uno tra superficie e regione (i deserti sono pochi: regola larga)
        'completa': lambda f: f['paese'] and f['coordinate'] and (f['superficie'] or f['regione']),
    },
    'cascate': {
        'classi': ['Q34038'],   # cascata
        'fasce': [(25, 9999), (18, 24), (12, 17)],
        'indizi': {'paese': 'P17', 'coordinate': 'P625', 'altezza': 'P2048', 'fiume_mare': 'P206', 'regione': 'P131'},
        'completa': lambda f: f['paese'] and f['coordinate'] and f['altezza'] and (f['fiume_mare'] or f['regione']),
    },
}

# Gruppi di categorie: --solo natura = le sette di geografia fisica
GRUPPI = {'natura': ['montagne', 'vulcani', 'laghi', 'fiumi', 'isole', 'deserti', 'cascate']}


def selezionate(solo):
    """Nomi delle categorie scelte con --solo (una categoria, un gruppo, oppure tutte se vuoto)."""
    if not solo:
        return list(CATEGORIE)
    return GRUPPI.get(solo, [solo])



def sparql(q, tries=3):
    url = ENDPOINT + '?' + urllib.parse.urlencode({'query': PREFISSI + q})
    for n in range(tries):
        try:
            req = urllib.request.Request(url, headers={'User-Agent': UA, 'Accept': 'application/sparql-results+json'})
            with urllib.request.urlopen(req, timeout=300) as r:
                return json.load(r)['results']['bindings']
        except Exception as e:
            print(f'    tentativo {n + 1} fallito ({str(e)[:100]}); riprovo tra {10 * (n + 1)}s', file=sys.stderr)
            time.sleep(10 * (n + 1))
    return None


def qid(uri):
    m = re.search(r'/(Q\d+)$', uri or '')
    return m.group(1) if m else None


def soglia(cat):
    return min(lo for lo, _ in cat['fasce'])


def filtro(cat):
    """Parte comune: voci delle classi della categoria (con le sottoclassi) e con abbastanza pagine Wikipedia."""
    classi = ' '.join('wd:' + c for c in cat['classi'])
    # Prima si cercano i tipi (la classe e le sue sottoclassi: poche centinaia), poi le voci di quei tipi: molto piu' leggero
    # del percorso P31/P279* applicato a tutti gli elementi, che per vulcani e laghi andava in timeout.
    return f'VALUES ?c {{ {classi} }} ?t wdt:P279* ?c . ?x wdt:P31 ?t . ?x wikibase:sitelinks ?links . FILTER(?links >= {soglia(cat)})'


def query_voci(cat):
    return f'SELECT DISTINCT ?x ?links WHERE {{ {filtro(cat)} }}'


def query_proprieta(cat, prop):
    return f'SELECT DISTINCT ?x WHERE {{ {filtro(cat)} ?x wdt:{prop} ?v }}'


def salva(cache):
    json.dump(cache, open(cache['_file'], 'w', encoding='utf-8'), separators=(',', ':'))


def nuova_cache(nome):
    c = json.load(open(nome, encoding='utf-8')) if os.path.exists(nome) else {}
    c.setdefault('voci', {})
    c.setdefault('prop', {})
    c['_file'] = nome
    return c


def elenca(cache, nome, cat):
    if nome not in cache['voci']:
        print('  elenco delle voci ...', flush=True)
        righe = sparql(query_voci(cat))
        if righe is None:
            return None
        cache['voci'][nome] = {qid(r['x']['value']): int(r['links']['value']) for r in righe if qid(r['x']['value'])}
        salva(cache)
    return cache['voci'][nome]


def controlla_indizi(cache, nome, cat):
    """Per ogni indizio le voci che lo hanno. Restituisce {indizio: set di id} e gli indizi non riusciti."""
    fatti = cache['prop'].setdefault(nome, {})
    mancati = []
    for ind, prop in cat['indizi'].items():
        if prop not in fatti:
            print(f'  indizio {ind} ({prop}) ...', flush=True)
            righe = sparql(query_proprieta(cat, prop))
            if righe is None:
                mancati.append(ind)
                print('    SALTATO (richiesta fallita)')
                continue
            fatti[prop] = sorted({qid(r['x']['value']) for r in righe} - {None})
            salva(cache)
            time.sleep(1)
    return {ind: set(fatti.get(prop, [])) for ind, prop in cat['indizi'].items()}, mancati


def riassunto(voci, ha, cat):
    flag = {i: {n: i in ha[n] for n in cat['indizi']} for i in voci}
    ok = {i for i in voci if cat['completa'](flag[i])}
    out = {'voci': len(voci), 'complete': len(ok), 'per_indizio': {n: sum(1 for i in voci if i in ha[n]) for n in cat['indizi']}, 'per_fascia': {}}
    for lo, hi in cat['fasce']:
        sel = [i for i, l in voci.items() if lo <= l <= hi]
        out['per_fascia'][f'{lo}-{hi if hi < 9999 else "oltre"}'] = {'voci': len(sel), 'complete': sum(1 for i in sel if i in ok)}
    return out, flag


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('--solo', choices=list(CATEGORIE) + list(GRUPPI), help='una categoria, oppure natura = le sette di geografia fisica')
    ap.add_argument('--out', default='geografia-conteggi.json')
    ap.add_argument('--grezzo', default='geografia-grezzo.json')
    ap.add_argument('--cache', default='geografia-cache-conteggio.json')
    ap.add_argument('--ricomincia', action='store_true', help="scarta quanto gia' scaricato per le categorie scelte (dopo aver cambiato le classi)")
    ap.add_argument('--selftest', action='store_true')
    a = ap.parse_args(argv)
    if a.selftest:
        return selftest()
    cache = nuova_cache(a.cache)
    riass = json.load(open(a.out, encoding='utf-8')) if os.path.exists(a.out) else {}
    grezzo = json.load(open(a.grezzo, encoding='utf-8')) if os.path.exists(a.grezzo) else {}
    for nome, cat in CATEGORIE.items():
        if nome not in selezionate(a.solo):
            continue
        print(f'\n== {nome} ==')
        if a.ricomincia:
            cache['voci'].pop(nome, None)
            cache['prop'].pop(nome, None)
        voci = elenca(cache, nome, cat)
        if voci is None:
            print('  ELENCO NON RIUSCITO: rilancia lo script')
            continue
        ha, mancati = controlla_indizi(cache, nome, cat)
        riass[nome], flag = riassunto(voci, ha, cat)
        riass[nome]['indizi_mancati'] = mancati
        grezzo[nome] = {i: {'nome': '', 'links': l, **flag[i]} for i, l in voci.items()}
        print(f"  {riass[nome]['voci']} voci, {riass[nome]['complete']} con gli indizi completi")
    json.dump(riass, open(a.out, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    json.dump(grezzo, open(a.grezzo, 'w', encoding='utf-8'), ensure_ascii=False, separators=(',', ':'))
    print('\nRIASSUNTO')
    for nome, r in riass.items():
        print(f"  {nome}: {r['voci']} voci, {r['complete']} con gli indizi completi; per indizio {r['per_indizio']}")
        print(f"    per fascia: {r['per_fascia']}")
        if r['indizi_mancati']:
            print('    DA RIFARE (rilancia lo script): indizi mancati', r['indizi_mancati'])
    print(f'Salvati {a.out} e {a.grezzo}')


def selftest():
    cat = CATEGORIE['regioni']
    q = query_voci(cat)
    assert 'wdt:P31/wdt:P279* ?c' in q and 'VALUES ?c { wd:Q10864048 wd:Q13220204 }' in q and 'FILTER(?links >= 10)' in q, q
    assert query_proprieta(cat, 'P1082').endswith('?x wdt:P1082 ?v }')
    assert soglia(cat) == 10 and soglia(CATEGORIE['citta']) == 22

    assert set(CATEGORIE['monumenti']['tipi']) == set(CATEGORIE['monumenti']['classi']) and len(CATEGORIE['monumenti']['tipi']) == 21
    for nome in GRUPPI['natura']:
        c = CATEGORIE[nome]
        assert c['classi'] and c['fasce'] and c['indizi'] and soglia(c) == min(lo for lo, _ in c['fasce']), nome
        tutti = {n: True for n in c['indizi']}
        nessuno = {n: False for n in c['indizi']}
        assert c['completa'](tutti) and not c['completa'](nessuno), nome
    assert selezionate('natura') == GRUPPI['natura'] and selezionate('citta') == ['citta'] and len(selezionate(None)) == len(CATEGORIE)
    ent = lambda i: {'value': 'http://www.wikidata.org/entity/' + i}
    voci_finte = {'Q1': 150, 'Q3': 12, 'Q4': 30}
    ha_finto = {'P17': {'Q1', 'Q3', 'Q4'}, 'P1082': {'Q1', 'Q4'}, 'P2046': {'Q1', 'Q4'}, 'P36': {'Q1'}, 'P625': {'Q1'}, 'P300': set()}

    def finto(q, tries=3):
        if 'wikibase:sitelinks' in q and 'wdt:P1' not in q.split('FILTER')[1] and '?v }' not in q:
            return [{'x': ent(i), 'links': {'value': str(l)}} for i, l in voci_finte.items()]
        p = re.search(r'\?x wdt:(P\d+) \?v', q).group(1)
        return [{'x': ent(i)} for i in ha_finto[p]]
    globals()['sparql'] = finto
    globals()['time'] = type('T', (), {'sleep': staticmethod(lambda s: None)})
    cache = nuova_cache('/tmp/geo-conta-selftest.json')
    cache['_file'] = '/tmp/geo-conta-selftest.json'
    voci = elenca(cache, 'regioni', cat)
    assert voci == voci_finte
    ha, mancati = controlla_indizi(cache, 'regioni', cat)
    assert mancati == []
    r, flag = riassunto(voci, ha, cat)
    assert cat['completa'](flag['Q1']) and not cat['completa'](flag['Q3']) and not cat['completa'](flag['Q4'])
    assert r['voci'] == 3 and r['complete'] == 1 and r['per_fascia']['40-oltre'] == {'voci': 1, 'complete': 1}, r
    assert r['per_fascia']['10-14'] == {'voci': 1, 'complete': 0}, r
    os.remove('/tmp/geo-conta-selftest.json')
    print('ok')


if __name__ == '__main__':
    main()
