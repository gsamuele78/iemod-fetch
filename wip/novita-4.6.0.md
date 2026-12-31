# Bozza: novità della 4.6.0, per chi gioca

Scritto per il contenuto chiuso della 4.6.0. `main` è a 55c5a34; le frasi di PR non ancora unite hanno il
numero in un commento `<!-- #N -->` subito prima: se una PR resta fuori, si toglie la sua frase, in italiano e in inglese.

**Stato**: unite dopo la 4.5.0: #197, #199, #205, #215, #217, #218, #219, #220, #222, #223, #224, #226, #228, #229, #231, #233, #234, #237, #238, #240, #241, #242, #244, #245, #246, #248, #252, #235, #257, #247, #249 e #250 cambiano il programma; #221, #225, #230, #232, #239, #243, #251 e #258 sono solo prove e documenti; #227 è un controllo
sugli indirizzi di Dropbox, che chi gioca non vede; #203 e #216 riguardano le segnalazioni, la
guida e la licenza nel `.pyz`; #204 è una decisione.

## Italiano

<!-- #253 -->
**Giochi in una lingua diversa dall'inglese? Leggi prima questo.** Fino alla 4.5.0 la procedura
guidata installava sempre nei testi inglesi del gioco, qualunque lingua avessi scelto. Se giochi in
italiano, i testi delle mod mancano, e in EET anche quelli di Baldur's Gate 1. Ora
installa nella lingua in cui giochi: nella prima pagina, *Play the game in* è quella del gioco e *Install in*
quella delle mod. **Un gioco già installato non si
corregge da solo**:

1. Controlla: nella cartella del gioco apri `weidu.conf`. Se c'è `lang_dir = en_US` e non giochi in
   inglese, ti riguarda.
2. Con la versione nuova, *Game* > *Restore a backup...*: scegli la copia fatta prima delle mod. Per EET,
   tutti e due i giochi.
3. Nella prima pagina controlla *Play the game in*, vai avanti e installa di nuovo. Le mod scelte e quelle
   già scaricate restano.

Se non vuoi reinstallare, puoi giocare in inglese: i testi delle mod sono lì, nella lingua che avevi scelto.

Un'installazione lasciata a metà da una versione vecchia riprende negli stessi testi inglesi, e il
programma te lo dice: per averla nella tua lingua segui gli stessi passi. Con i salvataggi già fatti non abbiamo provato: tienine una copia. Se
giochi in inglese, o hai installato con gli script della riga di comando nella tua lingua, non devi fare nulla.

**Versione nuova, progetto vecchio: te lo chiede.** La prima volta che apri con una versione nuova un
progetto in cui avevi già scelto delle mod, il programma dice che cosa c'è e ti chiede se
continuare, ricominciare con le stesse cartelle dei giochi o ricominciare con altre. Non cancella nulla: ciò che
toglie va in una cartella del progetto. Se un gioco ha già delle mod, ti dice di ripristinare prima la copia
di sicurezza, con il pulsante per farlo.

**Con la patch 2.7, niente EEex sbagliato.** Se la copia di EEex, StickLuaFunctions o StickMultiKit è
fatta solo per la 2.6, il programma la toglie dalle tue scelte e ti dice quale versione funziona. Puoi
sempre rimetterla: la tua parola resta. Le altre mod non le tocca.

**Un'installazione di EET interrotta riprende anche dopo aver chiuso il programma.** Prima, riaperto, non
ti lasciava più passare dalla prima pagina. Ora ti dice a che punto era: vai avanti fino alla pagina
dell'installazione e premi *Install*. Se il programma o il computer si sono spenti nel mezzo di un componente,
non si può riprendere: serve la copia di sicurezza, e te lo dice. Se l'installazione sta ancora andando
avanti da sola, la pagina lo dice e aspetta. *Save diagnostic report...* ora è anche nel
menu *Game*.

**Una lista già pronta, da cui partire.** Nella pagina delle mod, *Choose a ready preset...* propone una
scelta già fatta. Per ora ce n'è una: 79 componenti per EET, con tutti e due i giochi alla patch 2.7.3
nella versione nativa per Linux. **Nessuno l'ha mai installata per intero in un gioco vero**: è stata
controllata, e 24 componenti sono stati installati in un gioco finto. Il programma lo dice e
chiede conferma. Fai prima il backup di tutti e due i giochi.

