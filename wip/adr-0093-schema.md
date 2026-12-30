# ADR-0093, bozza dello schema del file accanto alla selezione

Bozza per accordarsi, non codice e non ancora decisa. Entrerà nell'ADR-0093.

`selection-notes.json`, nella stessa cartella di `selection.json`:

```json
{
  "schema_version": 1,
  "taken_out": [
    {"tp2": "EEex/EEex.tp2", "component": 1, "install": "EET",
     "why": "patch", "patch": "2.7", "version": "v1.0.0",
     "source": "Bubb13/EEex README, Game versions",
     "put_back": false}
  ],
  "preset": {}
}
```

## Regole comuni alle due parti

- Il file dice *di* una selezione, mai *che cosa* installare: quello lo dice solo `selection.json`.
- Ogni parte è facoltativa. Manca, non si legge, o `schema_version` è più alta di quella
  conosciuta: come se il file non ci fosse, e il programma non lo riscrive.
- Le chiavi sconosciute si ignorano leggendo e si conservano riscrivendo: chi scrive
  `taken_out` non deve perdere `preset`, e viceversa.
- Scrittura atomica (`atomic.write_text`). "Start over" lo tratta come `selection.json`; il
  rapporto diagnostico lo include, con i percorsi tolti come negli altri file.
- Un tp2 si scrive come in `selection.json`: `cartella/file.tp2`, barre in avanti.
- Nessun percorso del computer del giocatore, nessun nome suo.
- I testi vengono da un file che può essere di altri: si mostrano come testo semplice, con un
  limite di lunghezza; nessun indirizzo si apre da solo.

## `taken_out` (ADR-0093)

- `why`: una parola fissa, non una frase; la frase la compone il programma. Oggi solo `patch`.
- `version`: quella dichiarata dalla copia letta, `null` se non la dice. La prova è il contenuto
  della copia, non questo numero.
- `put_back`: il giocatore l'ha rimesso; il programma non lo toglie più per lo stesso `why` e
  la stessa `patch`.
- Un componente che è in `selection.json` ed è qui con `put_back` falso è stato scelto di nuovo:
  vale come rimesso.

## `preset` (ADR-0095, lo definisce quel documento)

Campi proposti dal thread grafica, tutti facoltativi: `name`, `for`, `game`, `patch`, `systems`;
`mods`: `tp2`, `version` o `commit`, `source`, `download_bytes`; `by_hand`: `tp2`, `file`,
`line`; `tried`: `kind` (`simulated`, `weidu`, `played`), `date`, `system`, `versions`.

- Il livello di prova non è scritto: lo calcola il programma.
- Una prova vale per l'elenco con cui è stata fatta: serve un modo per accorgersi che
  `selection.json` è cambiato dopo, anche quando è il programma ad aver tolto un componente.
  Per esempio un sha256 dei soli gioco, tp2, componenti e lingua, nell'ordine. Non
  `api.selection_digest`: conta date e dimensioni dei file di quel computer.
- `by_hand` si mostra soltanto: nessun file del gioco si cambia perché lo dice questo file.
