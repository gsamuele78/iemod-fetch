# Bozza: novità della 4.6.0, per chi gioca

Solo ciò che è in `main` a cc52133. Ogni PR unita dopo aggiunge la sua frase qui.

**Stato**: unite dopo la 4.5.0: #197, #199, #205, #215, #217, #218, #219, #220, #222 e #223 cambiano il programma; #221 è solo dei test; #203 e #216 riguardano le segnalazioni, la
guida e la licenza nel `.pyz`; #204 è una decisione.

## Italiano

**Con la patch 2.7, niente EEex sbagliato.** Se la copia di EEex, StickLuaFunctions o StickMultiKit è
fatta solo per la 2.6, il programma la toglie dalle tue scelte e ti dice quale versione funziona. Puoi
sempre rimetterla: la tua parola resta. Le altre mod non le tocca.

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

**Meno intoppi.** L'archivio di EET si scarica una volta sola, i file per un altro sistema si
provano per ultimi, e non si consiglia più di restare alla 2.6.6 per EEex: dalla 1.1.0 funziona
con la 2.7.

**Segnalare è più facile.** Se qualcosa va storto, o se tutto funziona, c'è un modulo per dirlo,
in italiano o in inglese. La cosa più utile da allegare è lo zip di *Save diagnostic report...*:
aprilo prima, perché chiunque può leggerlo. Se manca qualcosa, una risposta automatica lo dice una
volta sola. La guida per provare e scriverci è docs/TRY-IT.md: ora dice
anche come avviare il programma su ogni sistema e come fare il backup.

*Nessuna installazione completa di EET è ancora confermata su un gioco vero.*

## English

**On patch 2.7, no wrong EEex.** If your copy of EEex, StickLuaFunctions or StickMultiKit is made for
2.6 alone, the program takes it out of your choice and says which release works. You can always put it
back, and it stays. It touches no other mod.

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

**Fewer snags.** EET's archive is downloaded once, files for another system are tried last, and the
advice to stay on 2.6.6 for EEex is gone: from 1.1.0 it works on 2.7.

**Reporting is easier.** Whether something went wrong or all went well, there is a form for it, in
English or Italian. The most useful thing to attach is the zip of *Save diagnostic report...*:
open it first, because anyone can read it. If something is missing, an automatic answer says so,
once. The guide to trying it and writing to us is docs/TRY-IT.md: it now says how
to start the program on each system, and how to make the backup.

*No full EET install has been confirmed on a real game yet.*

## Lasciato fuori apposta

- ADR-0090 (istantanee, installazioni affiancate): è deciso, non è nel programma. Annunciarlo
  farebbe cercare una cosa che non c'è.
- ADR-0097 (scaricare un mod per vederne i componenti), ADR-0098 (la domanda all'avvio) e le altre
  PR: non ancora unite.
