#!/usr/bin/env python3
"""Trasforma geografia-dati.json (output di estrai_geografia.py) nei file compatti che l'app scarica, con manifest e impronte.

Uso (dalla cartella tools):
    python pubblica_geografia.py                     # legge geografia-dati.json, scrive ../generated/wikidata-geografia/
    python pubblica_geografia.py --selftest

File prodotti (cartella generated/wikidata-geografia/):
    citta.json, monumenti.json, regioni.json, montagne.json, vulcani.json, laghi.json, fiumi.json, isole.json, deserti.json, cascate.json   elenchi di voci con gli indizi (chiavi corte, liste senza ripetizioni)
    nomi.json                                  nomi in en/it/es/fr/de dei luoghi, persone e stili collegati + paesi (ISO e continente)
    manifest.json                              versione, data, conteggi, byte e sha256 di ogni file
Le persone e i luoghi sono indicati con il codice Wikidata (Q...): i nomi uguali (due "London") non si confondono.
"""
import argparse, hashlib, json, os, sys, time

LINGUE = ['en', 'it', 'es', 'fr', 'de']
CONTINENTI = {'Q15': 'AF', 'Q46': 'EU', 'Q48': 'AS', 'Q49': 'NA', 'Q18': 'SA', 'Q538': 'OC', 'Q55643': 'OC', 'Q51': 'AN'}
MAX_LISTA = 3          # al massimo 3 luoghi/fiumi/architetti/stili per voce
POP_MINIMA_CITTA = 1000   # sotto questa popolazione una citta' entra solo se molto nota (almeno 60 pagine Wikipedia)


# chiave corta -> (indizio, tipo); chiavi gia' usate sopra hanno lo stesso significato (alt, sup, h, len, pop, pos, p, reg)
_P = {'p': ('paese', 'uno'), 'pos': ('coordinate', 'v')}
CAMPI_NATURA = {
    'montagne': {**_P, 'alt': ('altitudine', 'v'), 'prom': ('prominenza', 'v'), 'cat': ('catena', 'lista'), 'reg': ('regione', 'lista')},
    'vulcani': {**_P, 'alt': ('altitudine', 'v'), 'prom': ('prominenza', 'v'), 'cat': ('catena', 'lista'), 'reg': ('regione', 'lista')},
    'laghi': {**_P, 'sup': ('superficie', 'v'), 'prof': ('profondita', 'v'), 'alt': ('altitudine', 'v'), 'em': ('emissario', 'lista'), 'reg': ('regione', 'lista')},
    'fiumi': {**_P, 'len': ('lunghezza', 'v'), 'bac': ('bacino', 'v'), 'por': ('portata', 'v'), 'sor': ('sorgente', 'lista'), 'foc': ('foce', 'lista')},
    'isole': {**_P, 'sup': ('superficie', 'v'), 'pop': ('popolazione', 'v'), 'alt': ('altitudine', 'v'), 'arc': ('arcipelago', 'lista')},
    'deserti': {**_P, 'sup': ('superficie', 'v'), 'reg': ('regione', 'lista')},
    'cascate': {**_P, 'h': ('altezza', 'v'), 'fm': ('fiume_mare', 'lista'), 'reg': ('regione', 'lista')},
}


# Errori di Wikidata corretti a mano: codice -> (chiave corta, valore giusto). Si correggono solo se il valore e' ancora sbagliato
# di un ordine di grandezza, cosi' una correzione fatta poi su Wikidata non viene toccata.
CORREZIONI = {
    'Q35775': ('sup', 216.71),    # Boise: km2, non 216713
    'Q582880': ('sup', 402.87),   # Leme (Brasile): km2, non 402871
}


def correggi(voci):
    for v in voci:
        chiave, giusto = CORREZIONI.get(v['i'], (None, None))
        if chiave and v.get(chiave, 0) > giusto * 10:
            v[chiave] = giusto


def unici(lista, massimo=MAX_LISTA):
    out = []
    for x in lista or []:
        if x not in out:
            out.append(x)
    return out[:massimo]


def nome5(n):
    """Nomi come lista [en, it, es, fr, de]; le lingue uguali all'inglese o mancanti diventano '' (l'app ripiega sull'inglese)."""
    en = n.get('en', '')
    return [en] + [n.get(l, '') if n.get(l, '') != en else '' for l in LINGUE[1:]]