**Una scelta non sparisce più in silenzio.** Se una lista di mod oggi non ha un componente che avevi scelto,
resta salvato e il programma te lo dice, finché non decidi di toglierlo.

<!-- #255: solo la frase sui pulsanti -->
**Conflitti più chiari.** Prima, 85 regole che riguardano più mod insieme venivano ignorate: ora si leggono, quindi puoi vedere più
conflitti di prima. *Resolve for this component* dice perché, quando non può fare niente. Tutti i pulsanti
restano in vista anche su uno schermo piccolo.

**Mod che non vanno d'accordo.** Le coppie che lcc-docs segnala ora si vedono come avviso. È solo un
consiglio: non viene tolto niente.

**Due mod di ritratti per lo stesso personaggio: scegli tu.** Non è più un errore da correggere per
forza: dice *choose one*, e il programma non ne toglie nessuna da solo. Se le tieni tutte e due, la
seconda sostituisce solo i file che scrive anche lei: gli altri restano della prima. Se è una delle due
mod a vietare l'altra, resta un errore.

**Molte mod grigie ora si possono scegliere.** Prima, di tante mod non si conoscevano i componenti finché
non erano scaricate, e non si potevano scegliere: per EET erano 435, ne restano circa 160. I nomi vengono
dalle liste di BWS-NG o di krion64, che possono essere più vecchie della mod: quando la mod è scaricata
il programma li ricontrolla. Se un numero ora indica un'altra cosa, toglie la spunta e te lo dice; se il
componente ha cambiato numero, te lo propone; se non può saperlo e i due nomi non si somigliano per
niente, lascia la spunta e ti dice di controllare, con il nome della mod. Non tutti i cambi si possono riconoscere.

**Una mod sconosciuta si può scaricare per guardarla.** Se nessuna lista conosce i suoi componenti,
selezionala: *Download it to see its components* scarica solo quella e te li mostra. Ciò che non
spunti non viene installato.

**Più mod si scaricano da sole.** Il programma ora prende anche le mod pubblicate su gitlab.com,
senza bisogno di un account: sette mod che prima non avevano un download adesso ce l'hanno. Se
GitLab chiede di aspettare, quella mod si riprova più tardi e le altre vanno avanti.

**La lista ufficiale di EET, accanto alle tue mod.** In un progetto EET ogni mod dice se è nella
lista di K4thos e da quale versione; se la tua copia è più vecchia, te lo dice. È solo un
consiglio: una mod che non c'è non è per forza incompatibile, e la lista è più vecchia di EET v15.

**Mod mai viste, al posto giusto.** In un progetto EET, una mod che nessuna lista sa dove mettere non
finisce più prima del cuore di EET. E se il piano la sposta, resta segnata come da controllare a
mano, con il motivo.

**La pagina dell'ordine resta dove sei.** Spostando una mod dopo aver fatto scorrere la lista, non
torni più ogni volta alla riga scelta.

**Quattro correzioni nate dalla prima prova vera.** Un mod con gruppi di opzioni si può di nuovo
togliere dalla sua casella; "EET needs EET_end" ha un pulsante che funziona; su Linux la cartella del
registro e le pagine dei mod si aprono davvero; nella scheda dei conflitti i pulsanti non finiscono
più fuori dalla vista, e c'è *Deselect all*. E mentre la lista dei mod si carica, una barra si muove.

**La finestra sta nello schermo.** Si può rimpicciolire, e si riapre dove l'avevi lasciata. *Back* e
*Next* restano sempre in vista, i messaggi lunghi scorrono e nessuna finestra è più grande dello
schermo. La rotella del mouse non cambia più una scelta per sbaglio.

**Si capisce che cosa ha fatto l'installazione.** Un file dice quando è partito e finito ogni
componente e, se si ferma, dove e perché, quando si sa: il motivo non si perde più per colpa della
traduzione di un'altra mod. Un altro spiega perché le mod sono in
quell'ordine. Tutti e due sono nel rapporto diagnostico.

**Il piano dice prima che cosa WeiDU salterà.** In certi gruppi di opzioni WeiDU rifiuta quella scelta
se la prima del gruppo non può andare: succedeva con 15 componenti di Sword Coast Stratagems. Ora lo
sai prima di installare, con il motivo.

