# Decisioni aperte

Le sette questioni rimaste in sospeso e a che punto sono. Le decisioni del
proprietario sono del 2026-12-23; quelle che cambiano il progetto sono in un
ADR in [`ADR.md`](ADR.md).

Stato: 2026-12-23, `main` a a499dd0, release **4.2.0** (c7ffb44) pubblicata.

Sotto ogni titolo, **Stato** dice cosa è deciso o fatto e cosa resta. Il resto
della sezione è l'analisi del 2026-12-22, su `main` a 6a92f94 e sugli zip
4.1.0: è lasciata com'era, come motivazione, e dove parla al presente va letta
a quella data. MB = 1.000.000 di byte.

## In breve

| # | Questione | Esito | Cosa resta |
|---|---|---|---|
| 1 | Sorgenti LGPL/GPL nelle release | **Deciso: B** il 2026-12-23 (ADR-0072); fatto (#147, a4d3773, in 4.2.0, e #161) | nulla: i sorgenti del runtime AppImage e il controllo dei link escono con la prossima release |
| 2 | Tema GTK3 nel wizard Linux | **Deciso: togliere**, dopo la prova A6 (ADR-0068) | la prova A6 su GNOME (proprietario), poi la PR |
| 3 | F5, dati di gioco reali | **Deciso: D**, script locale, niente credenziali GOG in CI (ADR-0069) | macchina e cadenza (proprietario); lo script |
| 4 | Firma del codice | **Deciso: rimandare** (ADR-0070) | i segnali per riaprire (la risorsa di versione è in `main`, #158, a499dd0) |
| 5 | winget, Flathub, app ID | **Deciso**: winget sì, Flathub no per ora, app ID `io.github.gsamuele78.iemod-fetch` | l'invio a winget (il cambio di ID è fatto con la #159) |
| 6 | Prossimo item M8 | **Deciso**: 53a, 47, resto del 53, 52 (ADR-0071) | il lavoro |
| 7 | Test reale pre-release | **Fatto in gran parte in CI** (#145, 2f8757d) | A6 su GNOME, EET completo, macOS |

Le assunzioni del 2026-12-22 restano: il proprietario agisce come persona fisica
nell'UE, la priorità è il giocatore su Linux e Windows, e non si sa quanti
utenti reali ci siano.

---

## 1. Sorgenti LGPL/GPL e runtime AppImage

**Stato: deciso, B**, il 2026-12-23 (ADR-0072); fatto con la #147
(a4d3773), pubblicata con la 4.2.0, e con la #161, che esce con la prossima.

- Fatto: Qt Virtual Keyboard, Qml e Quick non sono più nei bundle; il build si
  ferma se entra un modulo Qt non LGPL; `NOTICE-Qt.txt` punta ai sorgenti della
  versione esatta di Qt (`submodules/`) e di PySide6 (`PySide6-<versione>-src/`)
  (ADR-0058, emendamento; `packaging/gui_bundle.py`).
- Fatto dopo la 4.2.0: la release allega i sorgenti del runtime AppImage nelle
  versioni usate nel build (circa 10 MB; la tabella sotto stimava 5) e
  `NOTICE-AppImage-runtime.txt` nomina mimalloc. La 4.2.0 allega solo
  `mod_installer-16.0.0-source.tar.gz`.
- Fatto: `source-links.yml` chiede ogni giorno se i link negli avvisi
  dell'ultima release rispondono.
- Verificato il 2026-12-23 dalla CI: i 74 link degli avvisi della 4.2.0
  rispondono tutti, quelli di Qt e PySide6 compresi
  ([run](https://github.com/gsamuele78/iemod-fetch/actions/runs/51312213924)).
- Le release fino alla 4.1.0 restano com'erano.

**Raccomandazione: B**, cioè togliere ciò che è GPL e non serve, puntare ai
sorgenti esatti e allegare solo quelli del runtime AppImage.

### Contesto

Non è un parere legale. "Alta" significa che lo dice il testo della licenza o
la FSF; "media" che è una lettura ragionevole di quel testo.

| Cosa si distribuisce | Cosa chiede la licenza | Cosa fa oggi il progetto | Certezza |
|---|---|---|---|
| Qt e PySide6 (LGPL-3.0), file separati | avviso, testi LGPL e GPL, libreria sostituibile, e **anche i sorgenti**: la FAQ FSF dice che chi distribuisce la libreria insieme al programma, anche con link dinamico, deve fornirli | testi e avviso ci sono; il link è alla **cartella generale** di download.qt.io, non alla 6.12.0 | alta |
| I sorgenti possono stare su un server di terzi? | sì per la v3, 6(d), con "clear directions" accanto al binario e finché serve. La FAQ FSF conferma, e chiede la versione esatta | Launchpad/Debian con versione esatta; Qt no | alta |
| mod_installer (GPL-3.0) | come sopra | sorgenti allegati alla release (9,7 MB) | alta: a posto |
| Librerie di sistema LGPL | "v2.1 o successive" permette di scegliere la v3, quindi il server di terzi; la sola v2.1 dice "from the same place" | copyright e link esatto per pacchetto (ADR-0058) | media: la clausola "o successive" non è stata verificata pacchetto per pacchetto |
| libfuse, **statica** nel runtime AppImage (LGPL-2.1) | sezione 6: sorgenti della libreria e mezzi per ricollegare, "from the same place" | avviso, testo e link al tag upstream | media: il link a terzi è il punto più debole di tutti |
| PyInstaller | eccezione del bootloader | dichiarata nell'avviso | non riverificata: fonte non raggiunta |

**Difetto trovato.** I bundle 4.1.0 di Linux, Windows e macOS contengono **Qt
Virtual Keyboard**. La documentazione Qt la dà sotto licenza commerciale o
**GPL-3.0**, non LGPL. `NOTICE-Qt.txt` dice che tutto Qt è LGPL-3.0: per
questa libreria è sbagliato. Il wizard non la usa: arriva perché PyInstaller
raccoglie tutti i plugin di Qt. Il codice del progetto è MIT, compatibile con
la GPL: il problema è la dichiarazione, non la possibilità di distribuire.

Misurato togliendola dal bundle Linux (8 file, compresi Qml e Quick, che
servivano solo a lei): 17,4 MB in meno sul disco, zip da 93,3 a 86,8 MB;
`--check` risponde `ok` offscreen e su xcb (Xvfb). Su Windows e macOS non è
stato provato.

### Opzioni

| | Opzione | Peso sulla release | Lavoro |
|---|---|---|---|
| A | Lasciare com'è | 0 | 0; restano l'avviso sbagliato e il link generico |
| **B** | Escludere Virtual Keyboard, con un controllo che ferma il build se torna; link esatti a `qt/6.12/6.12.0/submodules/` e `PySide6-6.12.0-src/`; sorgenti del runtime allegati | circa **+5 MB** (stima dai pacchetti Ubuntu: fuse3 4,4 MB, squashfuse 0,1; mancano le versioni esatte del runtime) | mezza giornata |
| C | Come B, più i sorgenti di Qt e PySide6 | circa **+73 MB** (qtbase 49, PySide6 17, altri moduli circa 7). Se resta il plugin PDF serve anche il modulo che lo contiene, non misurato | 1 giorno; i nomi cambiano a ogni versione di Qt |
| D | Come C, più tutti i sorgenti di sistema | **+313 MB** (56 pacchetti, freetype escluso), **+218 MB** senza GTK, di cui 99 solo GCC. Le sole librerie copyleft rimaste: circa 37 MB | 1-2 giorni |
| E | Offerta scritta | 0 | la GPL-3.0, 6(b) e 6(c), la prevede per prodotti fisici o per chi l'ha ricevuta a sua volta: **non adatta a un download**. La LGPL-2.1, 6(c), la ammette, per 3 anni |

### Conseguenze di B

- Avviso corretto e bundle più piccolo su tutti i sistemi.
- Per Qt e le librerie di sistema si dipende da host di terzi: se un link
  muore, l'obbligo resta. Rimedio economico: un controllo periodico dei link,
  e passare a C per ciò che sparisce.
- Le release già pubblicate restano com'erano. Lo zip Linux 4.1.0 contiene
  anche `libreadline` (GPL-3.0), già esclusa su `main` da ADR-0058: vale la
  pena una riga nelle note per entrambe.

**Deciso il 2026-12-23: B.** La parte su Virtual Keyboard e link è nella
4.2.0; il resto va in una release successiva.

---

## 2. Tema GTK3 di Qt nel wizard Linux

**Stato: deciso, B** (ADR-0068), in attesa della prova **A6** su GNOME, che fa
il proprietario. Nessuna modifica al bundle finché la prova non è fatta.

**Raccomandazione: B**, cioè togliere GTK e usare il dialogo del portale,
**dopo** averlo provato su un GNOME vero (sezione 7, riga A6).

### Contesto, misurato sul bundle 4.1.0

`libqgtk3.so` porta con sé 34 librerie che nessun altro usa (GTK, GDK, Cairo,
Pango, HarfBuzz, GIO, ATK...).

| | Oggi | Senza GTK | Senza GTK e Virtual Keyboard |
|---|---|---|---|
| Cartella | 236,5 MB | 217,0 (-19,5) | 199,5 (-36,9) |
| Zip | 93,3 MB | **85,9 (-7,4)** | **79,4 (-13,9)** |
| squashfs zstd, simile all'AppImage | 77,2 MB | 70,9 (-6,3) | 65,5 (-11,7) |

La stima di "decine di MB" in ADR-0058 vale quindi solo sul disco, non sul
download.

**Chi lo usa davvero** (PySide6 6.12.0 sotto Xvfb, plugin caricato):

| Desktop | Tema scelto da Qt | Dialogo dei file |
|---|---|---|
| GNOME, XFCE | `gtk3` | GTK nativo |
| KDE | `kde`: **GTK non viene caricato** | quello di Qt |
| GNOME senza `libqgtk3.so` | `gnome`, interno a Qt | quello di Qt: funziona, ma è spartano |

Con l'edizione KDE di Bazzite, Steam Deck e CachyOS con KDE il peso non serve
a nulla. Lo stile dei controlli è `fusion` in tutti i casi: su GNOME cambiano
font, icone, colore di fondo e soprattutto il dialogo con cui si sceglie la
cartella del gioco. Se il tema scuro viene seguito anche senza GTK non è
stato misurato.

Il bundle contiene già `libqxdgdesktopportal.so`, che apre il dialogo del
desktop attraverso il portale. Si attiva con
`QT_QPA_PLATFORMTHEME=xdgdesktopportal`. Qui si è verificato solo che il tema
si carica e che, **senza** portale, torna il dialogo di Qt.

**Flatpak:** stessa cartella, quindi stesso risparmio di massima. ADR-0064
conta già sul portale nel sandbox; che lì GTK non venga mai caricato è
probabile, non misurato.

### Opzioni

| | Opzione | Pro | Contro |
|---|---|---|---|
| A | Tenere GTK | nessun rischio | 34 librerie con licenze e CVE da seguire, per GNOME e XFCE |
| **B** | Toglierlo, e su GNOME/XFCE scegliere il tema del portale se l'utente non ne ha impostato uno | dialogo nativo ovunque ci sia il portale | da provare; il tema del portale non dà per forza font e icone di GNOME |
| C | Toglierlo e basta | il più semplice | su GNOME il dialogo spartano |

### Conseguenze di B

- 34 librerie di sistema in meno su 81 e 23 pacchetti sorgente in
  meno su 56.
- Chi ha GNOME o XFCE senza portale vede il dialogo di Qt.
- Si torna indietro togliendo un'esclusione da `gui_bundle.py`.

**Da decidere:** B se la riga A6 va bene, altrimenti A o C?

---

## 3. F5: dati di gioco reali

**Stato: deciso, D** (ADR-0069): script locale sulla macchina del proprietario,
nessuna credenziale GOG in CI. Il criterio di F5 nel ROADMAP è aggiornato.
**Restano da scegliere al proprietario la macchina e la cadenza**; lo script non
è scritto.

**Raccomandazione: D ora**, cioè uno script locale. C solo se serve una
cadenza fissa. **Mai A. B richiede una decisione esplicita, ed è sconsigliata.**

### Contesto

F5 chiede BG:EE+SoD e BG2:EE 2.7.3.0 (la 2.6.6.0 fino a EET v14.1) per provare la fusione EET vera. Il
repository è **pubblico**. Due fatti pesano:

- **GitHub:** i runner self-hosted "should almost never be used for public
  repositories", perché chiunque può aprire una PR e compromettere la
  macchina, anche in modo persistente. L'approvazione delle PR da fork
  attenua soltanto: con le impostazioni basate sui "primi contributi", basta
  un refuso accettato in passato per non doverla più chiedere.
- **GOG, User Agreement 3.3:** account e contenuti sono personali e non
  condivisibili. Se un segreto CI o una cache con i giochi violi il punto non
  è chiaro; il rischio pratico è l'account.

Le mod sono **codice di terzi**: WeiDU può eseguire comandi durante
l'installazione. Qualunque macchina scelta va trattata come esposta, anche
senza PR ostili.

### Opzioni

| | Opzione | Rischio | Costo |
|---|---|---|---|
| A | Runner self-hosted sul repo pubblico | **alto**: codice altrui sulla macchina di casa | basso all'inizio, poi manutenzione |
| B | Credenziali GOG come segreto e runner GitHub | medio-alto: segreto a lunga vita, contro la regola di RELEASING.md; download di molti GB a ogni giro; login automatico fragile | 1-2 giorni |
| C | Repo **privato** separato, runner in una VM, che prende solo i tag pubblicati | medio-basso: nessuna PR esterna lo raggiunge | 2-3 giorni e la cura del runner |
| **D** | Script e timer systemd utente, in VM o container usa e getta, sui tag pubblicati; il risultato si allega a mano | basso: nessun token, nessuna porta aperta | 1-2 giorni |
| E | Solo test manuale (sezione 7) | minimo | 0; niente regressioni automatiche |

### Conseguenze di D

- **F5 va riscritto.** Il ROADMAP lo dà per fatto quando "a self-hosted runner"
  esegue il piano ogni notte, in entrambi i punti in cui compare. Con D il
  criterio diventa: lo script locale installa il piano minimo sui giochi veri a
  ogni release, e il risultato è allegato.
- Giochi in sola lettura; ogni giro lavora su una copia (reflink su Btrfs o
  XFS). Spazio: circa 30 GB, la cifra della guida. La durata non è misurata.
- Prodotti: `results.json`, `WSETUP.DEBUG` e i due `WeiDU.log`, cioè il
  corpus che manca all'item 47. Nessun file dei giochi.
- Non è un gate: una regressione si vede dopo, non sulla PR.
- Il giro minimo è quello del ROADMAP: DlcMerger, EEFixPack, EET, EET_end.

**Da decidere:** D? Su quale macchina, e settimanale o per release? La regola
"nessuna credenziale GOG in CI" va scritta in un ADR?

---

## 4. Firma del codice

**Stato: deciso, A: rimandare** (ADR-0070). Si riapre quando ci sono insieme:
installer pubblicato (dalla 4.2.0 lo è), winget accettato, segnalazioni di
utenti esterni. La risorsa di versione negli exe è in `main` (#158, a499dd0),
non ancora in una release.

**Raccomandazione: rimandare entrambe le firme.** Fare ora solo ciò che
servirebbe comunque. Nessuna richiesta è stata avviata.

### Contesto

**Windows, SignPath Foundation** (gratuita, con regole precise):

| Requisito | Stato |
|---|---|
| Licenza OSI, nessun componente proprietario | sembra di sì (MIT, LGPL, GPL, MPL) |
| Già rilasciato nella forma da firmare | l'installer ancora no: esce con la 4.2.0 |
| **"Verifiable reputation"** per gli eseguibili | **punto debole**: 0 stelle, un solo manutentore, primo commit a settembre 2026 e **fork** su GitHub (di `EarlRagnar78/iemod-fetch`). Possono rifiutare senza appello |
| Nome e versione del prodotto nei metadati dei file firmati | **mancano**: `iemod-fetch-gui.exe` 4.1.0 non ha risorsa di versione |
| Pagina "Code signing policy" con ruoli e privacy | manca |
| MFA per tutti, ruoli assegnati, **approvazione manuale di ogni release** | da fare; la release non sarebbe più tutta automatica |
| Firmare solo binari propri | `mod_installer.exe` e le DLL di Qt restano non firmati nel pacchetto: ammesso, oggi |

L'editore mostrato sarebbe **SignPath Foundation**. Tempi: non dichiarati.

**La firma non toglie subito l'avviso.** Nel forum Microsoft si legge che la
reputazione SmartScreen si accumula con i download e che nemmeno i
certificati EV la saltano più. Fonte debole: sono risposte del forum, non
documentazione.

**Alternativa a pagamento:** Azure Artifact Signing, circa 10 USD al mese
(prezzo da fonte secondaria). La documentazione Microsoft ammette
organizzazioni UE, ma le **persone fisiche solo in USA e Canada**: esclusa,
salvo firmare a nome di un'organizzazione.

**macOS:** Apple Developer Program, **99 USD/anno**; poi certificato
Developer ID, hardened runtime e notarizzazione. Oggi la firma è ad hoc e
macOS blocca l'app finché l'utente non la autorizza. Download dello zip macOS
4.1.0: 1.

### Cosa cambierebbe nel workflow

- **Windows:** si firma l'exe, poi si costruisce l'installer, poi si firma
  l'installer; SHA256SUMS, attestazione e manifest winget **dopo** la firma.
  Serve `SIGNPATH_API_TOKEN`: il primo segreto obbligatorio, contro "No
  long-lived secrets". Come firmare il disinstallatore, che Inno Setup genera
  da sé, è da verificare.
- **macOS:** `codesign` con Developer ID al posto della firma ad hoc, invio
  ad Apple, attesa e "staple"; certificato e chiave API come segreti. Da
  provare con PyInstaller e con `mod_installer`, che è un programma a parte.

### Opzioni

| | Opzione | Costo | Effetto |
|---|---|---|---|
| **A** | Rimandare; aggiungere la risorsa di versione all'exe | 1-2 ore | l'exe mostra nome e versione |
| B | Richiesta a SignPath subito | 1-2 giorni e l'attesa | rischio concreto di rifiuto per reputazione |
| C | Apple | 99 USD/anno, 1-2 giorni | utile solo con utenti macOS |

**Conseguenze di A:** gli avvisi restano, già spiegati nel README. Si
riconsidera SignPath con l'installer pubblicato, winget accettato e utenti
esterni che lo segnalano.

**Da decidere:** A? E quale segnale fa riaprire la questione?

---

## 5. winget, Flathub e app ID

**Stato: deciso.**

- **winget sì.** La #145 prova `winget validate` e l'installazione da manifest
  locale (con l'installer non firmato, SmartScreen lo ferma se l'indirizzo non è
  di un sito attendibile). L'invio a winget-pkgs resta del proprietario.
- **App ID: `io.github.gsamuele78.iemod-fetch`**, cambiato con la #159. La 4.2.0 ha
  ancora quello con il trattino basso; chi la usa sposta i dati a mano (README).
- **Flathub no, per ora.** ADR-0064 e RELEASING.md ora dicono che Flathub chiede
  il build da sorgente, non lo zip della release.

**Raccomandazione del 2026-12-22** (per l'app ID si è deciso altrimenti): winget
sì, dopo la prova dell'installer (sezione 7, C);
app ID invariato finché Flathub non risponde; Flathub no per ora. Nessuna PR
esterna è stata aperta.

### 5a. App ID Flatpak

> **Deciso il 2026-12-23:** `io.github.gsamuele78.iemod-fetch`, senza aspettare
> Flathub (ADR-0064, emendamento). Il testo sotto è quello su cui si è deciso.

Le fonti tirano in due direzioni:

- **Flathub** ricava l'indirizzo del repository "by taking the last component
  of the ID as-is" e ammette il trattino solo lì: "A dash `-` is only allowed
  in the last component". L'obbligo di convertire il trattino in trattino
  basso riguarda "the domain portion", non l'ultima parte.
- **D-Bus** sconsiglia il trattino nei nomi: "it is recommended that new D-Bus
  names consistently replace hyphens with underscores". La documentazione
  Flatpak rimanda a quella specifica, e considera non valido il trattino
  "except in the last component".

| ID | A favore | Contro |
|---|---|---|
| `io.github.gsamuele78.iemod_fetch` (fino alla 4.2.0) | segue la raccomandazione D-Bus; nessun lavoro | l'indirizzo ricavato è `github.com/gsamuele78/iemod_fetch`, non questo repo: serve un'eccezione, che Flathub prevede "after manually checking" |
| `io.github.gsamuele78.iemod-fetch` | l'indirizzo ricavato è questo repo | ammesso, ma sconsigliato da D-Bus. Oggi l'app non chiede un nome D-Bus proprio nei permessi |
| dominio proprio, es. `org.esempio.iemod_fetch` | sopravvive a un cambio di account | un dominio da tenere per sempre |

Nessuno dei primi due è sbagliato. La domanda da fare ai revisori, su una
issue di flathub/flathub o in chat, è una: l'eccezione per `iemod_fetch` è
ordinaria? La deve scrivere il proprietario.

**Cambiare dopo la pubblicazione:** l'app va ripresentata da capo e la
vecchia marcata a fine vita; Flatpak chiede all'utente se migrare, e i dati
seguono. Ma Flathub **non accetta** rinomine che non cambiano la parte di
dominio: passare da `iemod_fetch` a `iemod-fetch` dopo sarebbe rifiutato,
salvo eccezioni.

**Anche senza Flathub**, chi installa il bundle della release ha progetto e
mod in `~/.var/app/<id>/`: con un nuovo ID li troverebbe vuoti e dovrebbe
spostarli a mano. Ogni release con l'ID attuale aumenta il costo di un cambio:
oggi è basso, perché la Flatpak è sperimentale.

**Costo del cambio:** circa un'ora. Una costante, tre file da rinominare, il loro
contenuto, un test, e i riferimenti in README, guida e RELEASING.

### 5b. Flathub

| Requisito | Stato |
|---|---|
| **Tutto costruito da sorgente**, senza rete durante il build | **no**: il bundle è la cartella PyInstaller. ADR-0064 e RELEASING.md prevedono un manifest sullo zip della release: per un progetto open source è contro la regola, con eccezioni per vendor noti |
| **Manifest senza contenuto generato o assistito da IA**, nemmeno dichiarandolo | **no**: quello del repo non si può riusare. Va scritto a mano |
| Dichiarare codice e documentazione generati da IA; il revisore può rifiutare per la quantità | 143 commit su 170 citano Claude: la quota da dichiarare è alta |
| PR, descrizione e risposte non scritte da agenti | le deve scrivere il proprietario |
| Storia di sviluppo e uso reale | 3 mesi e mezzo, utenti non dimostrati |
| Metainfo completo, con screenshot | manca |
| App funzionante | **no, oggi**: nella Flatpak HTTPS non funziona, quindi le mod non si scaricano. WeiDU sul portale non è provato (sezione 7, B) |

Costruire da sorgente significa Python 3.14 come modulo, PySide6 (forse dalla
BaseApp di Qt), mod_installer con tutte le dipendenze Cargo elencate. Stima:
**3-5 giorni**, non misurata, più la revisione.

### 5c. winget

| Requisito | Stato |
|---|---|
| Manifest valido, percorso coerente con l'identificatore | generato e validato sugli schemi (ADR-0062); `winget validate` mai eseguito |
| Installazione silenziosa | provata in CI |
| Installer dal sito dell'editore, senza malware | release GitHub; exe **non firmato**, possibile falso positivo della scansione |
| Revisione | validazione automatica, poi moderatore; 10 giorni per rispondere, poi la PR si chiude |

La firma non compare fra i requisiti letti. Va considerato definitivo
l'identificatore `gsamuele78.iemod-fetch`; come si rinomini non è stato
verificato.

### Opzioni

| | Opzione | Conseguenze |
|---|---|---|
| A | Niente canali esterni | nessun impegno; aggiornamenti a mano |
| **B** | winget, e domanda a Flathub sull'ID; Flatpak solo come allegato della release | poco lavoro; una PR a winget-pkgs per ogni versione |
| C | B più Flathub | giorni di lavoro manuale e rischio concreto di rifiuto |

**Da decidere:** confermi `gsamuele78.iemod-fetch` per winget? Chi chiede a
Flathub dell'ID, e quando? In ogni caso RELEASING.md e ADR-0064 vanno corretti
sul manifest Flathub.

---

## 6. Prossimo item M8

**Stato: deciso** (ADR-0071): 53a, 47, resto del 53 (53b-d), 52. Il 53 è
spezzato nel ROADMAP. Nessuno è iniziato.

**Raccomandazione, in ordine:** 53a, 47, resto del 53, 52. Il 53 è un elenco
di cose diverse: conviene spezzarlo.

| Ordine | Item | Valore per il giocatore | Taglia | Prima va misurato |
|---|---|---|---|---|
| 1 | **53a: rapporto finale e pacchetto diagnostico** con i percorsi ripuliti | alto: oggi segnalare un guasto richiede lo script della guida, passo 7 | S | che nel pacchetto non restino home e nome utente; un test con percorsi finti |
| 2 | **47: classificatore di errori noti** | alto **quando qualcosa fallisce**: dice cosa significa l'errore e cosa fare | M | un **corpus etichettato** di output reali: nel repo non ce n'è. Precisione prima di copertura: una diagnosi sbagliata è peggio di nessuna |
| 3 | 53b: script `AT_EXIT` accanto alla mod | ignoto | S | se il problema esiste: contare gli `AT_EXIT` nei tp2 reali |
| 4 | 53c: stima della durata, componenti lenti | medio: EET dura ore | S-M | i tempi per componente di installazioni vere |
| 5 | 53d: wizard tradotto | alto per chi non legge l'inglese | M, più ogni lingua | quante stringhe; chi mantiene le traduzioni |
| 6 | 52: patch comunitarie | medio-alto, ma **modifica il contenuto delle mod** | M e un ADR | quante delle 62 patch valgono per le versioni attuali; autori d'accordo |

**Perché questo ordine.** L'item 47 dipende dai dati: 53a, la sezione 7 e
l'opzione D della sezione 3 li producono. Partire dal 47 vorrebbe dire tarare
i 37 schemi della Forge su esempi inventati. Il 52 sta in fondo perché cambia
la promessa del progetto (scaricare e verificare, non modificare) e sposta su
di noi i guasti delle mod.

**Conseguenza:** il 47 slitta di una o due settimane rispetto al partire
subito. Se il giocatore tipo è italiano o tedesco, 53d può salire al secondo
posto: è una scelta di pubblico, non tecnica.

**Da decidere:** questo ordine, o traduzione prima?

---

## 7. Test reale pre-release, meno di un'ora

**Stato: in gran parte coperto in CI** dalla #145 (2f8757d,
`.github/workflows/packages.yml`, ADR-0066), che usa i pacchetti come un
giocatore: AppImage su sei distribuzioni (X11 con e senza FUSE, Wayland),
installer Windows con winget, Flatpak con le cartelle date in quattro modi e il
dialogo *Browse*, fino a un finto EET completo di 13 componenti con i veri
mod_installer e WeiDU. I due blocchi trovati (certificati, librerie della
finestra) sono corretti nella #148 (62869b5), in 4.2.0.

**Resta:**

- **A6**, il dialogo del portale su un GNOME vero (decide la sezione 2);
- **EET completo** con giochi e mod veri (F5, sezione 3);
- **macOS**;
- ciò che la CI non ha: un desktop vero (un container non è GNOME né KDE),
  SELinux, una GPU, e la risposta a SmartScreen
  ([`GUIDA-TEST-REALE.md`](GUIDA-TEST-REALE.md), sezione 9).

La CI costruisce i pacchetti dal commit in prova, non scarica i file della
release. La checklist qui sotto è quella proposta il 2026-12-22: le indicazioni
sull'aggiro dei certificati e su dove prendere la build sono superate.

**Raccomandazione:** fare A e B sulla macchina Linux e C su Windows prima di
togliere "sperimentale" o inviare a winget. Completa
[`GUIDA-TEST-REALE.md`](GUIDA-TEST-REALE.md), non la sostituisce: installare
i giochi, le copie e i pacchetti di sistema stanno lì.

**Prima di iniziare:** usa una build con la correzione dei certificati. Senza,
su Bazzite, CachyOS e nella Flatpak le prove A5 e B2-B3 falliscono al
download e non dicono niente su WeiDU o sul portale. Debian e Ubuntu, con
AppImage o zip, usano il percorso che il bundle si aspetta.

Per provare subito c'è un aggiro, usato anche dai test in CI. **È un aggiro,
non la correzione**: se lo usi, scrivilo nelle note.

```bash
# Arch, CachyOS
export SSL_CERT_FILE=/etc/ssl/certs/ca-certificates.crt
# Fedora, Bazzite
export SSL_CERT_FILE=/etc/pki/tls/certs/ca-bundle.crt
# Flatpak, su qualunque sistema
flatpak run --env=SSL_CERT_FILE=/etc/ssl/certs/ca-certificates.crt $APP
```

Se la finestra non si apre e l'errore dice "Could not load the Qt platform
plugin", mancano molto probabilmente le librerie della finestra (blocchi noti,
in testa al documento): annota il messaggio e il sistema.

**Dove prendere la build:** nessuna release pubblicata contiene ancora
AppImage, Flatpak o installer. Finché la 4.2.0 non esce, si scaricano da
*Actions → Release*, da un run riuscito su una PR che tocca `packaging/`:
artefatti `gui-ubuntu-24.04`, `gui-windows-latest` e `gui-flatpak` (serve il
login GitHub). Lì `SHA256SUMS` non c'è, quindi A1 e C1 si fanno solo sulla
release.

**Preparazione, fuori dall'ora** (guida, passi 2-4):

- due copie pulite di BG2:EE, `bg2ee-a` e `bg2ee-b`, in `~/iemod-test/games`;
- flathub fra i remote Flatpak **utente** e il runtime già installato:
  `flatpak install --user flathub org.freedesktop.Platform//26.08`;
- AppImage, `.flatpak`, installer e, se c'è, `SHA256SUMS` in `~/iemod-test`;
- una mod piccola da GitHub, **la stessa** in tutte le prove.

### A. AppImage (15 minuti)

| # | Cosa | Atteso |
|---|---|---|
| A1 | `cd ~/iemod-test && sha256sum --check --ignore-missing SHA256SUMS` | tutti OK |
| A2 | `chmod +x *.AppImage && ./iemod-fetch-gui-linux-x86_64.AppImage --check` | `ok`, montata con FUSE |
| A3 | `QT_QPA_PLATFORM=wayland`, poi `=xcb`, davanti allo stesso comando | `ok` in entrambi |
| A4 | Avvio normale con `--project ~/iemod-test/project`, scegli `bg2ee-a` | finestra usabile, gioco riconosciuto |
| A5 | Scarica e installa la mod | download riuscito, riepilogo senza errori; annota i minuti. Un errore di certificato (`CERTIFICATE_VERIFY_FAILED`) è il blocco noto |
| A6 | **Solo GNOME**, per la sezione 2: riavvia con `QT_QPA_PLATFORMTHEME=xdgdesktopportal` e apri il dialogo della cartella | dialogo di GNOME, e la cartella scelta è accettata |

### B. Flatpak e portale documenti (20 minuti)

Usa l'app ID della release che provi.

```bash
APP=io.github.gsamuele78.iemod-fetch      # fino alla 4.2.0: io.github.gsamuele78.iemod_fetch
flatpak install --user ~/iemod-test/iemod-fetch-gui-linux-x86_64.flatpak
flatpak info --user --show-permissions $APP     # nessuna riga filesystems=
flatpak run $APP
```

**B1.** Scegli `bg2ee-b` dal dialogo: la fase 1 deve mostrare la nota sul
portale. **Lascia la finestra aperta** e, in un altro terminale, prova il
portale senza WeiDU (xdg-desktop-portal #1812):

```bash
flatpak documents            # trova l'ID della cartella
D=/run/user/$(id -u)/doc/<ID>/bg2ee-b
flatpak run --command=sh $APP -c 'cd "$1" && readlink /proc/self/cwd &&
  echo ok > .iemod-a && mv .iemod-a .iemod-b && cat .iemod-b' _ "$D"
```

| Risultato | Significa |
|---|---|
| il percorso, poi `ok` | cartella di lavoro e rinomina funzionano: vai a B2a |
| percorso con `(deleted)` | è il caso in cui `getcwd()` fallisce: annota e salta a B3 |
| altro errore | copialo intero; salta a B3 |

Poi elimina a mano `.iemod-b` da `bg2ee-b`.

| # | Cosa | Atteso |
|---|---|---|
| B2a | **Backup** attraverso il portale | **può fallire**: il backup va accanto alla cartella del gioco (`bg2ee-b-iemod-backups`), e il portale ha concesso solo la cartella. Annota se riesce, il percorso mostrato e l'errore esatto (`EPERM`, "Permission denied"). Non è un errore di WeiDU |
| B2b | Installa la mod attraverso il portale. Se B2a è fallito salta a B3: senza un backup il wizard non lascia installare | riesce; annota i minuti e confrontali con A5. Se fallisce, copia l'errore di WeiDU o mod_installer |
| B3 | Ricopia `bg2ee-b` pulita. Dai al Flatpak la cartella **che contiene** il gioco, così anche il backup ha posto: `flatpak override --user --filesystem="$HOME/iemod-test/games" $APP`. Scegli la cartella vera, fai il backup, installa | riesce anche se B2a o B2b è fallito |
| B4 | Chiudi e riapri | progetto e mod scaricate ci sono ancora |
| B5 | `flatpak override --user --reset $APP` | permessi come all'inizio |

**Come leggere B:** se B2b riesce in tempi simili ad A5, si può discutere di
togliere "sperimentale". Se fallisce e B3 riesce, la strada è l'override, e
la nota deve dire "necessario", non "non provato". Se fallisce B2a, WeiDU sul
portale resta **non provato**, e una cartella scelta dal dialogo non basta per
installare: il difetto è dove va il backup. Se fallisce anche B3, la Flatpak
non va promossa.

### C. Installer Windows (20 minuti)

| # | Cosa | Atteso |
|---|---|---|
| C1 | `Get-FileHash .\iemod-fetch-gui-windows-x86_64-setup.exe` | uguale a SHA256SUMS |
| C2 | Doppio clic | avviso SmartScreen: **copia il testo esatto**; nessuna richiesta di amministratore |
| C3 | Avvio dal menu Start | la finestra si apre |
| C4 | Installa la mod su una copia di BG2:EE | riepilogo senza errori |
| C5 | `winget validate --manifest <cartella>`, poi `winget install --manifest <cartella>` (artefatto `winget-manifests` della release) | entrambi riescono. Il secondo richiede `winget settings --enable LocalManifestFiles` da amministratore |
| C6 | Disinstalla da "App installate" | restano il progetto e `%LOCALAPPDATA%\iemod-fetch\data` |

**Cosa rimandare indietro:** una riga per ogni prova (numero, esito, minuti) e
il pacchetto del passo 7 della guida. Per la Flatpak `install-plan` è in
`~/.var/app/<id>/data/project/`.

**Cosa questa checklist non prova:** EET completo (giro B della guida, ore),
la ripresa dopo un annullamento, l'aggiornamento da una versione precedente
dell'installer, macOS.

**Da decidere:** provare subito con l'aggiro dei certificati, o aspettare la
build corretta? E su quali macchine?

---

## Altre decisioni del proprietario (2026-12-23)

- **Protezione di `main`:** obbligatorio solo il check `Packages gate`; la
  revisione dei Code Owners **non** va richiesta, perché c'è un solo
  manutentore e GitHub non lascia approvare le proprie PR (ADR-0066,
  emendamento). Il 2026-12-23 `main` non ha ancora protezioni né ruleset:
  l'impostazione è del proprietario.
- **Segnalazione a mod_installer:** la apre il proprietario, con la bozza della
  #150 aggiornata a HEAD 5e7c5ba, dove il difetto c'è ancora (ADR-0053,
  emendamento). Non è stata inviata.

---

## Ordine dei lavori proposto

È una proposta: di deciso ci sono l'ordine M8 (punto 4, ADR-0071) e che i
sorgenti del runtime vanno allegati (punto 2, ADR-0072), non l'ordine fra i
punti.

1. Il cambio di app ID: fatto con la #159.
2. I sorgenti del runtime AppImage allegati alla release, il NOTICE corretto e
   il controllo dei link: fatto.
3. Lo script F5.
4. 53a, 47, resto del 53, 52.
5. Via GTK, dopo A6.

---

## Fonti e limiti

Lette il 2026-12-22.

- Licenze: testi LGPL-3.0 e GPL-3.0 in `packaging/licenses/`, LGPL-2.1 di
  Debian; [FAQ GNU](https://www.gnu.org/licenses/gpl-faq.html)
  (`LGPLStaticVsDynamic`, `SourceAndBinaryOnDifferentSites`, `SourceInCVS`);
  [obblighi Qt](https://www.qt.io/development/open-source-lgpl-obligations);
  [Qt Virtual Keyboard](https://doc.qt.io/qt-6/qtvirtualkeyboard-index.html).
- Dimensioni dei sorgenti: indici di
  [Qt 6.12.0](https://download.qt.io/official_releases/qt/6.12/6.12.0/submodules/),
  [PySide6 6.12.0](https://download.qt.io/official_releases/QtForPython/pyside6/PySide6-6.12.0-src/)
  e dell'archivio Ubuntu 24.04.
- Runner:
  [GitHub, Secure use reference](https://docs.github.com/en/actions/reference/security/secure-use),
  [impostazioni di Actions](https://docs.github.com/en/repositories/managing-your-repositorys-settings-and-features/enabling-features-for-your-repository/managing-github-actions-settings-for-a-repository);
  [GOG User Agreement](https://support.gog.com/hc/en-us/articles/212632089-GOG-User-Agreement).
- Firma: [condizioni SignPath](https://signpath.org/terms) (segnate "draft"),
  [SignPath e GitHub](https://docs.signpath.io/trusted-build-systems/github),
  [Azure Artifact Signing](https://learn.microsoft.com/en-us/azure/artifact-signing/quickstart),
  [Apple](https://developer.apple.com/programs/),
  [forum Microsoft su SmartScreen](https://learn.microsoft.com/en-us/answers/questions/5900208/smartscreen-reputation-reset-following-ev-certific).
- Canali: Flathub
  [requisiti](https://docs.flathub.org/docs/for-app-authors/requirements),
  [verifica](https://docs.flathub.org/docs/for-app-authors/verification),
  [manutenzione](https://docs.flathub.org/docs/for-app-authors/maintenance),
  [convenzioni Flatpak](https://docs.flatpak.org/en/latest/conventions.html),
  [specifica D-Bus](https://dbus.freedesktop.org/doc/dbus-specification.html);
  [winget](https://learn.microsoft.com/en-us/windows/package-manager/package/repository).

**Non verificato:** lo stato attuale di xdg-desktop-portal #1812 (si riporta
quanto scritto in ADR-0064); i requisiti di notarizzazione sulla pagina Apple,
che non ha restituito il testo; le impostazioni del repository sulle PR da
fork, non leggibili da qui. Le stime in ore e giorni sono valutazioni del
lavoro di una persona, non misure.
