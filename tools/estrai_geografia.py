#!/usr/bin/env python3
"""Fase 2 dei dati di geografia: per le voci con gli indizi completi scarica i valori veri e i nomi in 5 lingue (Wikidata via QLever, CC0).

Prima si lancia conta_geografia.py (produce geografia-grezzo.json: elenco delle voci e dei loro indizi). Poi, dalla stessa cartella:
    python estrai_geografia.py                    # tutte le categorie
    python estrai_geografia.py --solo regioni     # citta | monumenti | regioni | montagne | ... | natura (le sette di geografia fisica)
    python estrai_geografia.py --max 5000         # al massimo 5000 voci per categoria (le piu' note)
    python estrai_geografia.py --wikidata          # se QLever rifiuta (429): chiede a query.wikidata.org, a blocchi piccoli
    python estrai_geografia.py --selftest

Per ogni categoria fa una richiesta per indizio (valori), una per i nomi delle voci in en/it/es/fr/de, una per i nomi di cio' a cui rimandano
(paesi, regioni, capoluoghi, architetti, stili...) e una per codice ISO e continente dei paesi. Tutto resta in geografia-cache.json:
se una richiesta fallisce basta rilanciare, riparte da li'. Scrive geografia-dati.json.
"""
import argparse, hashlib, json, os, re, sys, time, urllib.parse, urllib.request

from conta_geografia import CATEGORIE, ENDPOINT, GRUPPI, PREFISSI, filtro, qid, selezionate, soglia

UA = 'GeoQuizDataBuilder/0.3 (info.fc.developer@gmail.com)'
LINGUE = ['en', 'it', 'es', 'fr', 'de']
IN_LINGUE = 'FILTER(LANG(?l) IN (' + ', '.join(f'"{l}"' for l in LINGUE) + '))'

# Come leggere il valore di ogni indizio.
TIPO = {'coordinate': 'punto', 'popolazione': 'num', 'altitudine': 'num', 'superficie': 'num', 'altezza': 'num', 'lunghezza': 'num',
        'prominenza': 'num', 'profondita': 'num', 'bacino': 'num', 'portata': 'num',
        'sorgente': 'entita', 'foce': 'entita', 'catena': 'entita', 'emissario': 'entita', 'arcipelago': 'entita',
        'fondazione': 'anno', 'costruzione': 'anno', 'codice': 'testo', 'unesco': 'testo',
        'paese': 'entita', 'regione': 'entita', 'fiume_mare': 'entita', 'architetto': 'entita', 'stile': 'entita',
        'luogo': 'entita', 'capoluogo': 'entita', 'tipo': 'entita'}


# Indizi con unita' di misura: su Wikidata ogni voce puo' usare la sua (m2, ettari, miglia quadrate, piedi...), quindi si legge il
# valore normalizzato in unita' SI (m, m2, m3/s) e lo si converte nell'unita' che l'app scrive a schermo.
CON_UNITA = {'superficie', 'altitudine', 'altezza', 'lunghezza', 'prominenza', 'profondita', 'bacino', 'portata'}
PREFISSI_SI = 'PREFIX p: <http://www.wikidata.org/prop/> PREFIX psn: <http://www.wikidata.org/prop/statement/value-normalized/> '
# Oltre questi valori (gia' convertiti) e' un errore di Wikidata: l'indizio si scarta.
MASSIMI = {'altitudine': 8850, 'prominenza': 8850, 'profondita': 11000, 'bacino': 8_000_000, 'portata': 250_000}


def converti(ind, categoria_, grezzo):
    """Valore SI -> unita' dell'app: km2 per superfici e bacini, km per i fiumi, m per il resto. None se inutilizzabile."""
    try:
        v = float(grezzo)
    except ValueError:
        return None
    if ind in ('superficie', 'bacino'):
        v /= 1e6
    elif ind == 'lunghezza' and categoria_ == 'fiumi':
        v /= 1000
        if v > 7000:
            return None
    return None if v > MASSIMI.get(ind, float('inf')) else str(v)


# Servizio ufficiale di Wikidata, usato con --wikidata: ha un limite di 60 s per richiesta, quindi solo a blocchi piccoli.
WDQS = 'https://query.wikidata.org/sparql'
USA_WDQS = False


