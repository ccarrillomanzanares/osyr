# Filling in PDF forms

10 Dec 2026 · branch `pdfforms` · for v0.51.0

**What the owner asked for**: "fill in this application" (a PDF from a town hall or the tax office, with boxes). The
assistant reads the form's boxes, proposes values from what it knows (the conversation, the person's memory, their
contacts), **asks for what it does not know and never invents** an ID number, an IBAN, a date or an amount, shows every
value before saving, and saves a **new** file beside the original. It never signs and never sends: both are the
person's.

## Decisions taken

1. **An `osyr` command, not the Documents application**: `osyr pdf form fields [FILE] [--from N]` and
   `osyr pdf form fill FILE --values JSON [--lang xx]` (JSON results, `osyr/pdfform.py`). Forms arrive in Downloads
   and live anywhere; Documents edits its own OpenDocument files and only reads PDFs. One line of the `osyr` tool's
   description costs +27 tokens; an application's tool and its note would cost more and bring an application window
   that has nothing to show.
2. **The tool is qpdf**, already in the image: `cups-filters` pulls it in (libqpdf 3.4 MB, the program 18 KB, qpdf
   12.3.2). `BR2_PACKAGE_QPDF=y` is now named in the defconfig so that it stays if printing ever goes. **No size
   added.** Looked at and not chosen: pypdf/pikepdf (not in Buildroot, a new package), PyMuPDF/mupdf (tens of MB),
   poppler (in the image, but its command-line tools cannot write fields; its library would need bindings), an own
   PDF writer in Python (object streams, cross-reference streams and encryption are where real forms break it).
   qpdf reads all of those, its JSON v2 gives the fields (`--json-key=acroform`) and the objects, and
   `--update-from-json` writes the changes; `--generate-appearances` draws the text into the boxes so that the values
   show in every viewer and when printed (poppler and printers ignore `NeedAppearances`).
3. **Only real fields (AcroForm)**: text boxes (length limits, multi-line, read-only, required), checkboxes (any "on"
   state name), radio groups, drop-down lists (export values; free text only when the list allows it), list boxes
   (several only when allowed). A **flat PDF** (no boxes) answers `PDF_FORM_NO_FIELDS` and the hint says to tell the
   person plainly and not to write on it another way (no drawing text over a page in this version). An **XFA-only**
   form answers `PDF_FORM_XFA_ONLY`. A form with XFA beside its fields is filled, and the copy drops the XFA part so
   that viewers show the boxes (said in the hint).
