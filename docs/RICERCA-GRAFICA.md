# Migliorare la grafica di EET su Linux: ricerca e proposta

Stato: **ricerca e proposta, niente è stato provato in gioco.** Data: 2026-12-30.
Contesto: BG:EE e BG2:EE alla 2.7, EET v15, gioco nativo Linux, italiano o inglese.

## In breve

- **Una combinazione provata non è stata trovata.** Nessuna fonte letta racconta
  un insieme di mod grafici riuscito su EET, patch 2.7 e Linux nativo insieme.
  Ci sono solo prove parziali (sotto).
- **Da provare per primo: BGGO da solo**, con l'interfaccia originale. È il
  mod più ampio che dichiara sia EET sia Linux. Sulla 2.7 non dichiara nulla.
- **Da lasciare fuori per ora**: AI Denoised Areas, i pacchetti di shader, le
  mappe x4.
- **Di BGGO serve solo il componente 0** (Core). L'1, "for Windows", chiede la
  cartella del pacchetto Android e su PC verrebbe saltato: i cataloghi lo elencano
  senza dirlo. Letto nel tp2 della versione 3.6.

## Che cosa è verificato e come

| Segno | Significato |
|---|---|
| **misurato** | file scaricati ed esaminati qui |
| **fonte** | letto nel readme o nella discussione dell'autore o di un utente |
| **catalogo** | da lcc-docs `2ffbc4b`, krion64 `932d204`, BWS-NG `4af413f`: non misurato |
| **estratto** | visto solo nel riassunto di un motore di ricerca |

Limiti:

- L'accesso ai repository di BG2EE AI Denoised Areas e IEX è stato rifiutato dal
  controllo dei permessi della sessione, e non è stato aggirato.
- Di BGGO sono stati letti il tp2 e l'elenco dei file (`5227308`), non la grafica.
  Non è stato eseguito con WeiDU.
- I forum G3 e SHS rispondono 403; Nexus e la lista di K4thos sono bloccati
  dalla rete. BIO non è stato consultato.
- Qui non ci sono giochi né scheda grafica. Aspetto, prestazioni e stabilità
  non sono stati valutati.

## I mod esaminati

"n.d." = compatibilità 2.7 non dichiarata nelle fonti lette. La colonna Linux
dice se il mod richiede DLL o EEex, non che qualcuno l'abbia provato.

| Mod, versione | Che cosa migliora | EET | 2.7 | Linux nativo | Download | Lingue | Note |
|---|---|---|---|---|---|---|---|
| Baldur's Gate Graphical Overhaul (BGGO) v3.6 | 636 mappe; 83 mappe notturne nuove; luci, porte, acqua (fonte: README) | sì | n.d. | dichiarato | 1,46 GB | nessun testo | ridistribuzione vietata senza permesso; prima di EET_end (catalogo) |
| BG2EE AI Denoised Areas 220506 | sfondi BG2 più nitidi | sì (catalogo) | n.d. | nessuna DLL nota | 455 MB | nessun testo | finite 159 aree su 353 (fonte: autore, 2022) |
| EET_BGEE AI Denoised Areas `697278f` | sfondi BG1 più nitidi | solo EET (misurato, tp2) | n.d. | nessuna DLL (misurato) | 645 MB | nessun testo | finite 279 su 329 (fonte: autore, 2022); nessuna licenza nel repository |
| Druid Grove Makeover 1.2 | una zona di BG2 | sì (catalogo) | n.d. | n.d. | 23 MB | nessun testo | conflitto con BG2EE Denoised; una nota di krion64 lo dice incompatibile anche con BGGO |
| HPS Portraits Project 1.3.2 | ritratti per tutti i PNG, generati con AI | sì, **dopo EET_end** (fonte) | "2.6.6 come minimo" (fonte) | n.d. | 772 MB, RAR | inglese | l'autore indica solo PC Steam/GOG |
| Remastered Spell Icons 1.2 | icone degli incantesimi, ridisegnate a mano (fonte) | sì (catalogo) | n.d. | nessuna DLL nota | 6 MB | inglese | dopo il mod di interfaccia |
| Infinity UI++ 1.42 | interfaccia completa | sì (catalogo) | **sì**, dal 26/06/2026 (fonte) | un uso riuscito su BG:EE 2.6.6 (fonte) | 274 MB (1.41) | anche italiano | esclude LeUI, EET_gui e altre interfacce; sostituisce `UI.MENU` (misurato), quindi va prima di chi lo modifica; con EEUITweaks 4.0.7 non si installa nessuno degli 11 componenti provati, dei 20 del piano (misurato, vedi B3) |
| LeUI 4.9.1 | interfaccia | sì (catalogo) | dichiara solo 2.6 (estratto) | vedi sotto | 22 MB | inglese | prima di EEUITweaks |
| LightingPack 3.2 | luce e colori con shader | sì (catalogo) | n.d. | **rischio**: vedi sotto | 2 MB | en, de, pl | |
| Sharpening filter (drunkshaders) 0.3.5 | nitidezza con shader | sì (catalogo) | n.d. | pacchetto Linux; stesso tipo di rischio (ipotesi) | 2,7 MB | n.d. | incompatibile con LightingPack |
| BGEE Graphics Enhanced 0.2.0 | mappe BG:EE x4 | nessuna versione EET trovata | motore: 2.7.3.x (estratto) | **no**: EEex e una DLL | 1,86 GB | inglese | licenza MIT; su GitHub incompleto, il completo è su Nexus (fonte: autore) |
| BG2 HD Visual Project | mappe x4, sprite x2 | n.d. | n.d. | non stabilito | non esiste | n.d. | uscita prevista nel 2027 (fonte) |