def sparql(q, tries=6):
    parametri = urllib.parse.urlencode({'query': PREFISSI + q})
    server = WDQS if USA_WDQS else ENDPOINT
    url, corpo = (server, parametri.encode()) if len(parametri) > 3000 else (server + '?' + parametri, None)
    for n in range(tries):
        try:
            req = urllib.request.Request(url, data=corpo, headers={'User-Agent': UA, 'Accept': 'application/sparql-results+json'})
            with urllib.request.urlopen(req, timeout=600) as r:
                return json.load(r)['results']['bindings']
        except Exception as e:
            # 429 = troppe richieste ravvicinate: si aspetta molto di piu' (60 s, 120 s, ...) prima di riprovare
            pausa = 60 * (n + 1) if '429' in str(e) else 10 * (n + 1)
            print(f'    tentativo {n + 1} fallito ({str(e)[:100]}); riprovo tra {pausa}s', file=sys.stderr)
            time.sleep(pausa)
    return None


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


def salva(cache):
    json.dump(cache, open(cache['_file'], 'w', encoding='utf-8'), ensure_ascii=False, separators=(',', ':'))


def nuova_cache(nome):
    c = json.load(open(nome, encoding='utf-8')) if os.path.exists(nome) else {}
    c.setdefault('q', {})
    c['_file'] = nome
    return c


def esegui(cache, chiave, query, campi):
    """Una richiesta (o il suo risultato gia' in cache): righe come liste di valori nell'ordine di `campi`. None se fallisce."""
    if chiave not in cache['q']:
        print(f'  {chiave} ...', flush=True)
        righe = sparql(query)
        if righe is None:
            print('    SALTATA (richiesta fallita; rilancia lo script)')
            return None
        cache['q'][chiave] = [[r.get(c, {}).get('value') for c in campi] for r in righe]
        print(f'    {len(cache["q"][chiave])} righe')
        salva(cache)
        time.sleep(4)   # una pausa fra le richieste evita i 429 (troppe richieste) di QLever
    return cache['q'][chiave]


# Le categorie fino a questo numero di voci si interrogano a blocchi di identificativi: richieste molto piu' leggere del filtro
# completo (classi e sottoclassi), che per i monumenti QLever rifiuta con "429 Too Many Requests".
BLOCCO, MAX_A_BLOCCHI = 800, 3000


def esegui_voci(cache, chiave, query, campi, base, ids):
    """Come esegui(), ma `query` contiene {base}: se le voci sono poche la si spezza in blocchi VALUES ?x."""
    if chiave in cache['q'] or (len(ids) > MAX_A_BLOCCHI and not USA_WDQS):
        return esegui(cache, chiave, query.replace('{base}', base), campi)
    viste, righe, parziali = set(), [], []
    passo = BLOCCO // 2 if USA_WDQS else BLOCCO
    for i in range(0, len(ids), passo):
        blocco = 'VALUES ?x { ' + ' '.join('wd:' + q for q in ids[i:i + passo]) + ' }'
        k = f'{chiave}#{hashlib.sha1(blocco.encode()).hexdigest()[:10]}'
        parte = esegui(cache, k, query.replace('{base}', blocco), campi)
        if parte is None:
            return None
        parziali.append(k)
        for r in parte:
            if tuple(r) not in viste:
                viste.add(tuple(r))
                righe.append(r)
    cache['q'][chiave] = righe
    for k in parziali:
        del cache['q'][k]
    salva(cache)
    return righe


def aggiungi_nomi(et, righe):
    for q, testo, lingua in righe or []:
        if qid(q) and lingua in LINGUE:
            et.setdefault(qid(q), {})[lingua] = testo


def scegli(voci, cat, massimo):
    ok = [(i, v) for i, v in voci.items() if cat['completa'](v)]
    ok.sort(key=lambda t: -t[1]['links'])
    return ok[:massimo] if massimo else ok