def pulisci(d):
    """Restituisce (liste per categoria, id dei luoghi collegati usati)."""
    entita = d['entita']
    paesi_iso = {q for q, e in entita.items() if 'c' in e}
    out, usati = {}, set()

    def voce(v, campi):
        r = {'i': v['i'], 'l': v['l'], 'n': nome5(v['n'])}
        for chiave, (nome, tipo) in campi.items():
            val = v['v'].get(nome)
            if val is None:
                continue
            if tipo == 'lista':
                val = unici(val)
                usati.update(val)
            elif tipo == 'uno':
                val = unici(val, 1)[0]
                usati.add(val)
            r[chiave] = val
        return r

    campi_citta = {'p': ('paese', 'uno'), 'pop': ('popolazione', 'v'), 'pos': ('coordinate', 'v'), 'f': ('fondazione', 'v'), 'alt': ('altitudine', 'v'),
                   'sup': ('superficie', 'v'), 'r': ('regione', 'lista'), 'm': ('fiume_mare', 'lista')}
    out['citta'] = [voce(v, campi_citta) for v in d['voci']['citta'] if v['v']['popolazione'] >= POP_MINIMA_CITTA or v['l'] >= 60]
    campi_monumenti = {'p': ('paese', 'uno'), 'pos': ('coordinate', 'v'), 'a': ('costruzione', 'v'), 'arch': ('architetto', 'lista'), 'st': ('stile', 'lista'),
                       'h': ('altezza', 'v'), 'len': ('lunghezza', 'v'), 'sup': ('superficie', 'v'), 'dove': ('luogo', 'lista'), 'reg': ('regione', 'lista'), 'u': ('unesco', 'v'),
                       't': ('tipo', 'uno')}
    # fuori i monumenti che in realta' sono citta' o stati (es. Vaticano, citta' termali): sono gia' tra le citta'
    citta_ids = {v['i'] for v in d['voci']['citta']}
    out['monumenti'] = [voce(v, campi_monumenti) for v in d['voci']['monumenti']
                        if v['i'] not in citta_ids and v['i'] not in paesi_iso and v['i'] not in unici(v['v'].get('paese'), 9)]
    campi_regioni = {'p': ('paese', 'uno'), 'pop': ('popolazione', 'v'), 'sup': ('superficie', 'v'), 'cap': ('capoluogo', 'lista'), 'pos': ('coordinate', 'v'),
                     'cod': ('codice', 'v')}
    # fuori gli stati veri e propri e le regioni che coincidono con il proprio paese
    out['regioni'] = [voce(v, campi_regioni) for v in d['voci']['regioni'] if v['i'] not in paesi_iso and v['i'] not in unici(v['v'].get('paese'), 9)]
    # geografia fisica: ogni tipo di luogo naturale e' una lista a parte (l'app le fonde nella sfida "Natura ID")
    for nome, campi in CAMPI_NATURA.items():
        if nome in d['voci']:
            out[nome] = [voce(v, campi) for v in d['voci'][nome]]
    for voci in out.values():
        correggi(voci)
    return out, usati


def nomi_file(d, usati, liste):
    entita = d['entita']
    paesi_usati = {v['p'] for l in liste.values() for v in l if 'p' in v}
    nomi, paesi = {}, {}
    for q in sorted(usati | paesi_usati):
        e = entita.get(q)
        if e and e.get('n', {}).get('en'):
            nomi[q] = nome5(e['n'])
    for q in sorted(paesi_usati):
        e = entita.get(q, {})
        if e.get('c'):
            paesi[q] = {'c': e['c'], **({'k': CONTINENTI[e['k']]} if e.get('k') in CONTINENTI else {})}
    return {'nomi': nomi, 'paesi': paesi}


