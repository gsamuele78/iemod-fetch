# ADR-0093, bozza dello schema del file accanto alla selezione

Bozza concordata fra i thread degli ADR 0093 e 0095, non codice. Approvata dal coordinatore con le correzioni qui dentro. Entrerà nell'ADR-0093.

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
- **Dove non si può ricordare, non si toglie.** File illeggibile, di una versione più nuova, o
  cartella in sola lettura: "rimesso" non si potrebbe scrivere e il componente verrebbe tolto
  ogni volta. Il programma allora avvisa soltanto. File assente: caso normale, si crea. Perciò
  prima si scrive qui, poi si toglie dalla selezione. Test per i quattro casi.
- Un componente che è in `selection.json` ed è qui con `put_back` falso è stato scelto di nuovo:
  vale come rimesso.

## `preset` (ADR-0095, lo definisce quel documento)

Concordata con il thread grafica. Campi, tutti facoltativi:

- `id`, `revision`: da quale preset viene il progetto, e se nel pacchetto ce n'è uno più nuovo;
- `name`, `for`, `game`, `patch`, `systems`;
- `mods`: `tp2`, `version` o `commit`, `source`, `download_bytes`;
- `by_hand`: `tp2`, `file`, `line`. Si mostra soltanto: nessun file del gioco si cambia perché
  lo dice questo file;
- `tried`, una voce per prova: `kind` (`simulated`, `weidu`, `played`), `date`, `system`,
  `languages`, `list`, `order`, e `versions`: `tp2`, `version`, `sha256` dell'archivio se noto,
  perché lo stesso numero può coprire due file.

### A che cosa vale una prova

Il livello non è scritto: lo calcola il programma.

- `list`: sha256 dell'insieme, ordinato e senza doppioni, di (gioco, `tp2_key`, numero). Non
  nell'ordine: la pagina dei mod salva in quello del catalogo. Diverso da quello della
  selezione: "personalizzato", nessun livello. Tolto un componente dal programma, il livello
  cade; rimesso, torna.
- `order`: sha256 della sequenza provata, facoltativo, da confrontare con il piano e non con
  `selection.json`. Diverso: "provato in un altro ordine", e il livello scende alla
  simulazione, che si rifà sul posto.
- La lingua è fuori dai due: la decide la preferenza del progetto. Se è un'altra, si dice.
- Versioni diverse da quelle provate, o non note: si dice quali, e il livello non si mostra come
  se fosse di queste copie.
- **Una prova scritta in un file è una dichiarazione, non un fatto.** Il livello si mostra solo
  se `id`, `revision` e `list` sono quelli di un preset del nostro pacchetto, e si legge da
  quello, non dal file del progetto. Altrimenti la prova non si mostra affatto.
- La forma esatta di ciò che entra negli sha256 (separatori, maiuscole, codifica) va fissata
  nell'ADR-0095, con un esempio e il suo valore come test.

Un preset distribuito è un file separato con lo stesso formato e la sola parte `preset`:
`<nome>.json` e `<nome>.notes.json` (non `.about.json`). Il progetto ne copia la parte `preset` nel suo.