def costruisci(valori, et, scelte, cat, tipi=None):
    """Voci pulite di una categoria: nome, notorieta', valori letti. Scarta quelle senza nome inglese o ormai non complete."""
    out = []
    for i, v in scelte:
        vals = {}
        for nome, prop in cat['indizi'].items():
            letti = [x for x in (leggi(TIPO[nome], raw) for raw in valori.get(prop, {}).get(i, [])) if x is not None]
            if letti:
                vals[nome] = letti[0] if TIPO[nome] != 'entita' else letti   # le entita' possono essere piu' d'una (es. due fiumi)
        completo = {n: bool(vals.get(n)) for n in cat['indizi']}
        if tipi and i in tipi:
            vals['tipo'] = [tipi[i]]   # calcolato, non e' una proprieta': non conta per "completa"
        nomi = et.get(i, {})
        if 'en' not in nomi or not cat['completa'](completo):
            continue
        out.append({'i': i, 'l': v['links'], 'n': nomi, 'v': vals})
    return out


def categoria(cache, nome, cat, scelte, et_entita, paesi_k):
    """Scarica e costruisce una categoria. Restituisce le voci pulite (o None se manca qualcosa di essenziale)."""
    sel = {i for i, _ in scelte}
    base = filtro(cat)
    ids = [i for i, _ in scelte]

    def voci(chiave, query, campi):
        return esegui_voci(cache, chiave, query, campi, base, ids)
    valori = {}
    for ind, prop in cat['indizi'].items():
        if ind in CON_UNITA:   # chiave diversa: i valori senza conversione rimasti in cache non vengono riusati
            chiave = f'{nome}:{prop}:si'
            query = f'{PREFISSI_SI}SELECT ?x ?v WHERE {{ {{base}} ?x p:{prop} ?s . ?s a wikibase:BestRank ; psn:{prop}/wikibase:quantityAmount ?v }}'
        else:
            chiave, query = f'{nome}:{prop}', f'SELECT ?x ?v WHERE {{ {{base}} ?x wdt:{prop} ?v }}'
        righe = voci(chiave, query, ['x', 'v'])
        if righe is None:
            return None
        dest = valori.setdefault(prop, {})
        for x, v in righe:
            if ind in CON_UNITA and v is not None:
                v = converti(ind, nome, v)
            if qid(x) in sel and v is not None:
                dest.setdefault(qid(x), []).append(v)
    et = {}
    righe = voci(f'{nome}:nomi', f'SELECT ?x ?l (LANG(?l) AS ?lang) WHERE {{ {{base}} ?x rdfs:label ?l {IN_LINGUE} }}', ['x', 'l', 'lang'])
    if righe is None:
        return None
    aggiungi_nomi(et, righe)
    for ind, prop in cat['indizi'].items():
        if TIPO[ind] == 'entita':
            aggiungi_nomi(et_entita, voci(f'{nome}:nomi-{prop}', f'SELECT DISTINCT ?e ?l (LANG(?l) AS ?lang) WHERE {{ {{base}} ?x wdt:{prop} ?e . ?e rdfs:label ?l {IN_LINGUE} }}', ['e', 'l', 'lang']))
    if 'paese' in cat['indizi']:
        for e, iso, k in voci(f'{nome}:paesi', f'SELECT DISTINCT ?e ?iso ?k WHERE {{ {{base}} ?x wdt:P17 ?e . ?e wdt:P297 ?iso . OPTIONAL {{ ?e wdt:P30 ?k }} }}', ['e', 'iso', 'k']) or []:
            if qid(e):
                paesi_k.setdefault(qid(e), {'c': iso, 'k': qid(k)})
        aggiungi_nomi(et_entita, voci(f'{nome}:nomi-continenti', f'SELECT DISTINCT ?e ?l (LANG(?l) AS ?lang) WHERE {{ {{base}} ?x wdt:P17 ?c . ?c wdt:P30 ?e . ?e rdfs:label ?l {IN_LINGUE} }}', ['e', 'l', 'lang']))
    tipi = {}
    if 'tipi' in cat:
        # la tipologia: per ogni classe (dalla piu' specifica) le voci che ne sono istanze; vince la prima che corrisponde
        for classe in cat['tipi']:
            filtro_tipo = f'?x wikibase:sitelinks ?links . FILTER(?links >= {soglia(cat)})'
            righe = esegui_voci(cache, f'{nome}:tipo-{classe}', f'SELECT DISTINCT ?x WHERE {{ VALUES ?c {{ wd:{classe} }} {{base}} ?x wdt:P31/wdt:P279* ?c }}', ['x'], filtro_tipo, ids)
            if righe is None:
                return None
            for (x,) in righe:
                if qid(x) in sel:
                    tipi.setdefault(qid(x), classe)
        elenco = ' '.join('wd:' + c for c in cat['tipi'])
        righe = esegui(cache, f'{nome}:nomi-tipi', f'SELECT DISTINCT ?e ?l (LANG(?l) AS ?lang) WHERE {{ VALUES ?e {{ {elenco} }} ?e rdfs:label ?l {IN_LINGUE} }}', ['e', 'l', 'lang'])
        if righe is None:
            return None
        aggiungi_nomi(et_entita, righe)
    return costruisci(valori, et, scelte, cat, tipi)


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('--solo', choices=list(CATEGORIE) + list(GRUPPI), help='una categoria, oppure natura = le sette di geografia fisica')
    ap.add_argument('--grezzo', default='geografia-grezzo.json')
    ap.add_argument('--cache', default='geografia-cache.json')
    ap.add_argument('--out', default='geografia-dati.json')
    ap.add_argument('--max', type=int, default=0, help="al massimo N voci per categoria (le piu' note); 0 = tutte")
    ap.add_argument('--ricomincia', action='store_true', help="scarta quanto gia' scaricato per le categorie scelte (dopo aver rifatto il conteggio)")
    ap.add_argument('--wikidata', action='store_true', help='usa query.wikidata.org invece di QLever, a blocchi piccoli')
    ap.add_argument('--selftest', action='store_true')
    a = ap.parse_args(argv)
    if a.selftest:
        return selftest()
    global USA_WDQS
    USA_WDQS = a.wikidata
    grezzo = json.load(open(a.grezzo, encoding='utf-8'))
    cache = nuova_cache(a.cache)
    risultato, et_entita, paesi_k = {}, {}, {}
    for nome, cat in CATEGORIE.items():
        if nome not in selezionate(a.solo) or nome not in grezzo:
            continue
        if a.ricomincia:
            for chiave in [k for k in cache['q'] if k.startswith(nome + ':')]:
                del cache['q'][chiave]
        scelte = scegli(grezzo[nome], cat, a.max)
        print(f'\n== {nome}: {len(scelte)} voci complete ==')
        voci = categoria(cache, nome, cat, scelte, et_entita, paesi_k)
        if voci is None:
            print('  CATEGORIA NON COMPLETATA: rilancia lo script')
            continue
        risultato[nome] = voci
        print(f'  {len(voci)} voci pronte')
    riferiti = {q for voci in risultato.values() for v in voci for ind, val in v['v'].items() if TIPO[ind] == 'entita' for q in val}
    continenti = {p['k'] for p in paesi_k.values() if p['k']}
    entita = {}
    for q in riferiti | set(paesi_k) | continenti:
        if q in et_entita:
            e = {'n': et_entita[q]}
            if paesi_k.get(q, {}).get('c'):
                e['c'] = paesi_k[q]['c']
            if paesi_k.get(q, {}).get('k'):
                e['k'] = paesi_k[q]['k']
            entita[q] = e
    if os.path.exists(a.out):   # con --solo si aggiorna soltanto cio' che e' stato rifatto, il resto resta com'era
        prima = json.load(open(a.out, encoding='utf-8'))
        risultato = {**prima['voci'], **risultato}
        entita = {**prima['entita'], **entita}
    json.dump({'creato': time.strftime('%Y-%m-%d'), 'fonte': 'Wikidata (CC0 1.0), https://www.wikidata.org', 'voci': risultato, 'entita': entita},
              open(a.out, 'w', encoding='utf-8'), ensure_ascii=False, separators=(',', ':'))
    print('\nRIASSUNTO')
    for nome, voci in risultato.items():
        print(f'  {nome}: {len(voci)} voci')
    print(f'  {len(entita)} luoghi, persone e stili collegati')
    print(f'Salvato {a.out}')


