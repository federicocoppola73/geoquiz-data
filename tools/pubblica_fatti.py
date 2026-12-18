#!/usr/bin/env python3
"""Pubblica i fatti del giorno: crea generated/fatti-del-giorno/fatti.json e manifest.json (da lasciare in main di storia-data).

Le app scaricano questi file all'avvio: per aggiungere fatti non serve una nuova versione negli store.

  fatti/mano.json   i fatti scritti a mano: {"hand": [...], "daily": [...]}  (si modifica a mano o con Claude)
  fatti/oggi.json   (oppure oggi.json) i fatti automatici per ogni giorno (creato da genera_oggi.py); se manca si usano solo quelli a mano

Uso:  python tools/pubblica_fatti.py            poi: git add -A && git commit && git push
      python tools/pubblica_fatti.py --selftest
"""
import argparse, datetime, hashlib, json, os, sys, tempfile

CARTELLA = os.path.join('generated', 'fatti-del-giorno')
LINGUE = ['it', 'en', 'es', 'fr', 'de']


def controlla(mano, auto):
    """Segnala gli errori piu' comuni prima di pubblicare (giorno mancante, lingua mancante, data impossibile)."""
    errori = []
    for i, f in enumerate(mano.get('hand', [])):
        md = f.get('md')
        if not md or len(md) != 5 or not (1 <= int(md[:2]) <= 12 and 1 <= int(md[3:]) <= 31):
            errori.append(f"hand[{i}] ({f.get('year')}): md mancante o sbagliato ({md!r})")
        for campo in ('title', 'text'):
            for l in LINGUE:
                if not f.get(campo, {}).get(l):
                    errori.append(f"hand[{i}] ({f.get('year')}): manca {campo}.{l}")
    for i, f in enumerate(mano.get('daily', [])):
        for campo in ('id', 'category', 'eventDate', 'title', 'titleEn', 'description', 'descriptionEn', 'sourceUrl'):
            if not f.get(campo):
                errori.append(f"daily[{i}] ({f.get('id')}): manca {campo}")
    for g, lista in auto.items():
        if len(g) != 5 or not lista:
            errori.append(f'oggi.json: giorno {g!r} non valido o vuoto')
    return errori


def costruisci(mano, auto, oggi=None):
    contenuto = json.dumps({'hand': mano.get('hand', []), 'daily': mano.get('daily', []), 'auto': auto},
                           ensure_ascii=False, separators=(',', ':'))
    dati = contenuto.encode('utf-8')
    sha = hashlib.sha256(dati).hexdigest()
    manifest = {'versione': sha[:12], 'creato': oggi or datetime.date.today().isoformat(),
                'fonte': 'Wikidata (CC0 1.0), https://www.wikidata.org',
                'file': [{'nome': 'fatti.json', 'byte': len(dati), 'sha256': sha}]}
    return contenuto, manifest


def scrivi(cartella, contenuto, manifest):
    os.makedirs(cartella, exist_ok=True)
    with open(os.path.join(cartella, 'fatti.json'), 'w', encoding='utf-8', newline='') as f:
        f.write(contenuto)
    with open(os.path.join(cartella, 'manifest.json'), 'w', encoding='utf-8', newline='') as f:
        json.dump(manifest, f, ensure_ascii=False, indent=1)


def selftest():
    mano = {'hand': [{'year': 1789, 'md': '07-14', 'title': {l: 'Bastiglia ' + l for l in LINGUE}, 'text': {l: 'è' for l in LINGUE}}],
            'daily': [{'id': 'a', 'category': 'event', 'eventDate': '1789-07-14', 'title': 'T', 'titleEn': 'T', 'description': 'D', 'descriptionEn': 'D', 'sourceUrl': 'https://x'}]}
    auto = {'03-03': [{'y': 1900, 'q': 'Q1', 'n': {'en': 'Né è', 'it': 'Sì'}}]}
    assert controlla(mano, auto) == [], controlla(mano, auto)
    assert controlla({'hand': [{'year': 1, 'title': {}, 'text': {}}]}, {})
    contenuto, man = costruisci(mano, auto, '2026-12-18')
    with tempfile.TemporaryDirectory() as t:
        scrivi(t, contenuto, man)
        letto = open(os.path.join(t, 'fatti.json'), 'rb').read()
        m = json.load(open(os.path.join(t, 'manifest.json')))
        assert hashlib.sha256(letto).hexdigest() == m['file'][0]['sha256'] and len(letto) == m['file'][0]['byte'], m
        assert m['versione'] == m['file'][0]['sha256'][:12] and m['creato'] == '2026-12-18'
        d = json.loads(letto.decode('utf-8'))
        assert d['hand'][0]['md'] == '07-14' and d['auto']['03-03'][0]['n']['en'] == 'Né è' and set(d) == {'hand', 'daily', 'auto'}
    print('ok')


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--selftest', action='store_true')
    a = ap.parse_args()
    if a.selftest:
        return selftest()
    mano = json.load(open(os.path.join('fatti', 'mano.json'), encoding='utf-8'))
    percorso = next((p for p in (os.path.join('fatti', 'oggi.json'), 'oggi.json') if os.path.exists(p)), None)
    auto = json.load(open(percorso, encoding='utf-8')) if percorso else {}
    errori = controlla(mano, auto)
    if errori:
        print('Da correggere prima di pubblicare:')
        for e in errori[:30]:
            print('  -', e)
        sys.exit(1)
    contenuto, manifest = costruisci(mano, auto)
    scrivi(CARTELLA, contenuto, manifest)
    print(f"Pubblicati {len(mano['hand'])} fatti 'Oggi nel mondo', {len(mano['daily'])} del premio e {sum(len(v) for v in auto.values())} automatici su {len(auto)} giorni.")
    print(f"Versione {manifest['versione']} in {CARTELLA}. Ora: git add -A, git commit, git push (su main).")


if __name__ == '__main__':
    main()