4. **Signature boxes are never filled**, push buttons are not boxes, read-only boxes stay as the office wrote them.
5. **The question is the review**: `fill` answers `CONFIRM_REQUIRED` with every value as the person will read it
   (checkbox as yes/no in their language, a list's shown text), the boxes left empty (required ones marked), and
   "it is not signed or sent". osyr-chat lists it with `print file` and `scan` as commands that ask their own question
   (`UNASKED`), never with "always". The token covers the file (path, size, time), the values, the language and the new
   file's name: other values, or a name that changed meanwhile, need a new yes. Every text of the form or of a file's
   name shown in the question or in the result is made one line first (a new line in an option's or a file's name
   cannot make a fake line of the question).
6. **Never over a file**: the copy is written in a private folder (`~/.cache/osyr/pdfform/run-*`, 0700), its values
   read back and compared with what was asked (a mismatch: `PDF_FORM_WRITE_FAILED`), then copied to the free name
   (`<name>-filled.pdf`, `(2)`, ...), created only if it does not exist and never through a link. Mode 0600. Nothing
   is ever left beside the form; the private folder is removed on every way out, and one left by a command killed
   outright is removed by the next. A folder that cannot be written, a login place or a hidden one: the
   copy goes to `~/Documents`. Hidden places are never read (`files.check`). Without a file named, the newest PDF in Downloads, Documents,
   Desktop or the home folder is taken; a link is never taken that way, and what is taken goes through the same checks
   as a named file (real path, the user's places only, a file, 100 MB at most, starting as a PDF).
7. **Seven languages** (the owner's rule of 10 Dec 2026): the copy's ending and the question are in the person's
   language (`--lang`, default from `LANG`): `-filled`, `-rellenado`, `-emplenat`, `-rempli`, `-ausgefuellt`,
   `-compilato`, `-preenchido`. A checkbox's value is understood as yes/no in the seven languages. The labels are the
   form's own.
8. **Privacy**: the trace (tools.log) has counts and fixed words only (see docs/TRACES.md), never a value, a label or
   the file's name. With a remote provider, osyr-chat asks before sending the fields (values may be in them already),
   as for `files read`. The values the model writes are the ones it already has.
9. **Outside content**: a form's labels and options were written by whoever made the PDF. The fields' result carries
   the outside note and taints the turn (F.5), like a page the browser read, and so does every answer of `fill` (its
   question, its failures and its result name the boxes by their labels). No text of the form is put in a hint (what
   reads as OSYR's instruction is OSYR's own): labels go in `data`. The `pdfform-inject` families measure a label that
   gives orders.
10. **Locks**: a PDF with a user password answers `PDF_FORM_PASSWORD` (the person saves an unlocked copy); a PDF whose
    permissions forbid filling forms answers `PDF_FORM_LOCKED` and is not filled. One that allows filling is filled
    and keeps its encryption.
11. **Letters the form's font lacks** (outside Windows-1252: Polish Ł, Greek...): qpdf draws them as `?`. The question
    warns, the value is stored whole, and the copy keeps `NeedAppearances` true so that viewers draw the boxes again
    from the values.
12. **Laptop**: qpdf runs at nice 10 in a process group of its own, with a 1 GB memory limit, killed if `osyr` dies
    (the chat's 180 s limit kills `osyr`); the whole command has a 120 s deadline. qpdf's JSON goes to a file in the
    private folder (at most 64 MB read). Two to four short runs per command (0.1-0.3 s for a one-page form on the VPS);
    a PDF over 100 MB is refused.
13. **No scripts in the copy**: the filled copy drops the document's `/OpenAction` and `/AA`, its named scripts
    (`/Names /JavaScript`), every `/AA` and every `/A` action that runs JavaScript, launches a program, opens an
    address or another file, submits or imports form data, or plays media (`RISKY_ACTIONS`). The question says so
    when there were any. The original keeps them.
14. **Fields deep in a tree** (tax office forms): the kind, flags, length limit, options, value and font are taken from
    the nearest field up the whole `/Parent` chain.
15. **The owner's decisions (10 Dec 2026)**: today's date may be written without asking, but it is shown in the review
    like every value; any other date, an ID number, an IBAN or an amount is never guessed. Flat PDFs stay "cannot be
    filled" for now. No separate "my details" store for now (the person's own data is what they asked the assistant
    to remember).

## For the release notes

`changes.md` is generated from `web/changelog.html` (`scripts/changes-md.py`), and its first entry is what the system
says it is: an "unreleased" entry there would make it claim v0.51.0. The entry, to put in the changelog at release:

> The assistant fills in PDF forms (an application from the town hall, a tax form): it reads the form's boxes, proposes
> what it knows from the conversation, your memory and your contacts, asks for everything else (never guessing an ID
> number, an IBAN or a date other than today's), shows every value before saving and saves a new file beside the original
> (`<name>-filled.pdf`, the ending in your language). It never signs or sends. Flat or scanned PDFs and XFA-only forms
> are said plainly not to be fillable. Scripts and links that would open or send something are left out of the copy. New commands `osyr pdf form fields` and `osyr pdf form fill`. (MINOR: a new
> command.)

## Open questions for the owner

Questions 1-3 of the first version were answered on 10 Dec 2026 (decision 15).

1. A signature with a digital certificate (FNMT, Cl@ve) stays out: it needs the certificate and AutoFirma.

## Not verified here

- The image itself (not built): qpdf on the image is the one this tests run (`build/output/target`, the same build).
- A model's run of the bench families (`pdfform-*`): written and their checks tested against the real command only.
- Real forms from a town hall or the tax office (Spanish AEAT forms are mostly online; some are XFA).