def scrivi(cartella, liste, nomi, creato):
    os.makedirs(cartella, exist_ok=True)
    file_ = []
    contenuti = dict(liste, nomi=nomi)
    for nome, dati in contenuti.items():
        nomefile = nome + '.json'
        blob = json.dumps(dati, ensure_ascii=False, separators=(',', ':')).encode('utf-8')
        open(os.path.join(cartella, nomefile), 'wb').write(blob)
        file_.append({'nome': nomefile, 'byte': len(blob), 'sha256': hashlib.sha256(blob).hexdigest()})
    versione = hashlib.sha256(''.join(f['sha256'] for f in file_).encode()).hexdigest()[:12]
    manifest = {'versione': versione, 'creato': creato, 'fonte': 'Wikidata (CC0 1.0), https://www.wikidata.org',
                'voci': {k: len(v) for k, v in liste.items()}, 'paesi': len(nomi['paesi']), 'file': file_}
    open(os.path.join(cartella, 'manifest.json'), 'w', encoding='utf-8').write(json.dumps(manifest, ensure_ascii=False, indent=1) + '\n')
    return manifest


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('--dati', default='geografia-dati.json')
    ap.add_argument('--out', default=os.path.join('..', 'generated', 'wikidata-geografia'))
    ap.add_argument('--selftest', action='store_true')
    a = ap.parse_args(argv)
    if a.selftest:
        return selftest()
    d = json.load(open(a.dati, encoding='utf-8'))
    liste, usati = pulisci(d)
    manifest = scrivi(a.out, liste, nomi_file(d, usati, liste), d['creato'])
    print('Pubblicato in', a.out, '- versione', manifest['versione'])
    for f in manifest['file']:
        print(f"  {f['nome']}: {f['byte'] / 1e6:.2f} MB")
    print('  voci:', manifest['voci'], '- paesi:', manifest['paesi'])


def selftest():
    assert unici(['Q1', 'Q1', 'Q2', 'Q3', 'Q4']) == ['Q1', 'Q2', 'Q3'] and unici(['Q1', 'Q1'], 1) == ['Q1']
    assert nome5({'en': 'Rome', 'it': 'Roma', 'es': 'Roma', 'fr': 'Rome', 'de': 'Rom'}) == ['Rome', 'Roma', 'Roma', '', 'Rom']
    d = {'creato': '2026-01-01',
         'entita': {'Q38': {'n': {'en': 'Italy', 'it': 'Italia'}, 'c': 'IT', 'k': 'Q46'}, 'Q16': {'n': {'en': 'Lombardy'}}, 'Q99': {'n': {'en': 'Georgia'}, 'c': 'GE', 'k': 'Q48'}},
         'voci': {'citta': [{'i': 'Q1', 'l': 100, 'n': {'en': 'Milan', 'it': 'Milano'}, 'v': {'paese': ['Q38', 'Q38'], 'popolazione': 1300000, 'coordinate': [45.4, 9.2], 'regione': ['Q16', 'Q16']}},
                            {'i': 'Q2', 'l': 30, 'n': {'en': 'Tiny'}, 'v': {'paese': ['Q38'], 'popolazione': 50, 'coordinate': [0, 0]}}],
                  'monumenti': [], 'regioni': [{'i': 'Q99', 'l': 90, 'n': {'en': 'Georgia'}, 'v': {'paese': ['Q99']}},
                                               {'i': 'Q16', 'l': 90, 'n': {'en': 'Lombardy'}, 'v': {'paese': ['Q38'], 'popolazione': 10, 'capoluogo': ['Q1']}}]}}
    d['entita']['Q500'] = {'n': {'en': 'Po', 'it': 'Po'}}
    d['voci']['fiumi'] = [{'i': 'Q501', 'l': 80, 'n': {'en': 'Po river'}, 'v': {'paese': ['Q38'], 'coordinate': [45, 10], 'lunghezza': 652, 'foce': ['Q500', 'Q500']}}]
    liste, usati = pulisci(d)
    assert liste['fiumi'] == [{'i': 'Q501', 'l': 80, 'n': ['Po river', '', '', '', ''], 'p': 'Q38', 'pos': [45, 10], 'len': 652, 'foc': ['Q500']}], liste['fiumi']
    assert [v['i'] for v in liste['citta']] == ['Q1'] and liste['citta'][0]['p'] == 'Q38' and liste['citta'][0]['r'] == ['Q16'], liste
    assert [v['i'] for v in liste['regioni']] == ['Q16'] and liste['regioni'][0]['cap'] == ['Q1']
    n = nomi_file(d, usati, liste)
    assert n['paesi'] == {'Q38': {'c': 'IT', 'k': 'EU'}} and n['nomi']['Q38'] == ['Italy', 'Italia', '', '', ''] and 'Q16' in n['nomi']
    m = scrivi('/tmp/geo-pub-selftest', liste, n, '2026-01-01')
    assert m['voci'] == {'citta': 1, 'monumenti': 0, 'regioni': 1, 'fiumi': 1} and len(m['versione']) == 12 and len(m['file']) == 5
    print('ok')


if __name__ == '__main__':
    main()
