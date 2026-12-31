# I componenti letti dai tp2: main contro wip/nightly-tp2 (2026-12-31)

622 cloni, 662 tp2, tutti letti; nessun WeiDU. `main` 7191d7e, ramo 0725b9d.

| | main | ramo |
|---|---|---|
| componenti | 6.112 | 5.828 |
| tp2 uguali / cambiati | 649 | 13 |
| tempo | 11,4 s | 11,7 s |

| tp2 | Che cosa cambia | Giusto? |
|---|---|---|
| `DarkHorizons` | da 289 a 2: persi 286, il #10 cambia nome (era `doors_offset`) | sì: i 287 erano `BEGIN` di codice seguiti da un'assegnazione (17 nomi, tutti `*_offset`). Restano #0 e #10 |
| `DetailedDescription` | da 9 a 10: il primo ha il nome su più righe, e prima non si leggeva | sì. **In main ogni numero è sbagliato di uno**: si sceglie #0 e WeiDU installa un'altra cosa |
| `BearWalker` | da 1 a 3: due nomi su più righe; al #0 era attribuito il gruppo del seguente | sì |
| `Eldritch_Magic`, `emreborn`, `setup-turnabout`, `ahungry_tweaks` | versione senza virgolette, ora nel nome | sì |
| `aranw`, `setup-Helga`, `setup-faren`, `setup-lfgp`, `setup-kinfriendship` | versione tradotta (`@0`), ora nel nome | sì |
| `setup-bmpp` | versione tradotta, ma non letta: vedi sotto | in parte |

Nessun componente vero è perso.

## Un altro errore, in main e nel ramo: `%MOD_FOLDER%`

`tra.mod_folder` prende la cartella che contiene quella del BACKUP. WeiDU 251 (sorgente, `tpstate.ml` 27-33,
`util.ml` 923-946, `var.ml` 363-370) fa altro:

1. se la cartella del tp2 ha il nome del tp2 (tolto `setup-`), è quella;
2. se no, il **primo** pezzo del BACKUP.

Con `BACKUP ~weidu_external/backup/bmpp~` noi diciamo `weidu_external/backup`, WeiDU `bmpp`: i `.tra` non si
trovano e i nomi restano "UNDEFINED STRING". Con la regola di WeiDU, provata qui sostituendo la funzione:
nomi non letti da 222 a 66, 15 tp2 corretti, nessuno peggiorato. Il più grosso è `bmpp`, 120 componenti.
`EE/LCA.tp2`, il caso della docstring, dà `LCA` con tutte e due.

## Rimisurato con la correzione (wip/nightly-tp2 070e650)

Componenti sempre 5.828, nessuno perso né aggiunto. Nomi non letti: **da 222 a 66**, gli stessi 15 tp2 della prova qui
sopra; nessun altro cambia. I 66 che restano, in 18 tp2:

| Perché | tp2 | nomi |
|---|---|---|
| Il tp2 è nella radice del repository, o la cartella ha un altro nome: come sono clonati qui (uno, `Ombremage`, è un pezzo di un altro mod, senza LANGUAGE) | 11 | 54 |
| **Un commento fra il numero e l'uguale** nel `.tra`: `@1 /*Begin*/ = ~...~`. Un errore nostro | `AllThingsMazzy`, `LivingClara` | 5 |
| Due cartelle che differiscono per le maiuscole, `Language/English` e `Language/english`: si guarda solo in quella scritta nel tp2, che non ha il file | `Askaria` | 1 |
| Il `.tra` che il tp2 chiede non c'è | `Xardas` | 1 |
| Copie di prova o di riserva, non mod | `buffbot` (fixture), `Oozelord/Backup`, `sounds/CompassOfWomanhood` | 5 |

`dump.py RADICE CLONI USCITA`, `cmp.py`, `mf.py RADICE`: si lanciano con `python -I`.

## Con i commenti nei `.tra` (c87e800)

- Componenti: 5.828, uguali. Nomi non letti **da 66 a 61**: i cinque di `AllThingsMazzy` e `LivingClara`.
- Tutti i 39.506 `.tra` dei cloni, letti con main e con il ramo: da 3.614.400 a **3.677.566 voci**, 63.166 in più, nessuna
  persa, nessuna con un testo diverso. Vengono da quattro mod: All-Things-Mazzy 31.137, LivingClara 30.960,
  Autumn's Twilight 1.055, Lena 14.

## PR #260 (017b7be), contro main 361379d e 0725b9d

Senza `%MOD_FOLDER%` né i commenti nei `.tra`: quelli restano su wip.

- Componenti: main 6.112, 0725b9d 5.828, **#260 5.831**. Da 0725b9d nessuno perso, tre aggiunti e veri:
  `SandrahPort` #10, #11 e #20, scritti `BEGIN~nome~` senza spazio. main ne vede uno solo su quattro.
- Un nome cambia: `JL#ZULU` (Lion Warrior) perde la versione, perché il tp2 scrive `Version` e non `VERSION`.
- Che cosa resta fuori: ogni `BEGIN` a inizio riga seguito da una stringa che #260 non prende. Sono 288, tutti in
  `DarkHorizons`, tutti `"x_offset" = ...`: codice.
