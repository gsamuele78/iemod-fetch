# Trying it, and what to send

[In italiano](#provarlo-e-che-cosa-mandare)

iemod-fetch downloads the mods you choose for EET, BG:EE or BG2:EE, puts them in
order, says what conflicts and installs them. **No full EET install has been
confirmed on a real game with it yet**: it is tested on EET's own files and on small
made-up games. That is why your try matters, whether it works or not.

## Before

1. **Work on a copy of each game**, never on the folder your store updates. Copy the
   folder that holds `chitin.key`; with GOG's Linux installer that is the `game` folder
   inside the game's own. Start each game once before you copy it.
2. EET needs *Baldur's Gate: Enhanced Edition* with *Siege of Dragonspear*, and
   *Baldur's Gate II: Enhanced Edition*, both at the same patch. EET v15 asks for 2.7.
3. Room for the copies (for EET, both games), and on the same drive for the mods and a
   backup of each game, which copies only what mods change. *Install* says first
   when it looks too little.
4. Get the wizard from the
   [releases](https://github.com/gsamuele78/iemod-fetch/releases/latest):
   - **Windows**: `iemod-fetch-gui-windows-x86_64-setup.exe`. It is not signed, so
     SmartScreen warns: *More info*, then *Run anyway*.
   - **Linux**: `iemod-fetch-gui-linux-x86_64.AppImage`. Make it executable, then start it:
     `chmod +x iemod-fetch-gui-linux-x86_64.AppImage && ./iemod-fetch-gui-linux-x86_64.AppImage`.
     If it says it cannot be mounted (FUSE), add `--appimage-extract-and-run` at the end.
     Mods in RAR or 7z need `bsdtar` or `unar`: on Debian and Ubuntu,
     `sudo apt install libarchive-tools unar`.
   - **macOS** (Apple silicon): the zip whose name has `gui-macos`, which
     comes some time after the others: if it is not there, try again later. The first time, macOS
     refuses it: System Settings, Privacy & Security, *Open Anyway*.

## The way through

Five pages, with *Next*: the game and its folder, the mods, their order, the download, the
installation. On the first, *Install in* is the language of the mods and *Play the game in* the one
you play in: check both, for the mods' texts go into that one alone. The last page needs two programs: mod_installer is already inside, and
*Download WeiDU...* gets WeiDU, after asking you. **Then press *Back up now*, once for each
game: until you do, *Install* stays off.** *Restore a backup...*, in the *Game* menu, goes back.

## Start small

1. First three to five small mods you already know, on BG2:EE alone: about 15 to 30 minutes. Then EET
   alone. How long EET takes has not been measured yet: allow hours.
2. Start the game. Does it reach the menu? Does a new game start? Are the mods' texts there, in
   your language?
3. Then your own list.

## What to send

1. On the installation page or in the *Game* menu, ***Save diagnostic report...*** makes a zip: your choices,
   the order, what the installer said, how each mod ended. No game or mod files.
2. **Open the zip and look.** Your user name, computer name and folders are replaced,
   but a name inside another folder's name cannot be known. **Anyone can read what you
   attach.** Nothing is sent by itself. In a screenshot, cut the window's title off: it
   shows your project's folder, often with your name in it.
3. [Tell us](https://github.com/gsamuele78/iemod-fetch/issues/new/choose): *Something went
   wrong*, or *I tried it, and it worked*. Drop the zip there. English or Italian. It
   needs a GitHub account, which is free; there is no other way yet.

If it stopped before the installation page there is no zip: *Open the log folder* shows
`iemod-fetch.log`; look at it, then attach it and say so. If it does not start at all,
say which download and which system.

## What happens then

- For *Something went wrong*, a program checks that what is needed is there, and
  answers once with what is missing. Edit the issue to add it: it checks again.
- When the zip is there, it is read, and your list is planned again with today's data,
  to see whether the same order comes out.
- **After that**: we try to make the problem happen ourselves. If it is ours we correct
  it and tell you which version has it; if not, we say so.

iemod-fetch is made with the help of an AI, Claude. The last word is the owner's.

A problem that puts people at risk (a file written outside its folder, a password
shown) is [reported in private](https://github.com/gsamuele78/iemod-fetch/security/advisories/new)
instead.

For a full test on Linux, step by step, in Italian only:
[GUIDA-TEST-REALE.md](GUIDA-TEST-REALE.md).

---

# Provarlo, e che cosa mandare

iemod-fetch scarica le mod che scegli per EET, BG:EE o BG2:EE, le mette in ordine,
dice che cosa è in conflitto e le installa. **Nessuna installazione completa di EET è
ancora confermata su un gioco vero**: è provato sui file di EET e su piccoli giochi
finti. Per questo la tua prova conta, che vada bene o no.

## Prima

1. **Lavora su una copia di ogni gioco**, mai sulla cartella che il negozio aggiorna.
   Copia la cartella che contiene `chitin.key`; con l'installer Linux di GOG è la cartella
   `game` dentro quella del gioco. Avvia ogni gioco una volta prima di copiarlo.
2. A EET servono *Baldur's Gate: Enhanced Edition* con *Siege of Dragonspear* e *Baldur's
   Gate II: Enhanced Edition*, alla stessa patch. EET v15 chiede la 2.7.
3. Spazio per le copie (per EET, tutti e due i giochi) e, sullo stesso disco, per le mod e
   per un backup di ogni gioco, che copia solo ciò che le mod cambiano. *Install*
   lo dice prima, se sembra poco.
4. Scarica la procedura guidata dalle
   [release](https://github.com/gsamuele78/iemod-fetch/releases/latest):
   - **Windows**: `iemod-fetch-gui-windows-x86_64-setup.exe`. Non è firmato, quindi
     SmartScreen avvisa: *Ulteriori informazioni*, poi *Esegui comunque*.
   - **Linux**: `iemod-fetch-gui-linux-x86_64.AppImage`. Rendilo eseguibile e avvialo:
     `chmod +x iemod-fetch-gui-linux-x86_64.AppImage && ./iemod-fetch-gui-linux-x86_64.AppImage`.
     Se dice che non si può montare (FUSE), aggiungi in fondo `--appimage-extract-and-run`.
     Per le mod in RAR o 7z serve `bsdtar` o `unar`: su Debian e Ubuntu,
     `sudo apt install libarchive-tools unar`.
   - **macOS** (Apple silicon): lo zip con `gui-macos` nel nome, che arriva dopo
     gli altri: se non c'è, riprova più tardi. La prima volta macOS lo
     rifiuta: Impostazioni di Sistema, Privacy e sicurezza, *Apri comunque*.

## Il percorso

Cinque pagine, con *Next*: il gioco e la sua cartella, le mod, il loro ordine, lo
scaricamento, l'installazione. Nella prima, *Install in* è la lingua delle mod e *Play the game in*
quella in cui giochi: controllale tutte e due, perché i testi vanno solo in quest'ultima. All'ultima servono due programmi: mod_installer c'è già, e
*Download WeiDU...* scarica WeiDU dopo avertelo chiesto. **Poi premi *Back up now*, una volta
per ogni gioco: finché non lo fai, *Install* resta spento.** *Restore a backup...*, nel menu
*Game*, torna indietro.

## Comincia in piccolo

1. Prima da tre a cinque mod piccole che conosci già, sul solo BG2:EE: circa 15-30 minuti. Poi EET da
   solo. Quanto ci mette EET non è ancora misurato: metti in conto ore.
2. Avvia il gioco. Arriva al menu? Una partita nuova comincia? I testi delle mod ci sono, nella
   tua lingua?
3. Poi la tua lista.

## Che cosa mandare

1. Nella pagina dell'installazione o nel menu *Game*, ***Save diagnostic report...*** crea uno zip: le tue
   scelte, l'ordine, che cosa ha detto l'installazione, com'è finita ogni mod. Nessun file
   del gioco o delle mod.
2. **Apri lo zip e guarda.** Nome utente, nome del computer e cartelle sono sostituiti,
   ma un nome dentro quello di un'altra cartella non si può riconoscere. **Quello che
   alleghi lo può leggere chiunque.** Niente parte da solo. In un'immagine, ritaglia il
   titolo della finestra: mostra la cartella del progetto, spesso con il tuo nome.
3. [Scrivici](https://github.com/gsamuele78/iemod-fetch/issues/new/choose): *Something went
   wrong* se qualcosa non va, *I tried it, and it worked* se va. Trascina lì lo zip. Va
   bene l'italiano. Serve un account GitHub, che è gratuito; per ora non c'è altra strada.

Se si è fermato prima della pagina dell'installazione, lo zip non c'è: *Open the log
folder* mostra `iemod-fetch.log`; guardalo, poi allegalo e scrivilo. Se non parte proprio,
scrivi quale download e quale sistema.

## Che cosa succede dopo

- Per *Something went wrong*, un programma controlla che ci sia il necessario, e
  risponde una volta sola con quello che manca. Aggiungilo modificando la segnalazione: ricontrolla.
- Quando c'è lo zip, viene letto, e la tua lista viene ordinata di nuovo con i dati di
  oggi, per vedere se esce lo stesso ordine.
- **Poi**: proviamo a far accadere il problema anche noi. Se è nostro lo correggiamo e ti
  diciamo in quale versione; se no, te lo diciamo.

iemod-fetch è fatto con l'aiuto di un'IA, Claude. L'ultima parola è del proprietario.

Un problema che mette a rischio le persone (un file scritto fuori dalla sua cartella, una
password visibile) si [segnala in privato](https://github.com/gsamuele78/iemod-fetch/security/advisories/new).

Per una prova completa su Linux, passo per passo: [GUIDA-TEST-REALE.md](GUIDA-TEST-REALE.md).
