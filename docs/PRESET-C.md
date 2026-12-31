# Preset C (sperimentale): Infinity UI++, grafica, missioni, SCS e i mod di sad0

EET, patch 2.7. **Nessuna parte è stata provata in un gioco vero.** Usare solo
copie dei giochi. Serve a fare prove, non a cominciare una partita lunga.

**Per giocare su Linux nativo il punto di partenza è un altro:** il preset pronto del
programma (*Choose a ready preset...*, ADR-0095). È C1 senza BGGO, 79 componenti: con le
stesse voci di Infinity UI++ e Hidden Gameplay Options, quindi con lo stesso errore
descritto [qui sotto](#lerrore-che-si-vedrà). Nemmeno quello è stato installato intero.

## Quale file

| | File | Sistema | SadoEE |
|---|---|---|---|
| **C1** | [`presets/eet-2.7-c1.json`](presets/eet-2.7-c1.json) | Linux nativo o Windows | no |
| **C2 Windows** | [`presets/eet-2.7-c2-windows.json`](presets/eet-2.7-c2-windows.json) | gioco Windows (anche con Proton/Wine) | sì, con EEex |
| **C2 Linux** | C1, poi i passi a mano qui sotto | Linux nativo | sì, con IEX |

Su Linux nativo C2 non si può fare con un preset. Il programma mette in minuscolo i
nomi dei mod e l'installatore di IEX cerca i suoi file con le maiuscole: la copia di
EEex che SadoEE vuole trovare non viene creata, e SadoEE è rifiutato (ADR-0088).
EEex e IEX non vanno mai insieme.

## Prima di installare

1. Nella pagina dei mod, *Load preset...* e scegliere il file. Si può fare anche prima
   del download: la pagina spunta i componenti del file e nessun altro, EE Fixpack su
   entrambi i giochi compreso. Con la 4.5.0 invece va caricato dopo il download.
2. Dopo il download, in `Mods/stratagems/stratagems.ini` scrivere
   `Force_Difficulty_Widget = 1`, dall'inizio della riga e senza niente dopo il valore.
   Senza, SCS modifica l'interfaccia di Infinity UI++; un giocatore ha segnalato un
   errore Lua all'avvio (`M_DW_OOD.lua`). Che basti è letto nel mod, non provato.
3. Facoltativo: rinominare `Mods/cdtweaks/cdtweaks.disabled.txt` in `cdtweaks.txt` per
   scegliere i salvataggi automatici. Senza, vale uno ogni 30 minuti.

## L'errore che si vedrà

Appena caricato il preset, la scheda *Conflicts* della pagina dei mod mostra:

> **Error: incompatible**
> infinity_ui (whole mod)  vs  HiddenGameplayOptions #10, #11, #12, #13, #14, #16, +18 more

Il rapporto da riga di comando dice la stessa cosa: `infinity_ui and
HiddenGameplayOptions are incompatible`.

**Non premere *Deselect*, anche se accanto c'è scritto «(recommended)».** Toglie 24
delle 26 voci di Hidden Gameplay Options: restano solo la 40 e la 200. Le altre due
strade sbagliate:

- *drop infinity_ui (whole mod)* toglie l'interfaccia;
- *Resolve for this component* fa lo stesso: su Infinity UI++ toglie le 24 voci, su una
  di quelle toglie Infinity UI++. Chiede conferma: rispondere No.

**Che cosa fare:** premere *Accept...* e scrivere un motivo, per esempio «il tp2 di HGO
non le vieta con Infinity UI++». Restano entrambi, e la risposta è tenuta in `decisions.json`.

**Perché:** la regola è di BWS-NG, che non ne dà il motivo. L'autore di Hidden Gameplay
Options dice altro (v5.3, commit 199e52d). È la sua dichiarazione, non una prova in gioco:

- il readme: «fully compatible with Pecca's "Dragonspear UI++", "Infinity UI++" and
  IWDEE-UI-BGEE», con Infinity UI++ dalla 4.5;
- il tp2: con Infinity UI++ vieta solo le voci 29, 30, da 300 a 304 e 306: nessuna è qui;
- in 23 delle 24 voci della regola il divieto c'è, ma l'autore l'ha trasformato in un
  commento, che WeiDU non legge (per esempio nella 10 e nella 11). Sulla 101 il tp2 non dice
  niente; il readme elenca Infinity UI++ fra le interfacce che il suo gruppo supporta.

E 22 delle 26 si sono installate sopra Infinity UI++ con WeiDU 251 su un gioco finto.
**Non è una prova in gioco:** se le opzioni mancano o i menu sono rotti, questo è
il primo sospetto.

La scheda elenca anche, nei riquadri *Advice*, problemi possibili che krion64 registra
per EET_end, Tweaks Anthology, SCS (e BGGO, se c'è). Non sono contati come conflitti:
vanno letti, giudicando se riguardano ciò che hai scelto. Nessuno propone di togliere un
mod intero; dove un consiglio
nomina dei componenti, si possono togliere solo quelli.

## Che cosa contiene

Alla selezione con BGGO di [`RICERCA-GRAFICA.md`](RICERCA-GRAFICA.md) si
aggiungono, dal piano del proprietario:

| Mod | Componenti | Esito |
|---|---|---|
| DlcMerger 2.1 | 1, 10 | accettati |
| EE Fixpack `6616176` | 0, 1 | accettati |
| EET 15.0 | 0, 100 | accettati |
| Almateria's Restoration 10.1 | 0-8, 11-13 | accettati |
| Tweaks Anthology 18 | 3358, 3400 | accettati |
| Hidden Gameplay Options 5.3 | 10-14, 16-20, 22-25, 27, 32-40, 101, 200 | accettati |
| SadoEE 1.0.26 (solo C2) | 1, 2, 10, 12, 23 | accettati, con EEex o IEX |
| EEex 1.3.1 (solo C2 Windows) | 0, 1 | accettati |

**Tolti dal piano del proprietario:**

| Componente | Perché |
|---|---|
| Almateria's Restoration 10 | rifiutato su EET dal suo stesso tp2 |
| EE Fixpack 2 | si installa solo se la lingua del gioco è inglese, russo, francese o cinese. In italiano viene saltato. Se si gioca in inglese si può rimettere |
| Hidden Gameplay Options 201 | aggiorna le tabelle create dal 200: subito dopo il 200 è superfluo, e non lascia traccia in `WeiDU.log` |
| LeUI, EEUITweaks | sono l'altra interfaccia |

## Che cosa è stato controllato

**Simulazione**, con i tp2 veri, rifatta il 31 dicembre 2026:

| | Accettati | Rifiutati | Chiedono un file o una variabile |
|---|---|---|---|
| C1 | 80 su 80 | 0 | 35 |
| C2 Windows | 87 su 87 | 0 | 36 |

L'ultima colonna conta ciò che un piano non può sapere: lo si scopre installando.
L'ordine: EEex presto; dopo EET_end, SadoEE e poi HPS, ultimo.

**Nella pagina dei mod**, con i cataloghi veri, prima e dopo il download: 80 componenti
spuntati su 80 (C1) e 87 su 87 (C2 Windows), nessuno in più.

**WeiDU 251 vero, su un gioco finto EET:**

- Installati: Infinity UI++ 0, Remastered Spell Icons 0 e 22 voci su 26 di Hidden
  Gameplay Options, sopra Infinity UI++.
- Non provabili così, perché mancano file del gioco: Hidden Gameplay Options 38, 40,
  101 e 200, Tweaks Anthology 3358 e 3400.

**Solo letto o simulato:** EET, EE Fixpack, DlcMerger, BGGO, Almateria's Restoration,
missioni, SCS, HPS, EEex, IEX e SadoEE.

**File in comune**, contati sui nomi:

- BGGO e i mod di missioni o Almateria's Restoration: nessun file grafico uguale.
- Infinity UI++ e HPS: 18 ritratti con lo stesso nome; restano quelli di HPS, ultimo.
- `ui.menu` è sostituito da Infinity UI++ e poi modificato da Hidden Gameplay
  Options: è il motivo per guardare i menu nella prova.

**Limite da guardare:** gli stati degli incantesimi sono stimati a 229 su 256. È una
stima per eccesso, ma aggiungere altri mod di classi o incantesimi è rischioso.

**Provato da altri:** l'autore di SadoEE ha usato in gioco EET su 2.7.3 con Infinity
UI++ 1.4, EEex e SadoEE (`COMPATIBILITY.md`), ma senza SCS, Hidden Gameplay Options,
BGGO e missioni. Con SCS e Infinity UI++ insieme ha provato BG2:EE, non EET. Segnala con SCS nomi di classe seguiti da
una sigla, come `Fighter{K=0 (0,)`.

## C2 su Linux, a mano

Da fare solo quando C1 parte e funziona, su una copia di C1. Non provato.

1. Scaricare la versione per Linux di IEX 0.6.13 (`linux-x64`) e SadoEE 1.0.26.
2. Copiare le cartelle nel gioco **senza cambiare le maiuscole dei nomi**.
3. Con WeiDU installare `IEX/IEX.tp2` 0, da solo: la copia di EEex è registrata solo
   quando WeiDU si chiude. Le istruzioni dell'autore sono nella pagina INSTALL del
   progetto `sad0/IEX-releases` (non lette per questa pagina).
4. Controllare che in `WeiDU.log` ci sia la riga `IEX compatibility alias`. Se manca,
   fermarsi: SadoEE verrebbe rifiutato.
5. Con un secondo avvio di WeiDU installare `SadoEE/SadoEE.tp2` 2, 1, 10, 12, 23, per ultimo.
6. Avviare con `./iex-launch.sh`, non con il programma del gioco.

IEX è una pre-release. Il suo autore scrive più volte di non aver provato EET, e il
README dice che su Linux è stato provato solo in WSL2, non su un Linux vero.
Con C2 Windows si avvia invece `InfinityLoader.exe`.

## Che cosa guardare e mandare

| Prova | Problema da segnalare |
|---|---|
| Avvio e menu | schermo nero; errore Lua, soprattutto `M_DW_OOD.lua` |
| Creare un personaggio | testi vuoti, pulsanti fuori posto |
| Candlekeep di giorno e di notte, tre porte | righe, riquadri neri, luci sospese |
| Opzioni di gioco | voci di Hidden Gameplay Options assenti |
| Un combattimento con maghi | nemici fermi, errori |
| Salvare e ricaricare | crash |
| Solo C2: il campo di riposo, il baule comune | assenti o senza testo |

Mandare i due `WeiDU.log`, il rapporto diagnostico (letto prima) e una schermata
per ogni problema.