One Pixel Productions, le sostituzioni di sprite su Nexus e gli altri mod della
categoria grafica dei cataloghi non sono stati approfonditi: nessuna proposta.

## Le combinazioni raccontate da altri

| Chi e dove | Che cosa usa | Che cosa prova |
|---|---|---|
| Utente Beamdog, [89731](https://forums.beamdog.com/discussion/89731/), 11/09/2025 | BGGO 3.4 su EET | aspetto "absolutely stunning"; appena installato, prima della 2.7, sistema non detto |
| Utente Beamdog, [83893](https://forums.beamdog.com/discussion/83893/), 11/03/2023 | BG2EE Denoised su EET | funziona modificando il tp2; la versione **BG:EE** normale rovina le aree di BG2 |
| Utente Beamdog, stessa discussione, 12/05/2023 | BG:EE Denoised con i file rinominati per EET | "perfectly fine", su Mac, prima della 2.7 |
| Log "Infinity Insanity" (krion64) | BGGO e poi Denoised | erano installati insieme, ma il secondo copre il primo: non è un successo |
| Utente Beamdog, [87209](https://forums.beamdog.com/discussion/87209/mod-infinity-ui-v1-4/p33), 16/07/2026 | EET, molti mod, Infinity UI++ | schermo nero con LightingPack, attribuito a quel mod con Mesa; risolto togliendolo |
| Utente RPGCodex, riferito, non riletto qui | LeUI su BG:EE 2.7, Linux nativo | funziona con uno snapshot di EE Fixpack; non è EET |

## Misure

**EET_BGEE AI Denoised Areas**, l'unico pacchetto di aree esaminato:

- 329 TIS e 2082 PVRZ, 623 MB. Tutti i PVRZ sono DXT1, il formato che argent77
  indica come corretto per le mappe (83893).
- Le pagine richieste dai TIS ci sono tutte tranne 4, in `bg0506ac` e `bg0506ao`.
  Quattro PVRZ con nomi simili restano orfani. Può essere un limite della regola
  usata per ricavare i nomi: anomalia da guardare, non difetto accertato.
- Installa con una sola copia in `override`, senza toccare WED né ARE.

**Conflitti tra mod di aree**:

| Coppia | Dati |
|---|---|
| BGGO ed EET_BGEE Denoised | **misurato** sui nomi dei file: 69 TIS in comune su 197 di BGGO; per 33 BGGO cambia anche il WED |
| BGGO e BG2EE Denoised | krion64: 6 aree in comune (catalogo) |
| Druid Grove e BG2EE Denoised | conflitto in lcc-docs |

75 TIS notturni sono solo in BGGO.

Mettere Denoised dopo BGGO è l'ordine peggiore: BGGO cambia anche porte e WED,
mentre Denoised rimette sfondi fatti per la mappa originale. Questa è una
deduzione, non una prova. L'autore di BGEE Graphics Enhanced consiglia, per il
suo mod, di installare BGGO per ultimo (89746).

## Il piano fatto con iemod-fetch

EET finto, mod non scaricati, elenco in disordine. Il programma verifica solo
l'ordine: 0 componenti rifiutati, ma quasi tutti "unchecked" perché manca il tp2.

- BGGO viene spostato correttamente dopo EET e prima di EET_end.
- Il conflitto BGGO / BG2EE Denoised viene segnalato con le regole di krion64.

**Due lacune del programma**, confermate e assegnate a un lavoro
a parte; qui il codice non cambia:

1. **HPS non viene messo dopo EET_end.** Se è scritto prima, resta prima e il
   piano dice comunque "VERIFIED". Il programma non sa dove collocarlo e lo
   dichiara, ma la regola dell'autore non è nei dati. Fino alla correzione
   (prevista nell'ADR-0085) va spostato a mano.
2. **Dalla riga di comando, il conflitto BGGO / EET_BGEE Denoised non viene segnalato.** lcc-docs lo
   conosce (mod 2153 e 146), krion64 non ha quel mod, e il rapporto non lo mostra.
   Il programma leggeva i conflitti di lcc-docs senza usarli (98 coppie, di cui
   63 per EET, contate a parte): ora sono un avviso nel rapporto e nel wizard.

## Decisione proposta

**Contesto.** BGGO e Denoised riscrivono gli stessi sfondi: se ne sceglie uno.

**Decisione.** BGGO, perché dichiara EET e Linux ed è aggiornato al 2026.
Denoised è fermo al 2022 e l'autore lo dà per incompleto.

**Conseguenze.** Si guadagnano notti, luci e porte, non una risoluzione più alta.
Chi cerca soprattutto nitidezza resterà in parte deluso.

## Profilo A: prudente

Linux nativo, EET, 2.7. Un solo mod grafico.

| Ordine | Mod | Componenti | Stato |
|---|---|---|---|
| 1 | EET | 0 | nucleo |
| 2 | BGGO v3.6 | 0 (Core) | letto nel tp2 |
| 3 | tutti i mod che toccano le aree (missioni, PNG) | secondo il piano | lcc-docs avverte di crash se BGGO viene dopo |
| 4 | EET_end | 0 | chiusura |

Il componente 4 di BGGO (grafica alternativa di un ponte) è facoltativo: per
la prova va lasciato fuori.

**Prima di installare**, dopo il download, confrontare i numeri qui sopra con:

```bash
iemod-fetch --describe-mods componenti.json -t Mods
```

**Spazio.** 1,46 GB di archivio. Archivio, cartella estratta e copia in `override`
fanno circa 4,5 GB. È una stima: suppone che i file già compressi non si
riducano, come nel pacchetto misurato (645 MB di zip, 623 MB estratti). Si
aggiungono le copie dei giochi.

**Impostazioni del gioco** (menu Grafica), reversibili e senza mod:

- *Nearest Neighbour Scaling*: più nitido, ma più pixelato con lo zoom. I pareri
  letti sono opposti: provarlo acceso e spento.
- *Sprite Outlines*: contorno scuro attorno ai personaggi. Questione di gusto.
- Zoom: gli sfondi non hanno più dettaglio di prima. Meno zoom, meno sfocatura.

**Rischi.** BGGO su 2.7 non ha conferme né segnalazioni trovate. krion64 riporta,
come ipotesi, un possibile errore se lo si reinstalla sopra un tentativo fallito:
in quel caso ripartire dalla copia pulita.

## Profilo B: massimo

Tutto ciò che segue è **meno sicuro**. Aggiungere un passo alla volta, solo dopo
che il profilo A funziona.

| Passo | Aggiunta | Posto | Rischio |
|---|---|---|---|
| B1 | Remastered Spell Icons, 0 | dopo l'interfaccia, prima di EET_end | 2.7 n.d. |
| B2 | HPS Portraits, 0-3 | **dopo EET_end**, a mano | 2.7 e Linux n.d.; cambia lo stile dei ritratti |
| B3 | una sola interfaccia: LeUI (già nel piano dell'utente) **oppure** Infinity UI++ | dopo EET, prima di BGGO | vedi sotto |
| B4 | *al posto di BGGO*: BG2EE Denoised, 0, ed EET_BGEE Denoised, 0 | prima dei mod di aree | difetti su porte e acqua; mai insieme a BGGO |
| B5 | BGEE Graphics Enhanced | solo un BG:EE **separato**, non EET | gioco Windows con Wine/Proton, EEex e DLL; combinazione non provata |

I numeri dei componenti di questa tabella vengono dal catalogo, tranne
EET_BGEE Denoised (misurato).

Download di A + B1 + B2 + Infinity UI++: circa 2,5 GB. Con B4 al posto di BGGO:
circa 2,2 GB. Sul disco, circa tre volte tanto (stessa stima di prima).

**B3, interfacce sulla 2.7.** La 2.7 ha cambiato la funzione `t()` in
`getUiString()`. EE Fixpack ha (letto a parte) un alias di compatibilità
solo nel ramo `master` (luglio 2026), non nella Beta_2 del 03/05/2026. Quindi:

- LeUI: Hidden Gameplay Options 5.1 o successivo, già nel piano dell'utente,
  aggiunge l'alias `t = getUiString` (fonte: il suo tp2, blocco `ALWAYS`, versioni
  5.1 e 5.3). Le etichette dovrebbero quindi funzionare:
  non è stato provato in gioco. Va installato dopo LeUI (catalogo).
- In alternativa, LeUI ed EEUITweaks con EE Fixpack `master` prima di loro, da provare.
- EEUITweaks ha una segnalazione di schermate rotte sulla 2.7 (G3 30832, p. 9,
  riferita, non riletta qui).
- Infinity UI++ è l'unica che dichiara la 2.7.

**Quale interfaccia, e con che cosa.** Due scelte che non si mescolano:

| | Interfaccia 1 | Interfaccia 2 |
|---|---|---|
| Base | LeUI 4.9.1 | Infinity UI++ 1.42, componente 0 |
| EEUITweaks 4.0.7 | in parte: 11 componenti dei 20 del piano si installano, più il 5020 (misurato) | **no** |
| Hidden Gameplay Options 5.3 | sì, dopo LeUI | sì, dopo Infinity UI++: 12 voci su 15 provate si installano (misurato a parte) |
| Punto forte | convive con il piano dell'utente | dichiara la 2.7, è tradotta in italiano |
| Punto debole | dichiara solo la 2.6 | si perdono i componenti di EEUITweaks |

L'ordine è lo stesso: prima la base, poi ciò che modifica `UI.MENU`.

**La prova con EEUITweaks.** Gioco finto EET, WeiDU vero, due
prove indipendenti con le versioni 251 e 252 e gli stessi risultati. Dice solo se WeiDU
installa: **non dice nulla su aspetto e avvio del gioco.** Su Infinity UI++ 1.42:

| Componenti di EEUITweaks | Errore | Causa |
|---|---|---|
| 1030, 1100, 2030, 2050, 2130 | `Str.replace: reference to unmatched group` | `UI.MENU`, righe 1292, 1330 e 11445, contiene `'\239\188\154'`: WeiDU legge `\2` e `\1` come gruppi |
| 1000, 1050, 2000, 2010, 2070, 2120 | `Unable to patch ... menu` | EEUITweaks non trova ciò che cerca: i menu sono disposti in modo diverso |

Scrivendo quelle tre righe come `string.char(239,188,154)`, i primi 5 si
installano e gli altri 6 no (misurato). È una prova di diagnosi, non una modifica
consigliata: come si presentano in gioco non è noto. Una segnalazione a monte è
già aperta (`Renegade0/InfinityUI` #80), senza la causa.

**Gli altri 9 componenti di EEUITweaks nel piano**, provati su LeUI 4.9.1; i motivi
sono letti nel tp2:

| Componente | Esito | Motivo |
|---|---|---|
| 2090, 2100 | saltati, sempre su EET | solo per PST:EE |
| 2080, 2140 | saltati, sempre su EET | solo per BG:EE |
| 1060 | saltato | su EET richiede l'interfaccia EET_gui, quindi non va con LeUI né con Infinity UI++ |
| 4030 | tentato, poi errore | l'autore lo esclude se c'è LeUI. Installato con `--force-install-list`, come fa mod_installer, WeiDU 251 ignora quell'esclusione e lo prova lo stesso; il mod però non ha un tema per LeUI e si ferma con un errore |
| 5020 | si installa aggiungendo `BITS.IDS` | nel gioco finto mancava quel file |
| 3000, 3010 | non provabili qui | manca `XPLEVEL.2DA`; il 3010 richiede il 3000 |

I primi sei vanno tolti a mano dal piano per EET con LeUI. Cinque verrebbero solo
saltati; il 4030 invece darebbe un errore durante l'installazione.

**Hidden Gameplay Options con Infinity UI++** (misurato a parte, non ripetuto qui):

- Le voci 15 e 21 risultano "non disponibili per questo gioco"; la 200 non si può
  provare senza i file del gioco.
- Il tp2 vieta solo la 29, la 30, da 300 a 304 e la 306, e il readme dichiara piena compatibilità.
- BWS-NG segna quasi tutte le voci come incompatibili: non corrisponde a questa prova.

**Altri limiti di Infinity UI++:**

- Segnalazioni aperte a monte: #68 (2.7, schermata di scelta
  della campagna), #71 e #79 (blocchi nell'inventario).
- Per krion64 è incompatibile con Talents of Faerûn, e SCS richiede
  `Force_Difficulty_Widget = 1` in `stratagems.ini`.

**Spostare gli elementi dell'interfaccia di gioco.** Due modi, letti nei file e
**non provati in gioco**:

- *Con entrambe le interfacce*: Hidden Gameplay Options 5.3, componente 11,
  "Enable UI Edit Mode". Con F11 si entra nella modalità e si trascinano gli
  elementi, con F5 si vede l'anteprima (testo dell'opzione, `mod.tra` @1101).
  L'opzione stessa richiede un riavvio per attivarsi. **Non è verificato che le
  posizioni restino dopo il riavvio.** Il componente non si installa insieme allo
  0 dello stesso mod (che le include tutte) né al 1010 di EEUITweaks (tp2).
- *Con Infinity UI++ 1.42*: l'opzione "Finestra messaggi sbloccata" permette di
  spostare e ridimensionare il riquadro dei messaggi. Il codice ne scrive la
  posizione nelle impostazioni (`RgMessUnlockedCoor`) e la rilegge. Anche i
  pulsanti di scelta rapida si trascinano (`rgDragHotkeyButton`).

**Scelta consigliata.** Per restare vicini al piano attuale, l'interfaccia 1. Chi
vuole Infinity UI++ prende la 2 e toglie EEUITweaks dal piano. In entrambi i casi
la prima prova resta BGGO da solo, con l'interfaccia originale.

**Fuori da entrambi i profili:**

- *LightingPack e drunkshaders*, per la segnalazione di schermo nero con Mesa.
- *[IEX](https://forums.beamdog.com/discussion/90883/)*: estende il motore anche su
  Linux nativo e legge mappe 2x/4x/8x. Potrebbe rendere inutile Wine, ma è
  sperimentale. Dati letti a parte nel sorgente e negli annunci, non riletti qui:
  versione 0.6.13 del 26/12/2026, GPL-3.0; provato dall'autore su un
  desktop Linux nativo (KDE) dalla 0.4.3; mappe HD solo con OpenGL; si avvia con
  `./iex-launch.sh`; EET dichiarato supportato, ma negli annunci dell'autore
  risulta più volte non provato. Va provato, se mai, dopo il profilo B e su una
  copia a parte.

## Piano di lavoro

### 1. Verifica iniziale

- Copie nuove di BG:EE e BG2:EE 2.7. Gli originali non si toccano.
- Avviare entrambe le copie senza mod e annotare scheda grafica e driver
  (`glxinfo -B`).
- Spazio libero sufficiente per copie e mod.

### 2. Installazione

1. EET ed EET_end, senza grafica. Avviare.
2. Da copie pulite: EET, BGGO, EET_end. Interfaccia originale.
3. Solo se va bene, i mod di contenuto e poi il profilo B, un passo alla volta.

### 3. Prova breve (circa 20 minuti)

Usare una partita nuova, non un salvataggio importante.

| Che cosa fare | Va bene se | Segnale di problema |
|---|---|---|
| Avviare e iniziare BG1 | menu e Candlekeep visibili | schermo nero, uscita |
| Girare Candlekeep, zoom minimo e massimo | sfondo continuo | righe, riquadri neri o fuori posto |
| Aspettare la notte | finestre illuminate, luci al posto giusto | luci sospese, sfondo ancora diurno |
| Aprire e chiudere tre porte, di giorno e di notte | l'immagine segue la porta | pezzi di muro sbagliati |
| Entrare e uscire da due edifici | si torna alla stessa porta | crash al cambio area |
| Guardare una zona con acqua | acqua animata, bordi puliti | righe nere, colori errati |
| Iniziare BG2 e uscire dal primo sotterraneo | stessi controlli | come sopra |
| Salvare, chiudere, ricaricare | nessuna differenza | crash al caricamento |

Da mandare:

- i due `WeiDU.log` e il rapporto diagnostico di iemod-fetch, letto prima di inviarlo;
- schermate dello stesso punto senza e con BGGO, giorno e notte;
- per ogni difetto: nome dell'area, ora di gioco, se c'è anche senza BGGO;
- scheda grafica, versione di Mesa o del driver.

**Criterio.** Il profilo A passa se non ci sono crash e nessun difetto assente
nella copia senza BGGO. Solo allora ha senso pubblicare un preset.

## Una selezione con Infinity UI++, poche missioni e l'IA di SCS

Richiesta dal proprietario: EET, 2.7, Linux nativo, GOG o Steam. **Nessuna parte è
stata provata in un gioco vero**: aspetto, avvio e partita non sono noti.

**Che cosa contiene**, in ordine di installazione:

| Mod | Componenti | 2.7 | Italiano |
|---|---|---|---|
| DlcMerger 2.1 (su BG:EE) | 1 | citata nel readme | sì |
| EE Fixpack `6616176` (BG:EE e BG2:EE, prima di EET) | 0 | sì | no |
| EET 15.0 | 0 | sì | sì |
| Infinity UI++ 1.42 | 0 | sì | sì |
| Hidden Gameplay Options 5.3 | 11 | sì | sì |
| Remastered Spell Icons 1.0 | 0 | non dichiarato | no |
| BG Quests and Encounters 31 | 1, 3, 4, 5, 7, 14, 15 | non dichiarato | sì |
| Adalon's Blood 17.3 | 0 | non dichiarato | sì |
| Tower of Deception 4.1.0 | 0 | non dichiarato | sì |
| Sword Coast Stratagems 35.21 | 5900, 6000, 6010, 6030, 6040, 6100, 6300, 6310, 6320, 6520, 6540, 6550, 6560, 6570 | non dichiarato | in parte (testi fermi alla 34.10) |
| EET_end 15.0 | 0 | sì | sì |
| HPS Portraits 1.3.2 | 0, 1, 2, 3, 9 | "2.6.6 come minimo" | no |

Di SCS c'è solo l'IA. I componenti che modificano l'interfaccia sono esclusi. Il
4100 in particolare: con Infinity UI++ apre una finestra di errore bloccante a ogni
avvio, visto in gioco dall'autore di SadoEE (fonte: il suo `COMPATIBILITY.md`).

**Che cosa è stato controllato:**

- Simulazione con i tp2 veri: 36 componenti su 36 si installerebbero, 0 rifiutati,
  0 non controllati, ordine confermato.
  "Non controllati" conta solo i tp2 non letti. Quattro componenti chiedono anche
  un file o una variabile, che un piano non conosce: EE Fixpack 0 (due volte, i
  propri file: ci sono), EET 0 (WeiDU a 64 bit: la 251 per Linux lo è) e Hidden
  Gameplay Options 11 (`ui.menu`: installato con WeiDU sul gioco finto). Sono gli
  stessi quattro anche nella variante con le mappe.
- WeiDU 251 su un gioco finto: Infinity UI++, Hidden Gameplay Options 11 e
  Remastered Spell Icons si installano. Le missioni e SCS non si possono provare
  così: servono i file del gioco vero.
- Conflitti: BWS-NG segna Infinity UI++ contro Hidden Gameplay Options, ma il
  tp2 di queste non vieta l'11, e l'11 si installa. Due missioni rifiutano
  EET_end: è solo un vincolo d'ordine, rispettato.

**Tre cose da sapere prima di usarla:**

1. In `Mods/stratagems/stratagems.ini` va messo `Force_Difficulty_Widget = 1` prima
   di installare. Altrimenti SCS modifica l'interfaccia, e con Infinity UI++ è
   segnalato un errore Lua all'avvio (`M_DW_OOD.lua`). Che il valore 1 basti è letto
   nel codice di SCS e suggerito da krion64, non provato.
2. Con la versione 4.5.0 il preset va caricato dopo il download dei mod: prima, la
   pagina dei mod lascia fuori i componenti che non conosce ancora, HPS compreso. HPS
   è nei cataloghi lcc-docs e BWS-NG, che non ne elencano però i componenti; che il
   programma lo scarichi (RAR, 772 MB) non è provato. Dalla versione successiva quei
   componenti restano scelti, segnati «known once downloaded» (ADR-0095).
3. La pagina dei mod mette EE Fixpack solo su BG:EE, se non si spunta «EE Fixpack
   on BG2:EE too, before EET» (ADR-0091). Un preset che lo chiede su entrambi i
   giochi la spunta da solo.

**Variante con le mappe.** La stessa selezione con BGGO 3.6, componente 0, subito
prima delle missioni: 37 componenti su 37 nella simulazione, 0 rifiutati, 0 non
controllati. È il miglioramento più ampio delle mappe, ma non dichiara la 2.7: da
usare dopo che BGGO da solo ha superato la prova breve.

**SadoEE 1.0.26** (MIT, italiano, 2.6.6 e 2.7.3 dichiarate) non migliora la grafica e
richiede EEex. Su Linux nativo servirebbe IEX, ancora sperimentale: fuori.

## Fonti

- BGGO: README di `Spellhold-Studios/Baldurs-Gate-Graphical-Overhaul`
- Denoised: [Beamdog 83893](https://forums.beamdog.com/discussion/83893/);
  `haifengkao/EET_BGEE_AI_Denoised_Areas`
- Mappe x4: [Beamdog 89746](https://forums.beamdog.com/discussion/89746/infinityengine-enhancer/);
  `TheForgotten69/BGEE-Graphics-Enhanced`; `Gaurox/BG2-HD-Visual-Project`
- HPS: [Beamdog 90670](https://forums.beamdog.com/discussion/90670/the-hps-portraits-project-v1-0)
- Infinity UI++: [Beamdog 87209](https://forums.beamdog.com/discussion/87209/mod-infinity-ui-v1-4/p33);
  versione 1.42 da krion64
- Remastered Spell Icons: [Beamdog 88266](https://forums.beamdog.com/discussion/88266)
- Impostazioni: [discussione Steam](https://steamcommunity.com/app/257350/discussions/0/1693788384130487442/) (estratto)
- Cataloghi: `RiwsPy/lcc-docs`, `krion64/krion64.github.io`,
  `Selphira/BigWorldSetup-Next-Generation`
