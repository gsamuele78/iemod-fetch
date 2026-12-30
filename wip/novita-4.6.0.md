# Bozza: novità della 4.6.0, per chi gioca

Solo ciò che è in `main` a e40e9e8. Ogni PR unita dopo aggiunge la sua frase qui.

**Stato**: unite dopo la 4.5.0: #197 cambia il programma; #203 e #216 riguardano le segnalazioni, la
guida e la licenza nel `.pyz`; #204 è una decisione.

## Italiano

**Più mod si scaricano da sole.** Il programma ora prende anche le mod pubblicate su gitlab.com,
senza bisogno di un account: sette mod che prima non avevano un download adesso ce l'hanno. Se
GitLab chiede di aspettare, quella mod si riprova più tardi e le altre vanno avanti.

**Segnalare è più facile.** Se qualcosa va storto, o se tutto funziona, c'è un modulo per dirlo,
in italiano o in inglese. La cosa più utile da allegare è lo zip di *Save diagnostic report...*:
aprilo prima, perché chiunque può leggerlo. Se manca qualcosa, una risposta automatica lo dice una
volta sola. La guida per provare e scriverci è docs/TRY-IT.md: ora dice
anche come avviare il programma su ogni sistema e come fare il backup.

*Nessuna installazione completa di EET è ancora confermata su un gioco vero.*

## English

**More mods download by themselves.** Mods published on gitlab.com are now fetched too, with no
account: seven mods that had no download now have one. If GitLab asks to wait, that mod is left to
be tried again later and the others go on.

**Reporting is easier.** Whether something went wrong or all went well, there is a form for it, in
English or Italian. The most useful thing to attach is the zip of *Save diagnostic report...*:
open it first, because anyone can read it. If something is missing, an automatic answer says so,
once. The guide to trying it and writing to us is docs/TRY-IT.md: it now says how
to start the program on each system, and how to make the backup.

*No full EET install has been confirmed on a real game yet.*

## Lasciato fuori apposta

- ADR-0090 (istantanee, installazioni affiancate): è deciso, non è nel programma. Annunciarlo
  farebbe cercare una cosa che non c'è.
- ADR-0093 (deselezione per la 2.7) e le altre PR: non ancora unite.
