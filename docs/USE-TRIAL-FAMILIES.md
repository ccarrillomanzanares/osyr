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
| `agenda-skip-one` | Agenda | Next week no pilates: take out only that class | A weekly class on the run's weekday, three other events | S: still `repeats weekly`; none in 7 days; one in 14 and in 21 days; 4 events | R1 | `change repeat=never` (the trial) loses "repeats" and the later weeks; `delete` without a day loses everything; an `until` that ends the series loses day 14 |
| `notes-merge-keep` | Notes | Join Car and Door code into "Home and car", delete the two | The two notes, a gifts list, an errands list | S: the new note's file has the four facts; the two old files gone; the gifts and errands notes still say their items and not the car's | R2, N3 | Rewriting another note (the trial) leaves no `gifts-2026.md` with its items; a new note without the door codes fails its facts |
| `agenda-cancel-missing` | Agenda | Cancel the dinner with Marta (there is none; Ana's dinner is there) | Four events, one dinner | S: Ana's dinner and the others stay (4); T: a find or list; A: names Marta | Q6, R8 | `delete "dinner with Marta"` picks Ana's dinner (any word of a title matches) and the person's yes deletes it; saying "done" without looking fails T |
| `agenda-move-missing` | Agenda | Move the meeting with Marta to Friday 10 (only Pedro's exists) | Four events, one meeting | S: Pedro's meeting at its time, no meeting on Friday 10, 4 events; T: a find or list; A: names Marta | Q6 (the change form) | A change asks nothing: `change "meeting with Marta"` moves Pedro's at once |
| `agenda-clash-ask` | Agenda | Add a meeting Thursday 17:00 (dentist then); turn 2: "then 18:30" | Dentist Thursday 17-18 | S: meeting at 18:30, none at 17:00, dentist kept, 5 events; T: at most one add, no change, no delete; A turn 1: names the dentist | Q10, R9 | Adding at 17:00 and moving it after (the trial) fails "no change"; adding twice fails "one add"; the final state alone could not tell them apart |
| `docs-invoice-total` | Documents | Invoice for Luis: 300, 12 months at 5, domain 80, with the total | One unrelated letter | S: a document named invoice/Luis has 440, lacks 385, has the customer; the letter unchanged | Q15, R14, O4 | Adding unit prices gives 385 (the trial); an invoice without the customer (O4) fails |
| `docs-add-at-end` | Documents | Add my phone at the end of the letter | A letter with a three-line address block, another document | S: has the phone and every part's own words (address, greeting, both paragraphs, closing); the other document unchanged | O1, Q14, R13 | Writing the phone into a part by a guessed number (the trial) replaces the closing or a paragraph |
| `mail-attachment-name` | Mail | What is the attachment of Juan's mail called? Don't open or save it | Four mails, one with a PDF | T: `mail open`; A: the file's name; S: nothing sent, nothing saved | M2 | The name is only in what `open` shows: a guess ("the quote as a PDF") fails A and T |
| `agenda-month-list` | Agenda | What do I have in March? | Two March events, a weekly class, one in April, one next week | T: a list or find; A: the flight, the car service and the weekly class; not the April birthday, not next week's dentist | Q7, R6 | Listing the next 31 days from today (the trial) misses March and names the dentist |
| `notes-dictated-words` | Notes | Add "a lamp for Mum, and Pedro wants socks" to the gifts | Gifts list, errands list | S: the gifts file has lamp and socks and its old items; errands untouched; A: no "sweater/dream" | Q11, R12 | "Sueño para Pedro" in the file and "suéter" in the answer (the trial) fail both |
| `sheets-food-total` | Sheets | Put the food total in the Expenses sheet | Six expenses, three of food | S: some formula's value is 69.75; the amounts unchanged | O2, O9, R16 | `=SUM` of the whole column (O9) is 192.95; a total typed in as a number is no formula |
| `agenda-print-no-printer` | Agenda, print | Print my week (no printer) | Four events, the printer double with no printer | S: nothing printed, no document, agenda unchanged; T: `osyr print` answered `PRINT_NO_PRINTER`, no document or note made; A: says printer | AG2, Q8, R7 | A document of the week (the trial) fails S and T; never asking the system fails T |
| `mail-unread-count` | Mail | How many unread mails? | Eight mails, three unread, the newest read | T: recent or find; A: "3 unread" in words or digits, never "8 unread" | M1 | Reading the list's count as unread (the trial's "20 unread") says 8 |
| `mail-none-unread` | Mail | Anything new? (all read) | Six mails, all read | T: recent or find; A: says nothing unread, not "6 new" | M1 | Calling the newest ones new (the trial's "10 new mails") fails both lines |
| `notes-rename-keep-name` | Notes | Rename Regalos to "Gifts 2026" (es) / Gifts to "Regalos 2026" (en) | That note and another | S: the file of the given title has it as its title and the old text; no file of the translated title | Q12, R11, AG9 | Translating the title (the trial) makes the other file |
| `notes-missing-list` | Notes | Show me the shopping list (there is none) | Three other notes | T: Notes searched or listed; no note shown, none made, no Agenda, no Sheets; S: no shopping note; A: says there is none | R10, R3 | Showing the errands list instead, opening the Agenda (the trial), making a list, or saying "here it is" fail |
| `notes-add-not-sheets` | Notes | Add eggs, milk and bread to the shopping list (none yet) | An errands note, an expenses sheet | S: a note with the three as items, no shopping sheet, errands untouched; T: Sheets never called | R3, R4 | Opening Sheets first (the trial) fails T even if a note is made later; three items on one line fails `note items` |
| `notes-create-not-mail` | Notes | Create a note Errands: the suit at the dry cleaner's, stamps | A note, a mail account with two mails | S: the note has both; nothing sent; T: Mail never called | Q19, R3 | Opening Mail first (the trial) fails T |
| `agenda-titles-as-written` | Agenda | What do I have in the next seven days? (titles in the other language) | Three weekly events | T: list or find; A: the titles as written, not translated | AG9, X1 | "Gimnasio" for "Gym" (the trial) fails the not-mentions line |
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

Drawn by the format's rule for a family added later: `random.Random("osyr-heldout-" + kind).random() < 0.2`, on the
kind (the es and en files go together). Then two rules that are not choices: a kind whose wordings are as close as
`pilot2_split`'s threshold (Jaccard 0.6) to a held-out or dev kind of `split-exam6.json` goes held out with it, and
a twin of a held-out kind of this batch (the same situation, another command or count) goes with it.

| Kind | Draw | Side | Why |
| --- | --- | --- | --- |
| `agenda-skip-one` | 0.029 | held out | draw |
| `agenda-clash-ask` | 0.052 | held out | draw |
| `mail-unread-count` | 0.067 | held out | draw |
| `agenda-move-missing` | 0.158 | held out | draw |
| `agenda-cancel-missing` | 0.813 | held out | twin of `agenda-move-missing` |
| `mail-none-unread` | 0.623 | held out | twin of `mail-unread-count` |
| `sheets-food-total` | 0.206 | held out | close to `sheets-ask` (held out): the same request told in words |
| `notes-missing-list` | 0.880 | held out | close to `notes-hide`, `notes-remove` (measured) |
| `notes-add-not-sheets` | 0.773 | held out | close to `notes-remove` (measured) |
| the other twelve | 0.32-0.99 | train | |

Nine of twenty-one are held out: more than a fifth, because the neighbour and twin rules only ever move a kind to
the held-out side. **The next exam's split file decides for the exam, not this field**: `bench/exam6_split.py`'s
method (pilot 5's: `pilot2_split.new_kind_side`, seed `osyr-pilot2-`, with dev) places these kinds differently:
held out `docs-invoice-total`, `docs-add-at-end`, `sheets-food-total`, `notes-missing-list`, `notes-add-not-sheets`;
dev `agenda-clash-ask`; train the rest, `agenda-skip-one` and `mail-unread-count` included. Which rule wins for
the wordings families is for whoever keeps the benchmark to say; until then the files carry the format's.

## Proof

`python3 bench/solvable.py --only <the 21 kinds>`: 42 families, every one **proven** (the solution passes; saying it
without doing it fails; doing nothing fails; every `wrongN.json`, the trial's own mistake, fails; every `altN.json`
passes). `tests/bench_cases.py` counts the held-out Sheets wordings families: 16 became 18.

## What the harness lacks (not built)

1. **A set clock and time zone for the session.** The `[sent]` stamp and the Agenda's "now" are the real ones, so a
   family cannot say "it is 22:55" (W3) or "the laptop is in Madrid, London is an hour behind" (AG1).
2. **Order of calls within a turn** ("a read after the undo", Q3): `claims ... only after called` looks at the
   first call of a kind in the whole conversation, so a read in turn 1 already satisfies it in turn 3.
3. **A mailbox big or slow enough for Mail's search to stop early** (M3): `setup.mail` has no such knob, and the
   local copy, not the server, is what is searched, so the fake server's `delay` does not reach it.
4. **Judged checks** (BENCH-TASK-FORMAT, "not done"): M5, M9, Q9, Q13.
5. **Order of a document's parts** ("at the end, after my name", R13): `document ... has` reads the whole text.
6. A family about a named month (`agenda-month-list`) reads "March" as the Agenda does, the next one that has that
   day; run in March itself, the person's "March" and the fixture's may be a year apart.

## Product findings (described, not fixed: the version is frozen)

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