**Alla fine dice che cosa manca.** Se una mod non è entrata, la pagina non scrive più "Installed": nomina
il componente, l'errore di WeiDU, la causa probabile e che cosa fare.

**L'ordine si ricontrolla dopo il download.** Quando le mod sono arrivate, il programma rilegge le loro regole
e rifà l'ordine, se serve. Un errore fra due mod non resta più nascosto dietro un avviso, e se sono più d'uno si vedono tutti.

**Meno intoppi.** <!-- #256 -->La pagina dello scaricamento dice che cosa manca prima di andare avanti. Un archivio 7z o RAR troppo
grande viene fermato mentre si apre. La pagina dell'installazione non si ferma più mentre legge le copie di sicurezza. L'archivio di EET si scarica una volta sola, i file per un altro sistema si
provano per ultimi, e non si consiglia più di restare alla 2.6.6 per EEex: dalla 1.1.0 funziona
con la 2.7.

<!-- #254 -->
**Il rapporto non dice dove tieni i giochi.** Nello zip di *Save diagnostic report...* ora ogni cartella è
nascosta: prima quella delle copie di sicurezza diceva dov'era il gioco. Aprilo comunque prima di allegarlo.

**Segnalare è più facile.** Se qualcosa va storto, o se tutto funziona, c'è un modulo per dirlo,
in italiano o in inglese. La cosa più utile da allegare è lo zip di *Save diagnostic report...*:
aprilo prima, perché chiunque può leggerlo. Se manca qualcosa, una risposta automatica lo dice una
volta sola. La guida per provare e scriverci è docs/TRY-IT.md: ora dice
anche come avviare il programma su ogni sistema e come fare il backup.

*Nessuna installazione completa di EET è ancora confermata su un gioco vero.*

## English

<!-- #253 -->
**Do you play in a language other than English? Read this first.** Up to 4.5.0 the wizard always
installed into the game's English texts, whatever language you had chosen. If you play in another
one, the mods' texts are missing, and in EET those of Baldur's Gate 1 too. It now installs
in the language you play in: on the first page, *Play the game in* is the game's and *Install in* the
mods'. **A game already installed is not
mended by itself**:

1. Check: open `weidu.conf` in the game's folder. If it says `lang_dir = en_US` and you do not play in
   English, this is about you.
2. With the new version, *Game* > *Restore a backup...*: choose the one made before any mod. For EET,
   both games.
3. On the first page check *Play the game in*, go on, and install again. The mods you chose and those
   already downloaded stay.

If you would rather not install again, play in English: the mods' texts are there, in the language you had
chosen.

An install an older version left half-way goes on in the same English texts, and the program says so: to have it in
your language, take the same steps. We have not tried it with saves already made: keep a copy of them. If
you play in English, or installed with the command line's scripts in your language, there is nothing to do.

**New version, old project: it asks.** The first time a new version opens a project in which you
had chosen mods, it says what is there and asks whether to go on, to begin again with the same
game folders, or with others. Nothing is deleted: what is taken away goes into a folder of the
project. If a game already has mods, it tells you to restore its backup first, with the button for it.

**On patch 2.7, no wrong EEex.** If your copy of EEex, StickLuaFunctions or StickMultiKit is made for
2.6 alone, the program takes it out of your choice and says which release works. You can always put it
back, and it stays. It touches no other mod.

**A stopped EET install goes on even after the program was closed.** Before, once opened again, it did not
let you past the first page. Now it says how far it went: go on to the installation page and press
*Install*. If the program or the computer stopped in the middle of a component, it cannot be resumed: the
backup is needed, and it says so. If the installation is still going on by itself, the page says so and
waits. *Save diagnostic report...* is in the *Game* menu too.

**A ready list to start from.** On the mods page, *Choose a ready preset...* offers a choice already
made. There is one for now: 79 components for EET, with both games at patch 2.7.3 in their native Linux
version. **Nobody has ever installed all of it in a real game**: it was checked, and 24 components were
installed in a made-up one. The program says so and asks you first. Back up both games before.

**A choice no longer disappears in silence.** If today's list of mods lacks a component you had chosen, it
stays saved and the program tells you, until you decide to remove it.

