# team_generator

Generatore di squadre equilibrate a partire da una tabella **giocatori × qualità**.

La **logica di produzione** è nel frontend JavaScript: `public/engine.js` (+ `public/worker.js`). Python (`src/team_generator`) serve per provare e sviluppare l’algoritmo in CLI/API locale e per i test di allineamento con il JS.

## Formato di input

File `.xlsx` (primo foglio) o `.csv` (separatore `,` o `;`, virgola decimale accettata):

| Giocatore | Tecnica | Tattica | Attacco | Resistenza | Difesa | Mentalita | Porta |
|-----------|---------|---------|---------|------------|--------|-----------|-------|
| Alberto   | 7.5     | 6.5     | 8.0     | 6.0        | 5.5    | 7.0       | 3.0   |
| …         |         |         |         |            |        |           |       |

- **prima colonna**: nome del giocatore (unico);
- **altre colonne**: una per qualità, valori numerici su qualsiasi scala. Nomi e numero di colonne sono liberi;
- **nessun valore mancante**: se ce n'è uno, il programma si ferma e indica quale.

File di esempio: `esempi/giocatori.csv`.

## Interfaccia web

Sito statico in `public/`: **tutto il calcolo avviene nel browser**, quindi non serve nessun backend.
Questa è l’implementazione da usare in produzione.

- `public/index.html`: la pagina;
- `public/engine.js`: logica dell’algoritmo in JavaScript
  (lettura e validazione del file, normalizzazione, ricerca delle squadre, export Excel);
- `public/worker.js`: esegue il calcolo in un Web Worker, così la pagina non si blocca;
- `public/vendor/`: librerie per leggere e scrivere `.xlsx` (read-excel-file, write-excel-file, MIT).

Menu laterale con quattro pagine (su telefono diventa una barra in alto):

- **Lista**: tre modi per avere i giocatori:
  - caricare un file CSV/Excel (istruzioni sul formato e file di esempio in *Come preparare il file*);
  - **creare la lista a mano**, in due passi: prima le **caratteristiche** da valutare (una alla volta,
    con suggerimenti da toccare: Livello, Tecnica, Attacco…), poi i **giocatori riga per riga**;
  - scaricare i dati attuali (con le modifiche) in CSV o Excel, per riusarli la volta dopo;
- **Giocatori**: si spunta chi gioca. Su telefono si vedono solo nomi e spunte (*Mostra valori* per
  vedere anche i numeri). In cima c'è la riga di inserimento (nome + un campo per caratteristica,
  in grigio la media del gruppo come riferimento): Invio passa al campo successivo e, sull'ultimo,
  aggiunge il giocatore e riparte dal nome. ✎ su una riga apre la scheda per modificarlo o eliminarlo.
  **Modifica tabella** permette di cambiare tutto in tabella e di aggiungere o eliminare colonne qualità
  (le nuove colonne partono vuote e vanno valorizzate prima di Fine modifica);
  ogni modifica è controllata con le stesse regole del caricamento (nomi unici, valori numerici);
- **Impostazioni squadra**: numero di squadre, colonna portiere, bilanciamento e pesi delle qualità;
- **Squadre**: le squadre generate con solo i nomi (e il tag del portiere) e un giudizio a parole
  sull'equilibrio. L'icona **i** di ogni squadra spiega perché è fatta così (forza rispetto alle altre,
  punti forti e deboli, portiere, uomo in più) con una frase di sintesi in apertura; le frasi hanno più
  formulazioni, scelte in modo fisso per ogni squadra (stessa squadra → stesso testo). I numeri sono disponibili solo su richiesta. Indicatori di
  equilibrio e medie per qualità sono in *Dettagli tecnici*; ci sono anche le alternative, copia testo ed export Excel.

Il pulsante **Genera squadre** è sempre visibile in alto nel menu, sopra le sezioni (`Ctrl+Invio` da tastiera).
I dati (con le modifiche) e le scelte restano salvati nel browser di chi usa la pagina (nessun dato
salvato sul server). Le modifiche fatte nella pagina vanno scaricate da **Lista** per
conservarle altrove: finché non lo si fa il file è segnato come *modificato*, e caricarne un altro
chiede conferma. Se i dati cambiano dopo una generazione, la pagina Squadre avvisa di rigenerare.