def selftest():
    assert leggi('anno', '1889-03-31T00:00:00Z') == 1889 and leggi('anno', '-0300-01-01T00:00:00Z') == -300
    assert leggi('num', '2148271') == 2148271 and leggi('num', '12.456') == 12.46 and leggi('num', 'x') is None and leggi('num', '360603.0') == 360603
    assert leggi('punto', 'POINT(11.254167 43.771389)') == [43.771, 11.254] and leggi('punto', 'boh') is None
    assert leggi('entita', 'http://www.wikidata.org/entity/Q142') == 'Q142' and leggi('entita', 'http://x/y') is None
    # Giro completo con QLever finto: una regione con tutti gli indizi, una senza capoluogo.
    assert converti('superficie', 'citta', '108800000') == '108.8' and converti('lunghezza', 'fiumi', '25066') == '25.066'
    assert converti('lunghezza', 'monumenti', '35673') == '35673.0' and converti('altitudine', 'montagne', '16390') is None
    cat = CATEGORIE['regioni']
    E = 'http://www.wikidata.org/entity/'
    dati = {'P17': [('Q1', E + 'Q38'), ('Q2', E + 'Q38')], 'P1082': [('Q1', '4000000.0'), ('Q2', '1000')], 'P2046': [('Q1', '23000500000'), ('Q2', '10')],
            'P36': [('Q1', E + 'Q2044')], 'P625': [('Q1', 'POINT(11.0 43.5)')], 'P300': [('Q1', 'IT-52')]}
    nomi = {'Q1': {'en': 'Tuscany', 'it': 'Toscana'}, 'Q2': {'en': 'Foo'}, 'Q38': {'en': 'Italy', 'it': 'Italia'}, 'Q2044': {'en': 'Florence'}, 'Q46': {'en': 'Europe'}}

    def riga(**kv):
        return {k: ({'value': E + v} if k in ('x', 'e', 'k') else {'value': v}) for k, v in kv.items()}

    def finto(q, tries=3):
        if 'rdfs:label' in q:
            chi = nomi if '?x rdfs:label' in q else {k: v for k, v in nomi.items() if k in ('Q38', 'Q2044', 'Q46')}
            var = 'x' if '?x rdfs:label' in q else 'e'
            return [{**riga(**{var: i}), 'l': {'value': t}, 'lang': {'value': l}} for i, d in chi.items() for l, t in d.items()]
        if 'wdt:P297' in q:
            return [{**riga(e='Q38'), 'iso': {'value': 'IT'}, **riga(k='Q46')}]
        p = re.search(r'(?:\?x wdt:(?=P\d+ \?v)|psn:)(P\d+)', q).group(1)
        return [{'x': {'value': E + i}, 'v': {'value': v}} for i, v in dati[p]]
    globals()['sparql'] = finto
    globals()['time'] = type('T', (), {'sleep': staticmethod(lambda s: None), 'strftime': staticmethod(time.strftime)})
    cache = nuova_cache('/tmp/geo-selftest-cache.json')
    cache['_file'] = '/tmp/geo-selftest-cache.json'
    voci = {'Q1': {'nome': '', 'links': 150, **{n: True for n in cat['indizi']}},
            'Q2': {'nome': '', 'links': 20, **{n: n in ('paese', 'popolazione', 'superficie') for n in cat['indizi']}}}
    scelte = scegli(voci, cat, 0)
    assert [i for i, _ in scelte] == ['Q1']
    et_entita, paesi_k = {}, {}
    out = categoria(cache, 'regioni', cat, scelte, et_entita, paesi_k)
    assert len(out) == 1 and out[0]['i'] == 'Q1' and out[0]['v']['popolazione'] == 4000000 and out[0]['v']['superficie'] == 23000.5
    assert out[0]['v']['paese'] == ['Q38'] and out[0]['v']['capoluogo'] == ['Q2044'] and out[0]['v']['coordinate'] == [43.5, 11.0], out
    assert out[0]['n']['it'] == 'Toscana' and et_entita['Q38']['it'] == 'Italia' and et_entita['Q46']['en'] == 'Europe'
    assert paesi_k == {'Q38': {'c': 'IT', 'k': 'Q46'}}, paesi_k
    os.remove('/tmp/geo-selftest-cache.json')
    print('ok')


if __name__ == '__main__':
    main()
