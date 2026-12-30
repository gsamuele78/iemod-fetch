# Trying it, and what to send

[In italiano](#provarlo-e-che-cosa-mandare)

iemod-fetch downloads the mods you choose for EET, BG:EE or BG2:EE, puts them in
order, says what conflicts and installs them. **No full EET install has been
confirmed on a real game with it yet**: it is tested on EET's own files and on small
made-up games. That is why your try matters, whether it works or not.

## Before

1. **Work on a copy of each game**, never on the folder your store updates. Copy the
   folder that holds `chitin.key`. Start each game once before you copy it.
2. EET needs *Baldur's Gate: Enhanced Edition* with *Siege of Dragonspear*, and
   *Baldur's Gate II: Enhanced Edition*, both at the same patch. EET v15 asks for 2.7.
3. About 30 GB free for EET.
4. Get the wizard from the
   [releases](https://github.com/gsamuele78/iemod-fetch/releases/latest): the
   installer on Windows, the AppImage on Linux.

## Start small

1. First three to five small mods on BG2:EE alone: about 15 to 30 minutes. Then EET
   alone. How long EET takes has not been measured yet: allow hours.
2. Start the game. Does it reach the menu? Does a new game start?
3. Then your own list.

Say yes when it offers a backup. *Restore a backup...* in the *Game* menu goes back.

## What to send

1. On the installation page, ***Save diagnostic report...*** makes a zip: your choices,
   the order, what the installer said, how each mod ended. No game or mod files.
2. **Open the zip and look.** Your user name, computer name and folders are replaced,
   but a name inside another folder's name cannot be known. **Anyone can read what you
   attach.** Nothing is sent by itself. In a screenshot, cut the window's title off: it
   shows your project's folder, often with your name in it.
3. [Tell us](https://github.com/gsamuele78/iemod-fetch/issues/new/choose): *Something went
   wrong*, or *I tried it, and it worked*. Drop the zip there. English or Italian.

If it stopped before the installation page there is no zip: *Open the log folder* shows
`iemod-fetch.log`; look at it, then attach it and say so. If it does not start at all,
say which download and which system.

## What happens then

- For *Something went wrong*, a program checks that what is needed is there, and
  answers once with what is missing. Edit the issue to add it: it checks again.
- When the zip is there, it is read, and your list is planned again with today's data,
  to see whether the same order comes out.
- **After that**: if the defect is in iemod-fetch and we can make it happen with a test
  of our own, we work on a correction, a second reader checks it, and we tell you which
  version has it. Some changes need the owner's decision first. If the defect is in a mod
  or elsewhere, or we cannot reproduce it, we say so.
- Reports are read, and corrections written and checked, with AI assistants the owner has
  started and authorised. The rules they follow are in
  [SECURITY-MODEL.md](SECURITY-MODEL.md#the-repository-a-players-report-adr-0089).

A problem that puts people at risk (a file written outside its folder, a password
shown) is [reported in private](https://github.com/gsamuele78/iemod-fetch/security/advisories/new)
instead.

---

# Provarlo, e che cosa mandare

iemod-fetch scarica le mod che scegli per EET, BG:EE o BG2:EE, le mette in ordine,
dice che cosa è in conflitto e le installa. **Nessuna installazione completa di EET è
ancora confermata su un gioco vero**: è provato sui file di EET e su piccoli giochi
finti. Per questo la tua prova conta, che vada bene o no.

## Prima

1. **Lavora su una copia di ogni gioco**, mai sulla cartella che il negozio aggiorna.
   Copia la cartella che contiene `chitin.key`. Avvia ogni gioco una volta prima di
   copiarlo.
2. A EET servono *Baldur's Gate: Enhanced Edition* con *Siege of Dragonspear* e *Baldur's
   Gate II: Enhanced Edition*, alla stessa patch. EET v15 chiede la 2.7.
3. Circa 30 GB liberi per EET.
4. Scarica la procedura guidata dalle
   [release](https://github.com/gsamuele78/iemod-fetch/releases/latest): l'installer su
   Windows, l'AppImage su Linux.

## Comincia in piccolo

1. Prima da tre a cinque mod piccole sul solo BG2:EE: circa 15-30 minuti. Poi EET da
   solo. Quanto ci mette EET non è ancora misurato: metti in conto ore.
2. Avvia il gioco. Arriva al menu? Una partita nuova comincia?
3. Poi la tua lista.

Di' di sì quando propone un backup. *Restore a backup...*, nel menu *Game*, torna indietro.

## Che cosa mandare

1. Nella pagina dell'installazione, ***Save diagnostic report...*** crea uno zip: le tue
   scelte, l'ordine, che cosa ha detto l'installazione, com'è finita ogni mod. Nessun file
   del gioco o delle mod.
2. **Apri lo zip e guarda.** Nome utente, nome del computer e cartelle sono sostituiti,
   ma un nome dentro quello di un'altra cartella non si può riconoscere. **Quello che
   alleghi lo può leggere chiunque.** Niente parte da solo. In un'immagine, ritaglia il
   titolo della finestra: mostra la cartella del progetto, spesso con il tuo nome.
3. [Scrivici](https://github.com/gsamuele78/iemod-fetch/issues/new/choose): *Something went
   wrong* se qualcosa non va, *I tried it, and it worked* se va. Trascina lì lo zip. Va
   bene l'italiano.

Se si è fermato prima della pagina dell'installazione, lo zip non c'è: *Open the log
folder* mostra `iemod-fetch.log`; guardalo, poi allegalo e scrivilo. Se non parte proprio,
scrivi quale download e quale sistema.

## Che cosa succede dopo

- Per *Something went wrong*, un programma controlla che ci sia il necessario, e
  risponde una volta sola con quello che manca. Aggiungilo modificando la segnalazione: ricontrolla.
- Quando c'è lo zip, viene letto, e la tua lista viene ordinata di nuovo con i dati di
  oggi, per vedere se esce lo stesso ordine.
- **Poi**: se il difetto è in iemod-fetch e riusciamo a farlo accadere con un test nostro,
  lavoriamo a una correzione, un secondo lettore la controlla e ti diciamo in quale
  versione è. Alcune modifiche richiedono prima la decisione del proprietario. Se il
  difetto è in un mod o altrove, o non lo riproduciamo, lo diciamo.
- Le segnalazioni sono lette, e le correzioni scritte e controllate, con assistenti IA
  avviati e autorizzati dal proprietario. Le regole che seguono sono in
  [SECURITY-MODEL.md](SECURITY-MODEL.md#the-repository-a-players-report-adr-0089).

Un problema che mette a rischio le persone (un file scritto fuori dalla sua cartella, una
password visibile) si [segnala in privato](https://github.com/gsamuele78/iemod-fetch/security/advisories/new).

Per una prova completa su Linux, passo per passo: [GUIDA-TEST-REALE.md](GUIDA-TEST-REALE.md).
