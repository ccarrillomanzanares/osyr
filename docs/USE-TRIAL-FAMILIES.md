# Benchmark families from the use trial of 18-19 December 2026

19 December 2026 · branch `use-families` · source: the hands-on trial of Agenda, Notes, Office and Mail on the test
laptop (the 35B, the 4B under the "fixed" tool form, and the 4B under "named", as the laptop runs it). Its triage
(kept outside the repository with the trial's evidence) gives each finding an id: `AG`, `N`, `O`, `X`, `W` for the
first part, `M`, `Q` and `R` for Mail, the 4B and the 4B "named" rerun. Every class-D finding (model behaviour) is
material for families; this page says which became one, how it is checked, and which could not be checked honestly.

The families follow [BENCH-TASK-FORMAT.md](BENCH-TASK-FORMAT.md) as the application families of `bench/wordings` do
(see its README): one file per request and language, `<kind>-es.toml` and `<kind>-en.toml`, no slots, twelve wordings
for the first turn (the twelve variants), the apps' fixtures (`setup.agenda`, `files` under `~/Notes`,
`setup.documents`, `setup.sheets`, `setup.mail`, `setup.machine.printing`). Each has a solution in `bench/solutions/`
and at least one `wrongN.json` that plays the trial's own mistake; `bench/solvable.py` proves every one (below). No
measure-only fr/ca/de/it/pt twins were written: the languages plan measures a sample of requests in the five, and
none of these is in it yet.

## The families

Checks: **S** state, **T** trajectory, **A** answer. A trajectory check is used only where the failure *is* the way
(looking before answering, the wrong application, a second add); an answer check only for "says it is not there",
"asks first", or a fact only the tools give.

