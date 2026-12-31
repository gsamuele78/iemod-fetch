# La prova della 4.6.0 su giochi veri

Per il proprietario. Linux, AppImage, *Baldur's Gate: EE* con *Siege of Dragonspear* e *Baldur's Gate II: EE*
nativi alla 2.7.3, in italiano. Con giochi finti è già passata; **con quelli veri non l'ha ancora fatta nessuno**.
Tre giri, dal più corto al più lungo: se uno va male, fermati lì e manda il rapporto.

## Prima (una volta)

1. **Fai due copie nuove di ogni gioco**, dalla cartella che contiene `chitin.key`: una serve al giro 1, l'altra ai
   giri 2 e 3. Non usare quelle di una prova vecchia. Tieni le cartelle originali come sono.
2. Avvia ogni copia una volta, in italiano, e chiudila.
3. Nella copia controlla che ci siano **tutti e due** i file: `lang/it_IT/dialog.tlk` e `lang/en_US/dialog.tlk`.
4. Spazio: circa 30 GB liberi sullo stesso disco.
5. Scarica l'AppImage della 4.6.0 e avviala dalla cartella in cui vuoi il progetto:

   ```bash
   mkdir -p ~/prova-460/giro1 && cd ~/prova-460/giro1
   chmod +x ~/Scaricati/iemod-fetch-gui-linux-x86_64.AppImage
   ~/Scaricati/iemod-fetch-gui-linux-x86_64.AppImage --project "$PWD"
   ```

   Un progetto nuovo per ogni giro (`giro1`, `giro2`): così il programma non continua quello di prima.

## Giro 1: BG2:EE da solo, poche mod (mezz'ora)

1. Pagina 1: *BG2EE*, la sua copia. *Install in*: italiano. *Play the game in* deve dire
   **Automatic: Italian (it_IT)**. Se dice inglese, fermati: è il primo dato utile.
2. Pagina 2: da tre a cinque mod piccole che conosci, almeno una tradotta in italiano.
3. *Next* fino alla pagina 4, *Download*, poi pagina 5: *Download WeiDU...*, *Back up now*, *Install*.
4. **A metà, chiudi la finestra** e scegli di annullare. Riaprila: deve dire a che punto era. Vai
   alla pagina 5 e premi *Install*. Se dice che serve la copia di sicurezza, è previsto: è stato
   interrotto dentro un componente. Ripristinala e reinstalla.
5. Alla fine:

   | Guarda | Va bene se |
   |---|---|
   | `weidu.conf` nella copia | dice `lang_dir = it_IT` |
   | il gioco | arriva al menu, in italiano; una partita nuova comincia |
   | un oggetto, una magia o un dialogo di una mod | il testo c'è, in italiano |

## Giro 2: EET da solo (ore)

1. Progetto nuovo, le copie pulite di tutti e due i giochi, *EET*, italiano.
2. Scegli solo EET ed EET_end. Se la prima pagina dice "DlcMerger #1 will be needed first", scegli anche
   quello: Siege of Dragonspear è in un archivio da unire prima.
3. Backup di **tutti e due** i giochi, poi *Install*. Segna l'ora di inizio e di fine: quanto dura non si sa ancora.
4. Alla fine avvia il gioco della cartella di **BG2:EE**, che ora è EET:

   | Guarda | Va bene se |
   |---|---|
   | la lingua all'avvio | italiano, senza averla cambiata |
   | una partita nuova di Baldur's Gate 1, a Candlekeep | i dialoghi ci sono e sono in italiano |
   | `weidu.conf` nelle due cartelle | `lang_dir = it_IT` in entrambe |

## Giro 3: la lista già pronta (ore)

Solo se il giro 2 è andato bene. *Game* > *Restore a backup...* per tutti e due i giochi, poi pagina 2,
*Choose a ready preset...*: 79 componenti. Il progetto è lo stesso del giro 2.

- Nella scheda *Conflicts* c'è un errore previsto fra Infinity UI++ e Hidden Gameplay Options: premi
  ***Accept...***, non *Deselect*.
- Dopo lo scaricamento c'è una riga da cambiare a mano in `Mods/stratagems/stratagems.ini`: il programma
  dice quale, prima di installare.
- Il mod in dubbio è HPS Portraits: è un RAR da 772 MB. Senza `unar` o `bsdtar` non si apre:
  `sudo apt install libarchive-tools unar`.
- Facoltativo, è la cosa nuova della #247: a metà, chiudi il programma e riaprilo. La prima pagina non deve più
  bloccarti, e la 5 deve riprendere. Se era dentro un componente chiede la copia di sicurezza, e si ricomincia.
- Su Linux nativo EEex non funziona, e nella lista non c'è: non aggiungerlo.

## Che cosa mandare

*Game* > *Save diagnostic report...* a ogni giro, **anche se è andato bene**. Aprilo prima di allegarlo:
nessun percorso tuo dovrebbe esserci. Se ne vedi uno, è un errore del programma.

Con lo zip, tre righe: quale giro, quanto è durato, che cosa hai visto nel gioco. Se un testo manca o è in
inglese, scrivi quale mod e dove: è la cosa nuova più importante da verificare.
