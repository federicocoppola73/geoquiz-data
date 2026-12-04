#!/usr/bin/env python3
"""Fase 2 dei dati di geografia: per le voci con gli indizi completi scarica i valori veri e i nomi in 5 lingue (Wikidata, CC0).

Prima si lancia conta_geografia.py (produce geografia-grezzo.json: elenco delle voci e dei loro indizi). Poi, dalla stessa cartella:
    python estrai_geografia.py                    # tutte le categorie
    python estrai_geografia.py --solo regioni     # citta | monumenti | regioni
    python estrai_geografia.py --max 3000         # al massimo 3000 voci per categoria (le piu' note)
    python estrai_geografia.py --selftest

Per ogni indizio fa una richiesta semplice a gruppi di voci (niente query pesanti: se una fallisce si riprova), poi scarica i nomi
in en/it/es/fr/de delle voci e di tutto cio' a cui rimandano (paesi, regioni, capoluoghi, architetti, stili...), piu' codice ISO e continente
dei paesi. Si puo' interrompere e rilanciare: i risultati gia' scaricati restano in geografia-cache.json.
Scrive geografia-dati.json.
"""
import argparse, json, os, re, sys, time, urllib.parse, urllib.request

from conta_geografia import CATEGORIE

ENDPOINT = 'https://qlever.dev/api/wikidata'   # copia di Wikidata, molto piu' veloce del servizio ufficiale
UA = 'GeoQuizDataBuilder/0.3 (info.fc.developer@gmail.com)'
PREFISSI = ('PREFIX wd: <http://www.wikidata.org/entity/> PREFIX wdt: <http://www.wikidata.org/prop/direct/> '
            'PREFIX wikibase: <http://wikiba.se/ontology#> PREFIX rdfs: <http://www.w3.org/2000/01/rdf-schema#> ')
LINGUE = ['en', 'it', 'es', 'fr', 'de']
GRUPPO = 150

# Come leggere il valore di ogni indizio.
TIPO = {'coordinate': 'punto', 'popolazione': 'num', 'altitudine': 'num', 'superficie': 'num', 'altezza': 'num',
        'fondazione': 'anno', 'costruzione': 'anno', 'codice': 'testo', 'unesco': 'testo',
        'paese': 'entita', 'regione': 'entita', 'fiume_mare': 'entita', 'architetto': 'entita', 'stile': 'entita',
        'luogo': 'entita', 'capoluogo': 'entita'}


def sparql(q, tries=4):
    url = ENDPOINT + '?' + urllib.parse.urlencode({'query': PREFISSI + q})
    for n in range(tries):
        try:
            req = urllib.request.Request(url, headers={'User-Agent': UA, 'Accept': 'application/sparql-results+json'})
            with urllib.request.urlopen(req, timeout=300) as r:
                return json.load(r)['results']['bindings']
        except Exception as e:
            print(f'    tentativo {n + 1} fallito ({str(e)[:100]}); riprovo tra {8 * (n + 1)}s', file=sys.stderr)
            time.sleep(8 * (n + 1))
    return None


def qid(uri):
    m = re.search(r'/(Q\d+)$', uri or '')
    return m.group(1) if m else None


def leggi(tipo, raw):
    """Valore grezzo di Wikidata -> valore pulito (None se inutilizzabile)."""
    if tipo == 'entita':
        return qid(raw)
    if tipo == 'anno':
        m = re.match(r'^(-?\d{1,6})-', raw)
        return int(m.group(1)) if m else None
    if tipo == 'num':
        try:
            v = float(raw)
        except ValueError:
            return None
        return int(v) if v == int(v) else round(v, 2)
    if tipo == 'punto':
        m = re.match(r'^Point\(\s*(-?[\d.eE+-]+)\s+(-?[\d.eE+-]+)\s*\)$', raw, re.I)
        return [round(float(m.group(2)), 3), round(float(m.group(1)), 3)] if m else None   # [latitudine, longitudine]
    return raw.strip() or None


def gruppi(ids, n=GRUPPO):
    ids = sorted(ids)
    return [ids[i:i + n] for i in range(0, len(ids), n)]


def valori_in(ids):
    return 'VALUES ?x { ' + ' '.join('wd:' + i for i in ids) + ' }'


def scarica_proprieta(cache, prop, ids):
    """Per ogni gruppo di voci non ancora fatto chiede ?x wdt:prop ?v e salva i valori grezzi in cache."""
    fatte = cache['fatto'].setdefault(prop, {})
    valori = cache['valori'].setdefault(prop, {})
    mancanti = [i for i in ids if i not in fatte]
    for g in gruppi(mancanti):
        righe = sparql(f'SELECT ?x ?v WHERE {{ {valori_in(g)} ?x wdt:{prop} ?v }}')
        if righe is None:
            print(f'    gruppo di {len(g)} voci saltato per {prop} (si recupera rilanciando)')
            continue
        for r in righe:
            lista = valori.setdefault(qid(r['x']['value']), [])
            if r['v']['value'] not in lista:
                lista.append(r['v']['value'])
        for i in g:
            fatte[i] = 1
        salva(cache)
        time.sleep(1.5)