<!-- #255: solo la frase sui pulsanti -->
**Clearer conflicts.** 85 rules about several mods at once were ignored: they are read now, so you may see more
conflicts than before. *Resolve for this component* says why when it can do nothing. Every button stays in sight
on a small screen too.

**Mods that do not get along.** The pairs lcc-docs names are now shown as a warning. It is only advice:
nothing is removed.

**Two portrait mods for one character: you choose.** It is no longer an error to be fixed by force: it
says *choose one*, and the program takes neither out by itself. If you keep both, the second replaces
only the files it writes too: the others stay the first's. If one of the two mods forbids the other, it
stays an error.

**Many greyed-out mods can now be chosen.** The components of many mods were not known until they were
downloaded, so they could not be chosen: 435 for EET, and about 160 are left. The names come from
BWS-NG's or krion64's lists, which can be older than the mod: once it is downloaded, the program checks them
again. If a number now means something else, it is unticked and you are told; if the component has
another number, that one is offered; if it cannot tell and the two names have nothing alike, it stays
ticked and you are told to check it, by the mod's name. Not every change can be recognised.

**An unknown mod can be downloaded to look at it.** If no list knows its components, select it:
*Download it to see its components* downloads that one alone and shows them. What you do not tick is not
installed.

**More mods download by themselves.** Mods published on gitlab.com are now fetched too, with no
account: seven mods that had no download now have one. If GitLab asks to wait, that mod is left to
be tried again later and the others go on.

**The official EET list, beside your mods.** In an EET project each mod says whether it is in
K4thos's list and from which version; if your copy is older, it tells you. It is only advice: a mod
that is not there is not always incompatible, and the list is older than EET v15.

**Mods nobody knows, in the right place.** In an EET project, a mod that no list places no longer lands
before EET's core. And if the plan moves it, it is still marked to be checked by hand, with the reason.

**The order page stays where you are.** When you move a mod after scrolling the list, you are no
longer taken back to the selected row each time.

**Four fixes from the first real trial.** A mod with groups of options can be unticked by its box
again; "EET needs EET_end" has a button that works; on Linux the log folder and the mods' pages do
open; in the Conflicts tab the buttons no longer end up out of sight, and there is *Deselect all*. And
while the mod list loads, a bar moves.

**The window fits the screen.** It can be made small, and opens again where you left it. *Back* and
*Next* are always in sight, long messages scroll, and no window is larger than the screen. The mouse
wheel no longer changes a choice by mistake.

**You can see what the install did.** A file says when each component began and ended and, if it stops,
where, and why when that is known: the reason is no longer lost to another mod's translation. Another explains why the mods are in that order. Both are in the
diagnostic report.

**The plan says beforehand what WeiDU would skip.** In some groups of options WeiDU refuses the one you
chose when the group's first cannot go in: it happened with 15 components of Sword Coast Stratagems.
Now you know before installing, and why.

**At the end it says what is missing.** If a mod did not go in, the page no longer says "Installed": it
names the component, WeiDU's error, the likely cause and what to do.

**The order is checked again after the download.** Once the mods are here, the program reads their own rules
and makes the order again if it has to. An error between two mods no longer hides behind a warning, and if there are several you see them all.

**Fewer snags.** <!-- #256 -->The download page says what is missing before you can go on. A 7z or RAR archive that is too large is
stopped while it unpacks. The installation page no longer freezes while it reads the backups. EET's archive is downloaded once, files for another system are tried last, and the
advice to stay on 2.6.6 for EEex is gone: from 1.1.0 it works on 2.7.

<!-- #254 -->
**The report does not tell where your games are.** Every folder is hidden now in the zip of *Save diagnostic
report...*: the backups' one told where the game was. Do open it before you attach it.

**Reporting is easier.** Whether something went wrong or all went well, there is a form for it, in
English or Italian. The most useful thing to attach is the zip of *Save diagnostic report...*:
open it first, because anyone can read it. If something is missing, an automatic answer says so,
once. The guide to trying it and writing to us is docs/TRY-IT.md: it now says how
to start the program on each system, and how to make the backup.

*No full EET install has been confirmed on a real game yet.*

## Lasciato fuori apposta

- ADR-0090 (istantanee, installazioni affiancate): è deciso, non è nel programma. Annunciarlo
  farebbe cercare una cosa che non c'è.