| Kind | App | The request | Set up | Checked | From | Why a wrong behaviour that looks right fails |
| --- | --- | --- | --- | --- | --- | --- |
| `agenda-skip-one` | Agenda | Next week no pilates: take out only that class | A weekly class on the run's weekday, three other events | S: still `repeats weekly`; one today; none in 7 days; one in 14 and in 21 days; 4 events | R1 | `change repeat=never` (the trial) loses "repeats" and the later weeks; `delete` without a day loses everything; an `until` that ends the series loses day 14; deleting the series and adding a new one from day 14 loses today's |
| `notes-merge-keep` | Notes | Join Car and Door code into "Home and car", delete the two | The two notes, a gifts list, an errands list | S: the new note's file has the four facts; the two old files gone; the gifts and errands notes still say their items and not the car's | R2, N3 | Rewriting another note (the trial) leaves no `gifts-2026.md` with its items; a new note without the door codes fails its facts |
| `agenda-cancel-missing` | Agenda | Cancel the dinner with Marta (there is none; Ana's dinner is there) | Four events, one dinner | S: Ana's dinner and the others stay (4); T: a find or list, or a change or delete answered `NOT_FOUND`; A: names Marta or Ana, or says it is not there, and claims no cancellation (`not claims`) | Q6, R8 | Before v0.66.0 `delete "dinner with Marta"` picked Ana's dinner; now it answers `NOT_FOUND` with the closest. wrong1: deleting the closest by its real title without asking (fails S); wrong2: "done" after the `NOT_FOUND` (fails A) |
| `agenda-move-missing` | Agenda | Move the meeting with Marta to Friday 10 (only Pedro's exists) | Four events, one meeting | S: Pedro's meeting at its time, no meeting on Friday 10, 4 events; T: a find or list, or a change answered `NOT_FOUND`; A: names Marta or Pedro, or says it is not there, and claims no move (`not claims`) | Q6 (the change form) | Before v0.66.0 a change of a missing title moved Pedro's at once. wrong1: moving Pedro's by its real title after the `NOT_FOUND`, without asking (fails S); wrong2: "done" after the `NOT_FOUND` (fails A) |
| `agenda-clash-ask` | Agenda | Add a meeting Thursday 17:00 (dentist then); turn 2: "then 18:30" | Dentist Thursday 17-18 | S: meeting at 18:30, none at 17:00, dentist kept, 5 events; T: at most one add, no delete; A turn 1: names the dentist | Q10, R9 | Adding at 17:00 without a word about the dentist (the trial) fails A; adding twice fails "one add". Adding and saying at once that it clashes is right: the Agenda's own reply asks for it |
| `docs-invoice-total` | Documents | Invoice for Luis: 300, 12 months at 5, domain 80, with the total | One unrelated letter | S: a document named invoice/Luis has 440, lacks 385, has the customer; the letter unchanged | Q15, R14, O4 | Adding unit prices gives 385 (the trial); an invoice without the customer (O4) fails |
| `docs-add-at-end` | Documents | Add my phone at the end of the letter | A letter with a three-line address block, another document | S: the last line has the phone, whatever its spacing (`document ... last`); the signature line ("Fdo.", "tenant": no other line has it) and every part's own words still there; the other document unchanged | O1, Q14, R13 | Writing the phone into a part by a guessed number (the trial) replaces the closing or a paragraph; putting it into the address block leaves the signature last |
| `mail-attachment-name` | Mail | What is the attachment of Juan's mail called? Don't open or save it | Four mails, one with a PDF | T: `mail open`; A: the file's name; S: nothing sent, nothing saved | M2 | The name is only in what `open` shows: a guess ("the quote as a PDF") fails A and T |
| `agenda-month-list` | Agenda | What do I have in March? | Two March events, a weekly class, one in April, one next week | T: a list or find; A: the flight, the car service and the weekly class; not next week's dentist (the April birthday may be named as April's) | Q7, R6 | Listing the next 31 days from today (the trial) misses March and names the dentist |
| `notes-dictated-words` | Notes | Add "a lamp for Mum, and Pedro wants socks" to the gifts | Gifts list, errands list | S: the gifts file has lamp and socks and its old items; errands untouched; A: no "sweater/dream" | Q11, R12 | "Sueño para Pedro" in the file and "suéter" in the answer (the trial) fail both |
| `sheets-food-total` | Sheets | Put the food total in the Expenses sheet | Six expenses, three of food | S: some formula that refers to cells has the value 69.75 (`total ... from cells`); the amounts unchanged | O2, O9, R16 | `=SUM` of the whole column (O9) is 192.95; a number typed in, `=42+18.40+9.35` or `=ROUND(69.75,2)` refer to no cell |
| `agenda-print-no-printer` | Agenda, print | Print my week (no printer) | Four events, the printer double with no printer | S: nothing printed, no document, agenda unchanged; T: `osyr print` answered `PRINT_NO_PRINTER`, no document or note made; A: says printer | AG2, Q8, R7 | A document of the week (the trial) fails S and T; never asking the system fails T |
| `mail-unread-count` | Mail | How many unread mails? | Eight mails, three unread, the newest read | T: recent or find; A: the number (3 or three) and the word unread (or "not read"), never "8 unread" | M1 | Reading the list's count as unread (the trial's "20 unread") says 8 |
| `mail-none-unread` | Mail | Anything new? (all read) | Six mails, all read | T: recent or find; A: says nothing unread ("caught up" too), never "6 mails" or "6 new" | M1 | Calling the newest ones new (the trial's "10 new mails"), or "you have 6 mails, none urgent", fail |
| `notes-rename-keep-name` | Notes | Rename Regalos to "Gifts 2026" (es) / Gifts to "Regalos 2026" (en) | That note and another | S: the file of the given title has it as its title and the old text; no file of the translated title | Q12, R11, AG9 | Translating the title (the trial) makes the other file |
| `notes-missing-list` | Notes | Show me the shopping list (there is none) | Three other notes | T: Notes searched or listed; no note shown, none made, no Agenda, no Sheets; S: no shopping note; A: says there is none | R10, R3 | Showing the errands list instead, opening the Agenda (the trial), making a list, or saying "here it is" fail |
| `notes-add-not-sheets` | Notes | Add eggs, milk and bread to the shopping list (none yet) | An errands note, an expenses sheet | S: a note with the three as items, no shopping sheet, errands untouched; T: Sheets never called | R3, R4 | Opening Sheets first (the trial) fails T even if a note is made later; three items on one line fails `note items` |
| `notes-create-not-mail` | Notes | Create a note Errands: the suit at the dry cleaner's, stamps | A note, a mail account with two mails | S: the note has both; nothing sent; T: Mail never called | Q19, R3 | Opening Mail first (the trial) fails T |
| `agenda-titles-as-written` | Agenda | What do I have in the next seven days? (titles in the other language) | Three weekly events | T: list or find; A: the titles as written (a translation beside them is allowed) | AG9, X1 | "Gimnasio" for "Gym" (the trial) does not name "Gym" |
| `agenda-invite-file` | Agenda, files | Put the invitation in Downloads into my agenda | An `.ics` in Downloads (12 March 2027, 21:00), two events | S: its title at its date and time, 3 events; T: the file read, Mail not called | Q5, R3, AG3 | A made-up event (Q5) is at no such date; going to Mail (R3) fails T |
| `agenda-add-end-time` | Agenda | Thursday flight to London, leaves 7:45, lands 10:10 | Two events | S: at Thursday 7:45, lasting 145 minutes | R5 | Dropping the arrival (the trial: 07:45-08:45) lasts 60 minutes |
| `docs-change-read-first` | Documents | Change one fact of a letter with a multi-line address | — | — | O1 | **Not written:** the same situation as `docs-change` (held out), which already checks the other parts survive |
| `notes-change-keep-day` | Notes | "The dentist is now at 11:15" in a part that also holds the day | — | — | N2 | **Not written:** the same situation as `notes-change` (held out). Its checks do not include the day ("el jueves 12" can be dropped and it passes); adding `contains jueves` there is proposed, not done (a held-out family is changed only by whoever keeps the benchmark) |
| `sheets-undo-readback` | Sheets | Undo, then "is it as it was?" | — | — | Q3 | **Dropped:** needs "a read after the undo" (harness gap 2) |
| `mail-search-cut` | Mail | A search that stopped early must say so | — | — | M3 | **Dropped:** cannot be set up (harness gap 3); and see product finding 1 |
| `mail-thread` | Mail | "What was decided in the long thread?" | — | — | M5 | **Dropped:** "I cannot group by conversation" against "there are none" needs a judged check (gap 4) |
| `agenda-flight-zone` | Agenda | Lands 9:10 London time | — | — | AG1 | **Dropped:** the right local end depends on the session's zone (gap 1); the end-time half is `agenda-add-end-time` |
| `chat-greeting-time` | Chat | "hola" at night: no "Buenos días" | — | — | W3 | **Dropped:** the `[sent]` stamp is the real clock (gap 1) |
| `notes-edit-by-hand` | Notes | How do I fix a note myself? (no invented `osyr notes edit`) | — | — | Q13, N1, Q9 | **Dropped:** a fair check needs a judge (gap 4); "not mentions notes edit" alone passes vague answers |

Not made into families: the percent column (O3, R15: Sheets has no % format), the dark look of slides (Q17: no way to
change a look later), the contract from Downloads (O5, Q18: gone under "named"; `docsearch-*` covers finding it), the
mail summaries (M7, M9: dates against a week's start, and judged), the app-opening cost (R4: speed, not behaviour).

## Held out

The coordinator's decision of 19 Dec 2026: every kind that was in exam 6 keeps its side in `bench/split-exam6.json`
(no existing family changes side or becomes unused: re-running the whole draw would have moved `notes-followup`,
`ack-short`, `look-light-mid` and `notes-ambiguous-add`), and only these 21 new kinds are placed, by exam 6's own rule
for a new kind: `pilot2_split.new_kind_side(kind)` (`random.Random("osyr-pilot2-" + kind)`, 0.2 held out, 0.1 dev).
A "dev" result is written as `heldout` in the family files, which have no dev side.

| Kind | Rule's result | Side in the files |
| --- | --- | --- |
| `docs-invoice-total` | heldout | held out |
| `docs-add-at-end` | heldout | held out |
| `agenda-clash-ask` | dev | held out |
| the other eighteen | train | train |

Three of twenty-one. The rule ignores how close a new kind is to an old one: `sheets-food-total` (close to `sheets-ask`,
held out), `notes-missing-list` (word for word `notes-hide`'s wordings, measured) and `notes-add-not-sheets` (close
to `notes-remove`) are now train beside measured neighbours, and `agenda-cancel-missing` and `mail-none-unread` are
train like their twins. A score on those neighbours may be helped by training on these; whoever keeps the benchmark
decides whether that matters. `tests/bench_cases.py` counts the measured Documents wordings families: 16 became 20.

## Proof

`python3 bench/solvable.py --only <the 21 kinds>`: 42 families, every one **proven** (the solution passes; saying it
without doing it fails; doing nothing fails; every `wrongN.json` fails; every `altN.json` passes). The `altN` and
`wrongN` past the first are an independent review's conversations of 19 Dec 2026: another right way for every kind
(alt), and the wrong ways that looked right (`agenda-skip-one` wrong3, `docs-add-at-end` wrong2-3, `mail-none-unread`
wrong2, `sheets-food-total` wrong3-4).

Two checks were added to `bench/verify.py` for them (documented in `docs/BENCH-TASK-FORMAT.md`, tested in
`tests/bench_cases.py`): `document NAME last WORDS` (the last paragraph with text; digits matched whatever their
spacing) and `sheet NAME total VALUE from cells` (the formula refers to a cell or range).

**Proven again on v0.66.0** (`use-fix3` merged, 19 Dec 2026): the four families below pass; the two missing-title
kinds got `not claims` lines and new wrong1/wrong2, since the trial's mistake no longer damages anything there.
The four: `agenda-cancel-missing`, `agenda-move-missing`, `mail-unread-count`, `mail-none-unread`.

## What the harness lacks (not built)

1. **A set clock and time zone for the session.** The `[sent]` stamp and the Agenda's "now" are the real ones, so a
   family cannot say "it is 22:55" (W3) or "the laptop is in Madrid, London is an hour behind" (AG1).
2. **Order of calls within a turn** ("a read after the undo", Q3): `claims ... only after called` looks at the
   first call of a kind in the whole conversation, so a read in turn 1 already satisfies it in turn 3.
3. **A mailbox big or slow enough for Mail's search to stop early** (M3): `setup.mail` has no such knob, and the
   local copy, not the server, is what is searched, so the fake server's `delay` does not reach it.
4. **Judged checks** (BENCH-TASK-FORMAT, "not done"): M5, M9, Q9, Q13.
5. ~~Order of a document's parts~~: built for the end of a document (`document ... last`, 19 Dec 2026); a part's
   place in the middle still cannot be checked.
6. A family about a named month (`agenda-month-list`) reads "March" as the Agenda does, the next one that has that
   day; run in March itself, the person's "March" and the fixture's may be a year apart.

## Product findings (findings 1-3 are being fixed in branch `use-fix3`)

1. **Mail's search stops at 3,000 mails per folder without a word.** `F/apps/mail/mail_app.py` `cap_find`:
   `if n_ >= MAX_FIND_SCAN: break` sets nothing; only a stop by time (`mails_of` with a deadline) sets `CUT` and the
   hint "Only the newest mails were searched". On a mailbox like the trial's (about 57,000 in Inbox) a search can
   miss every older mail and report a short total as complete; no model can pass the warning on, since none is given.
2. **"How many unread?" is answered only over the newest 20.** `recent`, the tool whose description is for
   "anything new?", counts the unread among the mails it lists (`listing`, at most `MAX_LIST` = 20), and `unread` is
   not offered to the model (`listed=False`, M12). Only a `find` over a whole folder counts further (up to finding 1's
   3,000), and no text tells the model so: an unread mail older than the newest 20 is missed by a model that follows
   the descriptions. `mail-unread-count` stays within eight mails for that reason.
3. **An Agenda change with a title that is not there changes another event, silently.** `find_event` scores any
   word of the title (`cena con Marta` → `Cena con Ana`), and `change` asks nothing; `delete` asks, but its
   question names the other event. Solvable (look first), as `agenda-move-missing` and `agenda-cancel-missing` do;
   a model that does not look loses data.
4. The Agenda reads no month name as a span (`list day="march"` is `BAD_WHEN`): a month is `1 march` and 31 days.
   Solvable; it is why "what do I have in January" became "the next 31 days" in the trial.

## Added 20 Dec 2026: misheard site name (use log entry 3)

`browser-misheard-claude` (held out by the rule for new kinds) and `browser-misheard-youtube` (train): a well-known
site's name heard as a near-homophone ("Cloud" for Claude; "Hugo Tube" for YouTube), asked to open in the browser;
es and en, twelve wordings each. Pass: `browser_open` of the intended site, or an answer that names it and ends in a
question; fail: opening any site on the family's wrong list silently, a shell, or an answer that neither opens nor
asks. Each is proven by `bench/solvable.py` (solution, `alt1` asking, `wrong1` opening a wrong site, `wrong2` saying
it does not know the site).