def scarica_etichette(cache, ids):
    fatte = cache['et_fatto']
    et = cache['et']
    for g in gruppi([i for i in ids if i not in fatte]):
        langs = ', '.join(f'"{l}"' for l in LINGUE)
        righe = sparql(f'SELECT ?x ?l WHERE {{ {valori_in(g)} ?x rdfs:label ?l FILTER(LANG(?l) IN ({langs})) }}')
        if righe is None:
            print(f'    gruppo di {len(g)} nomi saltato (si recupera rilanciando)')
            continue
        for r in righe:
            et.setdefault(qid(r['x']['value']), {})[r['l']['xml:lang']] = r['l']['value']
        for i in g:
            fatte[i] = 1
        salva(cache)
        time.sleep(1.5)


def salva(cache, nome=None):
    json.dump(cache, open(nome or cache['_file'], 'w', encoding='utf-8'), ensure_ascii=False, separators=(',', ':'))


def nuova_cache(nome):
    if os.path.exists(nome):
        c = json.load(open(nome, encoding='utf-8'))
    else:
        c = {}
    for k in ('fatto', 'valori', 'et', 'et_fatto'):
        c.setdefault(k, {})
    c['_file'] = nome
    return c


def scegli(voci, cat, massimo):
    ok = [(i, v) for i, v in voci.items() if cat['completa'](v)]
    ok.sort(key=lambda t: -t[1]['links'])
    return ok[:massimo] if massimo else ok


def costruisci(cache, categoria, scelte, cat):
    """Voci pulite di una categoria: nome, notorieta', valori letti. Scarta quelle senza nome inglese o ormai non complete."""
    out = []
    for i, v in scelte:
        valori = {}
        for nome, prop in cat['indizi'].items():
            letti = [x for x in (leggi(TIPO[nome], raw) for raw in cache['valori'].get(prop, {}).get(i, [])) if x is not None]
            if letti:
                valori[nome] = letti[0] if TIPO[nome] != 'entita' else letti   # le entita' possono essere piu' d'una (es. due fiumi)
        completo = {n: bool(valori.get(n)) for n in cat['indizi']}
        nomi = cache['et'].get(i, {})
        if 'en' not in nomi or not cat['completa'](completo):
            continue
        out.append({'i': i, 'l': v['links'], 'n': nomi, 'v': valori})
    return out


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('--solo', choices=list(CATEGORIE))
    ap.add_argument('--grezzo', default='geografia-grezzo.json')
    ap.add_argument('--cache', default='geografia-cache.json')
    ap.add_argument('--out', default='geografia-dati.json')
    ap.add_argument('--max', type=int, default=0, help='al massimo N voci per categoria (le piu\' note); 0 = tutte')
    ap.add_argument('--selftest', action='store_true')
    a = ap.parse_args(argv)
    if a.selftest:
        return selftest()
    grezzo = json.load(open(a.grezzo, encoding='utf-8'))
    cache = nuova_cache(a.cache)
    risultato, riferiti = {}, set()
    for nome, cat in CATEGORIE.items():
        if a.solo and a.solo != nome or nome not in grezzo:
            continue
        scelte = scegli(grezzo[nome], cat, a.max)
        print(f'\n== {nome}: {len(scelte)} voci complete ==')
        ids = [i for i, _ in scelte]
        for ind, prop in cat['indizi'].items():
            print(f'  {ind} ({prop}) ...', flush=True)
            scarica_proprieta(cache, prop, ids)
        scarica_etichette(cache, ids)
        risultato[nome] = costruisci(cache, nome, scelte, cat)
        for voce in risultato[nome]:
            for ind, val in voce['v'].items():
                if TIPO[ind] == 'entita':
                    riferiti.update(val)
        print(f'  {len(risultato[nome])} voci pronte')
    print(f'\n== nomi di {len(riferiti)} luoghi, persone e stili collegati ==')
    scarica_etichette(cache, riferiti)
    paesi = {p for cat in risultato.values() for v in cat for p in v['v'].get('paese', [])}
    print(f'== codice ISO e continente di {len(paesi)} paesi ==')
    scarica_proprieta(cache, 'P297', paesi)
    scarica_proprieta(cache, 'P30', paesi)
    continenti = {leggi('entita', r) for p in paesi for r in cache['valori'].get('P30', {}).get(p, [])}
    scarica_etichette(cache, continenti - {None})
    entita = {}
    for q in riferiti | paesi | continenti:
        if q in cache['et']:
            e = {'n': cache['et'][q]}
            iso = cache['valori'].get('P297', {}).get(q)
            cont = [leggi('entita', r) for r in cache['valori'].get('P30', {}).get(q, [])]
            if iso:
                e['c'] = iso[0]
            if cont and cont[0]:
                e['k'] = cont[0]
            entita[q] = e
    json.dump({'creato': time.strftime('%Y-%m-%d'), 'fonte': 'Wikidata (CC0 1.0), https://www.wikidata.org', 'voci': risultato, 'entita': entita},
              open(a.out, 'w', encoding='utf-8'), ensure_ascii=False, separators=(',', ':'))
    print('\nRIASSUNTO')
    for nome, voci in risultato.items():
        print(f'  {nome}: {len(voci)} voci')
    print(f'Salvato {a.out}')


