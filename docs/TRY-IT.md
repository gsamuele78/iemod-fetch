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

1. First EET alone, or two or three small mods on one game: 15 to 30 minutes.
2. Start the game. Does it reach the menu? Does a new game start?
3. Then your own list. It can take hours.

Say yes when it offers a backup. *Restore a backup...* in the *Game* menu goes back.

## What to send

1. On the installation page, ***Save diagnostic report...*** makes a zip: your choices,
   the order, what the installer said, how each mod ended. No game or mod files.
2. **Open the zip and look.** Your user name, computer name and folders are replaced,
   but a name inside another folder's name cannot be known. **Anyone can read what you
   attach.** Nothing is sent by itself.
3. [Tell us](https://github.com/gsamuele78/iemod-fetch/issues/new/choose): *Something went
   wrong*, or *I tried it, and it worked*. Drop the zip there. English or Italian.

If it stopped before the installation page there is no zip: *Open the log folder* shows
`iemod-fetch.log`; look at it, then attach it and say so. If it does not start at all,
say which download and which system.

## What happens then

- A program checks that what is needed is there, and answers once with what is
  missing. Edit the issue to add it: it checks again.
- When the zip is there, it is read, and your list is planned again with today's data,
  to see whether the same order comes out.
- **A person does the rest.** Nothing is fixed by itself: a fix is a change with a test
  that failed before it, read by someone, and it comes with a release.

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

1. Prima EET da solo, o due o tre mod piccole su un gioco: da 15 a 30 minuti.
2. Avvia il gioco. Arriva al menu? Una partita nuova comincia?
3. Poi la tua lista. Può richiedere ore.

Di' di sì quando propone un backup. *Restore a backup...*, nel menu *Game*, torna indietro.

## Che cosa mandare

1. Nella pagina dell'installazione, ***Save diagnostic report...*** crea uno zip: le tue
   scelte, l'ordine, che cosa ha detto l'installazione, com'è finita ogni mod. Nessun file
   del gioco o delle mod.
2. **Apri lo zip e guarda.** Nome utente, nome del computer e cartelle sono sostituiti,
   ma un nome dentro quello di un'altra cartella non si può riconoscere. **Quello che
   alleghi lo può leggere chiunque.** Niente parte da solo.
3. [Scrivici](https://github.com/gsamuele78/iemod-fetch/issues/new/choose): *Something went
   wrong* se qualcosa non va, *I tried it, and it worked* se va. Trascina lì lo zip. Va
   bene l'italiano.

Se si è fermato prima della pagina dell'installazione, lo zip non c'è: *Open the log
folder* mostra `iemod-fetch.log`; guardalo, poi allegalo e scrivilo. Se non parte proprio,
scrivi quale download e quale sistema.

## Che cosa succede dopo

- Un programma controlla che ci sia il necessario, e risponde una volta sola con quello
  che manca. Aggiungilo modificando la segnalazione: ricontrolla.
- Quando c'è lo zip, viene letto, e la tua lista viene ordinata di nuovo con i dati di
  oggi, per vedere se esce lo stesso ordine.
- **Il resto lo fa una persona.** Niente si corregge da solo: una correzione è una
  modifica con un test che prima falliva, letta da qualcuno, e arriva con una release.

Un problema che mette a rischio le persone (un file scritto fuori dalla sua cartella, una
password visibile) si [segnala in privato](https://github.com/gsamuele78/iemod-fetch/security/advisories/new).

Per una prova completa su Linux, passo per passo: [GUIDA-TEST-REALE.md](GUIDA-TEST-REALE.md).
