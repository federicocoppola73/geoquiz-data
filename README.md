# GeoQuiz · dati

Dati per il quiz di geografia (città, monumenti, regioni del mondo). Fonte: [Wikidata](https://www.wikidata.org), licenza CC0 1.0.
L'app è in `geoquiz-app`.

## Come si producono i dati (dal proprio computer, serve Internet; solo Python 3.9+, nessuna libreria)

Dalla cartella `tools`:

1. `python conta_geografia.py` — conta quante voci hanno gli indizi e salva `geografia-conteggi.json` (riassunto) e `geografia-grezzo.json` (elenco delle voci).
   Fa tante richieste piccole (Wikidata interrompe quelle oltre i 60 secondi) e conserva tutto in `geografia-conta-cache.json`: se qualcosa fallisce basta rilanciarlo e riparte da dove era arrivato.
   Opzione `--solo citta|monumenti|regioni` per rifare una sola categoria.
2. `python estrai_geografia.py` — scarica i valori veri degli indizi e i nomi in en/it/es/fr/de; salva `geografia-dati.json`.
   Opzioni: `--solo ...`, `--max 3000` (le 3000 voci più note per categoria). Si può interrompere e rilanciare: `geografia-cache.json` conserva quanto già scaricato.

Entrambi hanno `--selftest`. I file `geografia-*.json` di lavoro sono esclusi da Git (`.gitignore`); su GitHub vanno solo i dati finali pubblicati.