### In locale

Basta un qualsiasi server statico:

```bash
python3 -m http.server 8000 -d public
```

poi apri http://127.0.0.1:8000.

### Deploy su Vercel

1. Su [vercel.com](https://vercel.com) → **Add New… → Project** → importa questo repository da GitHub.
2. Framework preset: **Other**. Lascia vuoti build command e output directory (li definisce `vercel.json`).
3. **Deploy**. Ogni push sul branch principale aggiorna il sito; gli altri branch ottengono un'anteprima.

Oppure da terminale: `npm i -g vercel && vercel` (e `vercel --prod` per la produzione).

Viene pubblicata solo la cartella `public/` (`vercel.json`); `.vercelignore` esclude la parte Python,
quindi non viene creata nessuna funzione serverless.

## Python (prova algoritmo / CLI / test)

Python non è il runtime del sito: serve per sperimentare l’algoritmo, usarlo da terminale
e verificare che resti allineato al JavaScript del frontend.

### Installazione e CLI

```bash
uv sync
```

```bash
uv run team-gen esempi/giocatori.csv --squadre 2
uv run team-gen esempi/giocatori.csv -k 3 -c esempi/config.yaml -o squadre.xlsx
uv run team-gen giocatori.xlsx -k 2 --presenti "Alberto,Bruno,Carlo,..."   # oppure un file con un nome per riga
```

Opzioni: `-n/--soluzioni` (alternative da mostrare, default 3), `--seed` (risultato riproducibile), `-o/--output` (salva anche in Excel).

### API locale (opzionale)

L’API Python (`api/index.py`, FastAPI) è solo per prove locali e riusa il codice della CLI:

```bash
uv sync --extra web
uv run uvicorn api.index:app --reload    # API su /api/*, documentazione su /api/docs
```

### Allineamento Python ↔ JavaScript

La stessa logica esiste in due versioni:

- **JavaScript** (`public/engine.js`): quella del sito / produzione;
- **Python** (`src/team_generator`): riferimento per CLI, API locale e test.

Se si cambia l’algoritmo, va aggiornato in entrambe. `tests/test_engine_js.py` (richiede Node.js)
controlla che diano gli stessi risultati: lettura file, messaggi d’errore, normalizzazione,
punteggi e qualità delle squadre trovate.
Se si modifica `esempi/giocatori.csv`, va copiato anche in `public/giocatori-esempio.csv`.

## Come funziona

1. **Normalizzazione per colonna** (z-score di default): ogni qualità viene portata sulla stessa scala, così nessuna conta di più solo perché ha numeri più grandi o più sparsi.
2. **Punteggio complessivo** del giocatore = media pesata delle qualità normalizzate (pesi nel config, default 1). `0` = giocatore nella media del gruppo.
3. **Dimensioni**: con `n` giocatori e `k` squadre, ognuna ha `n // k` giocatori e `n % k` squadre ne hanno uno in più.
4. **Squilibrio** da minimizzare:
   - differenza di forza tra la squadra più forte e la più debole, dove forza = media dei punteggi + `bonus_uomo_in_piu` per ogni giocatore in più;
   - più `peso_equilibrio_qualita` × differenza media tra squadre qualità per qualità (evita, ad esempio, tutti i difensori da una parte).
5. **Ricerca**: molte ripartenze casuali, ognuna migliorata scambiando giocatori tra squadre finché nessuno scambio riduce lo squilibrio. Vengono mostrate le migliori soluzioni distinte.
6. **Portiere** (opzionale, `colonna_portiere`): i migliori `k` in quella colonna vanno uno per squadra.

Tutti i parametri sono descritti in [`esempi/config.yaml`](esempi/config.yaml).

## Test

```bash
uv sync --extra dev
uv run pytest            # include i test dell'API locale e il confronto Python ↔ JavaScript
```