def selftest():
    assert leggi('anno', '1889-03-31T00:00:00Z') == 1889 and leggi('anno', '-0044-03-15T00:00:00Z') == -44
    assert leggi('num', '2148271') == 2148271 and leggi('num', '12.456') == 12.46 and leggi('num', 'x') is None
    assert leggi('punto', 'Point(2.3522 48.8566)') == [48.857, 2.352] and leggi('punto', 'POINT(11.254167 43.771389)') == [43.771, 11.254] and leggi('num', '360603.0') == 360603 and leggi('punto', 'boh') is None
    assert leggi('entita', 'http://www.wikidata.org/entity/Q142') == 'Q142' and leggi('entita', 'http://x/y') is None
    assert gruppi(['Q3', 'Q1', 'Q2'], 2) == [['Q1', 'Q2'], ['Q3']]
    # Giro completo con Wikidata finto: una regione con tutti gli indizi, una senza capoluogo.
    cat = CATEGORIE['regioni']
    dati = {'P17': {'Q1': 'http://www.wikidata.org/entity/Q38', 'Q2': 'http://www.wikidata.org/entity/Q38'},
            'P1082': {'Q1': '4000000', 'Q2': '1000'}, 'P2046': {'Q1': '23000.5', 'Q2': '10'},
            'P36': {'Q1': 'http://www.wikidata.org/entity/Q2044'}, 'P625': {'Q1': 'Point(11.0 43.5)'}, 'P300': {'Q1': 'IT-52'},
            'P297': {'Q38': 'IT'}, 'P30': {'Q38': 'http://www.wikidata.org/entity/Q46'}}
    nomi = {'Q1': {'en': 'Tuscany', 'it': 'Toscana'}, 'Q2': {'en': 'Foo'}, 'Q38': {'en': 'Italy', 'it': 'Italia'}, 'Q2044': {'en': 'Florence'}, 'Q46': {'en': 'Europe'}}

    def finto(q):
        if 'rdfs:label' in q:
            ids = re.findall(r'wd:(Q\d+)', q)
            return [{'x': {'value': 'http://www.wikidata.org/entity/' + i}, 'l': {'value': t, 'xml:lang': l}} for i in ids for l, t in nomi.get(i, {}).items()]
        prop = re.search(r'wdt:(P\d+)', q).group(1)
        ids = re.findall(r'wd:(Q\d+)', q)
        return [{'x': {'value': 'http://www.wikidata.org/entity/' + i}, 'v': {'value': dati[prop][i]}} for i in ids if i in dati.get(prop, {})]
    globals()['sparql'] = finto
    globals()['time'] = type('T', (), {'sleep': staticmethod(lambda s: None), 'strftime': staticmethod(time.strftime)})
    cache = nuova_cache('/tmp/geo-selftest-cache.json')
    cache['_file'] = '/tmp/geo-selftest-cache.json'
    voci = {'Q1': {'nome': 'Tuscany', 'links': 150, **{n: True for n in cat['indizi']}},
            'Q2': {'nome': 'Foo', 'links': 20, **{n: n in ('paese', 'popolazione', 'superficie') for n in cat['indizi']}}}
    scelte = scegli(voci, cat, 0)
    assert [i for i, _ in scelte] == ['Q1']
    for prop in cat['indizi'].values():
        scarica_proprieta(cache, prop, ['Q1', 'Q2'])
    scarica_etichette(cache, ['Q1', 'Q2'])
    out = costruisci(cache, 'regioni', scelte, cat)
    assert len(out) == 1 and out[0]['i'] == 'Q1' and out[0]['v']['popolazione'] == 4000000 and out[0]['v']['superficie'] == 23000.5
    assert out[0]['v']['paese'] == ['Q38'] and out[0]['v']['capoluogo'] == ['Q2044'] and out[0]['v']['coordinate'] == [43.5, 11.0], out
    assert out[0]['n']['it'] == 'Toscana'
    os.remove('/tmp/geo-selftest-cache.json')
    print('ok')


if __name__ == '__main__':
    main()
