# GeoQuiz · dati

Dati per il quiz di geografia (città, monumenti, regioni del mondo). Fonte: [Wikidata](https://www.wikidata.org), licenza CC0 1.0.
L'app è in `geoquiz-app`.

## Come si producono i dati (dal proprio computer, serve Internet; solo Python 3.9+, nessuna libreria)

Dalla cartella `tools`:

1. `python conta_geografia.py` — conta quante voci hanno gli indizi e salva `geografia-conteggi.json` (riassunto) e `geografia-grezzo.json` (elenco delle voci).
   Usa QLever (qlever.dev, copia di Wikidata molto più veloce del servizio ufficiale, che interrompe queste query oltre i 60 secondi): una richiesta per l'elenco delle voci e una per ogni indizio. Conserva tutto in `geografia-cache-conteggio.json`: se qualcosa fallisce basta rilanciarlo e riparte da dove era arrivato.
   Opzione `--solo citta|monumenti|regioni` per rifare una sola categoria.
2. `python estrai_geografia.py` — scarica i valori veri degli indizi e i nomi in en/it/es/fr/de (anche di paesi, regioni, capoluoghi, architetti, stili; codice ISO e continente dei paesi); salva `geografia-dati.json`.
   Una richiesta per indizio e categoria, tutto in `geografia-cache.json`: se qualcosa fallisce basta rilanciarlo.
   Opzioni: `--solo ...`, `--max 5000` (le 5000 voci più note per categoria).

Entrambi hanno `--selftest`. I file `geografia-*.json` di lavoro sono esclusi da Git (`.gitignore`); su GitHub vanno solo i dati finali pubblicati.
