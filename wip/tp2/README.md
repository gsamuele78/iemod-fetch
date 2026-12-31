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

Dei 66 rimasti, almeno una parte viene da come sono clonati qui: il tp2 è nella radice del repository.

`dump.py RADICE CLONI USCITA`, `cmp.py`, `mf.py RADICE`: si lanciano con `python -I`.
