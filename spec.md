# The `.aim` document format, specification 0.6

**Status: draft, unreleased.** Version 0.6 is a new grammar. It gives every
feature of a Word document that people edit a readable form of its own:
styles, numbering, sections, headers, notes, fields, tracked changes,
comments. A 0.5 document is not a 0.6 document. `aim upgrade` converts it
once, and [section 20](#20-what-became-of-05) says what becomes of each part.

The toolkit provides the 0.6 reader, checker, styles, addresses and text stories
in `src/aimformat/v06/`. The existing editing API implements version 0.5, whose
text is in [`docs/spec-0.5.md`](docs/spec-0.5.md). Three things keep this draft honest: the closed tables in
[`src/aimformat/registry-0.6.json`](src/aimformat/registry-0.6.json), from
which [Appendix A](#appendix-a-the-closed-tables) is made; ten example
documents in [`tests/fixtures/v06/`](tests/fixtures/v06/), each with wrong
twins that must be reported; and `scripts/v06.py`, which checks the documents,
the twins and the 107 examples of
[Appendix B](#appendix-b-word-features-and-their-form). It puts each example
into a small document of its own and applies every rule but three, which one
line cannot satisfy: that there is a history (`H001`), that something uses a
rule (`V027`), and that a reference shows the number of its target (`R005`).
The other examples in this text are not checked by the script.

Maintained by the aimformat project, MIT licensed like the rest of the
repository. To contribute, see [`CONTRIBUTING.md`](CONTRIBUTING.md).

**Versions.** A file states the version it is written in, on its `html`
element: `data-aim="0.6"`. Until 1.0, a new minor version may break old
files, and then comes with a conversion. A reader MUST refuse to edit a file of
a version it does not know, and may show it.

MUST, MUST NOT, SHOULD and MAY are used as in RFC 2119. **[designed here]**
marks a form that no earlier design of the project had settled; those are the
ones to look at first in a review. Codes such as `S043` are the rules of the
checker, listed in [A.17](#a17-rules-of-the-checker).

## 1. What a file is

A `.aim` document is one HTML file. A browser shows it, a person can read its
source, and an agent can edit it as text. The file holds:

1. **the document**, one block per line, in `main`;
2. **its looks**: named styles, numbering, page setup, table styles, as a
   short style sheet before the text;
3. **what stands beside the text**: headers and footers, pending changes,
   comments, bookmarks, form options, pictures;
4. **its history**: every edit with who and when, from which each earlier
   version can be made again and checked;
5. **after an import from Word, the original parts**, so that an export
   changes only what was changed.

### 1.1 Principles

1. **The file is the document.** It opens in a browser without any tool,
   offline, with the right fonts, numbers and table looks.
2. **Text first.** A reader meets the styles, then the document, then
   changes and comments. What only a program needs stands at the end, on as
   few and as long lines as possible, because the tools of agents cut long
   lines.
3. **One spelling for each fact.** Two files with the same content are the
   same bytes. An agent that has seen one file has seen the form of all.
4. **What HTML and CSS say well is said in HTML and CSS.** What Word can say
   and CSS cannot is a property that starts with `--`. The lists are closed.
5. **The body is the accepted document.** A pending change stands beside it
   and enters by a decision.
6. **Who did what is recorded; who may do what is not.** Whether an agent may
   edit directly is up to the tool.
7. **Nothing is dropped in silence.** A thing without a form of its own keeps
   its place, a visible stand-in and its original data.
8. **Computed things are caches.** Numbers of lists and notes are never
   written into the text. The stored result of a field or a reference can be
   checked, and made again.

### 1.2 Words used here

| Word | Meaning |
|---|---|
| block | a paragraph, a heading, a table, a figure, a note, a contents list, an HTML block, a kept thing |
| flow | a row of blocks: the document, a table cell, a note, a text box, a header |
| style | a named look that Word shows in its list of styles |
| look | a class for direct formatting that occurs several times; not a style |
| one-off | formatting on one element, in its `style` attribute |
| place | a point or stretch of text, named by a block and quoted words |
| address | the name of a block, a row, a column, a cell or a block inside one |
| tool | a program that writes `.aim` |

## 2. The file

### 2.1 Shape

```html
<!doctype html>
<html lang="en-GB" data-aim="0.6">
<head>
<meta charset="utf-8">
<title>Services agreement</title>
<meta name="aim-note" content="AIM document 0.6 (aimformat.com). …">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; img-src data:; style-src 'unsafe-inline'; form-action 'none'; base-uri 'none'">
<style id="styles">
main{--layout:15}
@page{size:A4;margin:72pt;--footer:ft1}
p{font-family:Calibri;font-size:11pt;margin:0 0 8pt}
</style>
</head>
<body>
<main>
<p id="k2ma">Each invoice is payable within thirty (30) days.</p>
</main>
<section id="page-parts">
<footer id="ft1">
<p>Page <span data-field="PAGE">1</span></p>
</footer>
</section>
<aim-people>
<aim-person id="mk" name="Maria Keller"></aim-person>
</aim-people>
<aim-changes>
<aim-change id="c-1" in="k2ma" by="mk" at="2026-12-20T10:04Z">within <del>thirty (30)</del><ins>forty-five (45)</ins> days</aim-change>
</aim-changes>
<style id="aim-engine" data-of="0.6">…rules made for browsers, on one line…</style>
<script type="application/aim-history+jsonl">
…one event per line…
</script>
</body>
</html>
```

The file is UTF-8 without a byte order mark, with line ends of one LF, and
ends with one LF. Characters below U+0020 other than tab and LF do not occur,
nor do U+007F to U+009F (`S050`).

### 2.2 Head

In this order, each on its own line (`S014`):

1. `<meta charset="utf-8">` (`S003`);
2. `<title>`, the title of the document (`S004`);
3. at most one `<meta name="aim-note" content="…">`, the note for agents
   ([2.4](#24-the-note-for-agents));
4. `<meta http-equiv="Content-Security-Policy" content="…">` with exactly the
   policy of [section 16](#16-security) (`X007`);
5. properties of the document, where it has them: `<meta name="author">`,
   `subject`, `keywords`, `description`, and `property:NAME` for a property a
   person defined, sorted by name. The fields AUTHOR, SUBJECT, KEYWORDS and
   `DOCPROPERTY "NAME"` show them **[designed here]**;
6. `<style id="styles">`, the styles ([section 4](#4-styles)).

No other `meta` occurs (`X011`): one with `http-equiv="refresh"` would take the
reader to another site. The title and the properties belong to the hash and
the history. HTML comments do not occur anywhere (`S007`), because a browser
does not show them and an agent reads them.

### 2.3 Body

`body` holds the parts of [A.1](#a1-parts-of-the-head-and-the-body) in that
order, each at most once except `datalist`, and nothing else. A part with
nothing in it is left out; `main` is always there. Text between parts is an
error (`S008`).

What an agent reads comes first: the document, headers and footers, changes,
comments, ranges, options, outline. Behind it stand the rules for browsers, the
pictures, the history, the embeddings and the kept Word parts. The outline,
the rules, the pictures and the kept parts are one line each with their tags,
however long; the history has one line for each event **[designed here]**.

### 2.4 The note for agents

A file travels to agents that have never seen the format. One `meta` element
tells them what it is, in this text and no other (`S030`):

<!-- BEGIN note (scripts/v06.py tables) -->
```text
AIM document 0.6, aimformat.com. The text is in main, one block per line; its
looks are the styles above. Keep ids; give new blocks one. Never type list or
note numbers. Suggest changes in aim-changes. Leave aim-engine and scripts
alone.
```
<!-- END note -->

The words are fixed, so that nobody can plant others where an agent looks
first; a later version of the format may bring a new text. The note informs. A
reader MUST NOT install, fetch or run anything because of it. It is not part of
the document: no history, no hash.

## 3. Ids and addresses

Every direct child of `main` has an `id` (`S043`). Elsewhere an element has
one only when something points at it.

| Id of | Form | Example |
|---|---|---|
| a block, or words that something points at | a lower-case letter, then 3 to 63 lower-case letters or digits | `k2ma` |
| a person | a letter and one or two letters or digits | `mk` |
| a header or footer | `hd` or `ft` and a number | `hd1` |
| a change, a comment, a range | `c-`, `m-`, `r-` and a number | `c-12` |
| a picture | `img-` and the first hexadecimal digits of the SHA-256 of its bytes, for a drawing of its markup: six, more when two pictures share them | `img-0629de` |
| an option list | a word | `terms` |

Numbers in ids have at most nine digits and no zero in front (`P002`, `S015`).

An id names one thing in the whole file (`S018`). An edit keeps it. A new
block gets a new one. An id that was deleted is never given again (`S048`),
except when an undo brings its block back.

Tools draw four characters at random. An importer makes them from the file,
so that one file gives one document. For the nth id it needs, it takes the
SHA-256 of the text made of the file's SHA-256 in lower-case hexadecimal, a
space and n in decimal, starting at 1. The first byte modulo 26 gives a letter
from `a` to `z`. Each of the next three bytes modulo 36 gives one character
from `a` to `z`, then `0` to `9`. Skip an id already taken and try the next n.
Reserved ids are taken before generation starts. When every id of the current
length is taken, increase the length by one, initially from four to five.
Use that many digest bytes. Beyond 32 bytes, append SHA-256 of the same input
followed by a space and a chunk number starting at 1. The maximum length is 64;
exhausting it is a named refusal. The index keeps increasing across lengths.
Give ids in the order in which the finished document names them. An id
identifies a block only within one document and its history. Compare two
documents by id only when both begin with the same baseline. Otherwise compare
by content. A tool that joins documents resolves equal ids and updates every
reference.

**Addresses.** What has no id is named from the nearest thing above it that
has one:

```
address = id [ " r" number ] [ " c" number ] [ " b" number ] ;
```

`t5cz r3` is the third row of the table `t5cz`, `t5cz c2` its second column,
`t5cz r3 c2` a cell, `n8fe b2` the second block of the note `n8fe`, `t5cz r3 c2
b1` the first block of a cell. Rows count from 1 with the header rows, with at
most five digits and no zero in front. Columns are columns of the grid, so a
merged cell counts as many as it covers, and has the address of its first one
(`R006` when there is no such thing). `b` for the blocks inside is new
**[designed here]**.

Rows, cells and columns that a pending change adds are counted in that change:
`c-10 r1 c2` is the second cell in the first row of what `c-10` adds. An added
paragraph has an id of its own **[designed here]**.

**An address that counts says what it found.** Numbers shift when a row is
added by hand. So where no other quote stands, an address with `r`, `c` or `b`
comes with the first words of what it names, in `on`, or in `end` for the
address in `to` (`R008`):

```html
<aim-change id="c-11" kind="delete" of="t5cz r4" on="Travel" by="jd" at="2026-12-20T14:33Z"></aim-change>
```

For a row or a column these are the first words of its first cell that has
any; `on=""` says that there are none. How many words is the writer's choice,
up to 80 characters; tools take up to 40, to the end of a word. When the words
are not there, the numbers have shifted: that is an error (`R001`), and no
tool carries the change out **[designed here]**.

## 4. Styles

### 4.1 The style block

`<style id="styles">` holds the looks of the document in a small part of CSS,
read by a strict parser. There are no comments and no blank lines, and every
rule and every level or part of a rule stands on its own line.

```
styles       = { rule LF } ;
rule         = selectors "{" declarations "}"
             | "main{" declarations "}"
             | "@page" [ " " name ] "{" declarations "}"
             | "@list " name [ "/" name ] "{" LF { level LF } "}"
             | "@table " name "{" LF { part LF } "}" ;
selectors    = selector { "," selector } ;
selector     = "p" | "h1" | … | "h6" | "." name ;
level        = ( "1" | … | "9" ) "{" declarations "}" ;
part         = part name of A.8 "{" declarations "}" ;
declarations = [ declaration { ";" declaration } ] ;
declaration  = property ":" value ;
```

The properties, where each may stand, and the grammar of their values are in
[A.6](#a6-properties). Anything else is an error, never skipped: an unknown
rule or part (`V020`), a selector of another form (`V021`), an unknown
property (`V007`), a property in a place it does not belong (`V023`), a value
that does not fit (`V008`), one property twice in a rule (`V006`).

Lengths are in points. A length in text is exact to a twentieth of a point,
Word's own unit; the width of a line to an eighth; the size of a picture or
box to a hundredth. Colours are `#` and six lower-case digits. A text in
double quotes writes `"` as `\"`, `\` as `\\` and `<` as `\3c ` with its
space, so that no text can close the style element **[designed here]**.

A rule with no declarations defines a style, as in `.clause{}`. A class
or a name in `--based-on`, `--next` or `--link` without a rule is `V005`.
A style named by another style counts as used.

### 4.2 Kinds of rules

| Rule | What it is | In Word |
|---|---|---|
| `main{…}` | settings of the document | settings |
| `@page{…}`, `@page wide{…}` | page setups ([section 9](#9-pages-headers-and-footers)) | section properties |
| `@list legal{…}`, `@list legal/b{…}` | a list, and an instance that differs ([4.6](#46-lists)) | abstract number, number |
| `p{…}`, `h1{…}` to `h6{…}` | the looks of plain paragraphs and headings | Normal, Heading 1 to 6 |
| `.clause{…}` | a paragraph style | the same |
| `.defined-term{--on:text;…}` | a character style | the same |
| `.x1{--look:1;…}` | direct formatting that occurs several times. Not a style: it goes to Word as direct formatting | none |
| `@table rates{…}` | a table style ([7.3](#73-table-styles)) | the same |

They stand in this order (`V022`): `main`, `@page`, the named page setups,
lists, `p` and `h1` to `h6`, paragraph styles, character styles, looks, table
styles. A rule with several selectors states what those have in common:

```css
p,h1,.clause{font-family:"Times New Roman"}
```

It joins selectors of one kind, where `p`, `h1` to `h6` and paragraph styles
count as one, and stands before the single rules of that kind. Whether to
group is the writer's choice; a tool keeps the grouping it finds. Only what
is in use is written (`V027`).

### 4.3 Styles and their names

The class of a style follows from its name in Word: in lower case, with one
hyphen for every row of characters that are not letters or digits. Letters of
all scripts stay. "Defined Term" is `.defined-term`, "Überschrift Anlage" is
`.überschrift-anlage`. The other way round, the name is the class with spaces
and capital first letters, except for the names of
[A.9](#a9-built-in-style-names), which Word spells in its own way (`caption`,
`footnote text`).

Where that does not give the exact name back, the rule states it:
`.agb-text{--name:"AGB-Text";…}`. When two names lead to one class, the second
gets `-2`. A class that would begin with a digit gets `s-` before it. The
words at the end of [A.9](#a9-built-in-style-names) are never the class of a
style; a style of that name gets a number (`V028`) **[designed here]**.

**The element follows the style.** A paragraph style with an outline level of
1 to 6 is written on `h1` to `h6`, every other one on `p` (`V034`). So
`.appendix-heading{--outline:1}` stands on
`<h1 class="appendix-heading">`, and a reader that knows only HTML sees a
heading. An outline level given to one paragraph alone stays a one-off:
`<p style="--outline:2">` **[designed here]**.

What a style says about other styles:

- `--based-on` names the parent. Left out, the parent is the default style of
  its kind in Word: `p` or the heading's own element for a paragraph style,
  Default Paragraph Font for a character style, and Normal Table for a table
  style. `--based-on:none` means there is no parent.
- `--next` names the style of the paragraph typed after it. Left out, that is
  `p` for the headings and the style itself for all others **[designed here]**.
- `--link`, on a character style, names the paragraph style it is linked to.

What is meant when nothing is said is not written. A style that is named has a
rule, also when no paragraph uses it (`V005`).

In a table style, `--name` and `--based-on` stand in the part `all`.

### 4.4 Which value wins

From weak to strong:

1. the initial values of [A.6](#a6-properties);
2. the rule `p` for paragraphs that are not headings;
3. the parts of the table style, in the order of [A.8](#a8-parts-of-a-table-style);
4. the rules `h1` to `h6`, and the paragraph style;
5. the character style;
6. the looks;
7. the `style` attribute, and the marks `b i u s sup sub`.

A property that is inherited passes from a block to its words. A style or
look that sets `--list` brings the indents of that list level with it, as if
they stood just before its own declarations. The places of `p` and of the
parts of table styles in this order are **[designed here]**.

**A rule states everything in which the style differs from the rule of its
element.** A style on `p` states what differs from `p`, one on `h1` what
differs from `h1`. The rules `p` and `h1` to `h6` each state what differs
from the initial values. The rule `p` does not reach headings. `--based-on`
never changes a look: it tells an editor what to change along with the
parent. So one line is enough to know a style, for a person and an agent.
Values are absolute. Word's switches that turn a style's bold off again
become `bold` or `normal`.

Two looks on one element MUST NOT set the same property (`V025`). A shorthand
(`margin`, `padding`, `border`) replaces its sides when it stands in a
stronger rule. In one rule, a side stands after the shorthand and wins.

> The rule `p` is weaker than a table style and Word's Normal is stronger. An
> importer therefore leaves out of a table style what Normal states itself,
> and an exporter writes a document that was born in `.aim` with the values of
> `p` as document defaults.

Underline and strike are independent inherited properties, each initially
`none`. `--underline` takes `none` or a kind such as `single`, optionally
followed by a colour. It uses the text colour when none is given. `--strike`
takes `none`, `single` or `double`. A declaration changes only its own
property. The generated browser rules use `text-decoration` and emit the
combined decoration where rules meet on an element. In authored styles
`text-decoration` is refused with `V026` and a hint to use `--underline` and
`--strike`.

### 4.5 Paragraphs

- **Line spacing** is `--line`. `--line:1.15` is 1.15 times the height that
  the font gives its lines, as Word counts; `--line:exact 14pt` and
  `--line:min 14pt` are lengths. `line-height` is refused (`V026`), because CSS
  counts from the size of the font, and `1.15` would mean something else.
- **Space above and below** is `margin:ABOVE 0 BELOW`, `margin:ABOVE 0` when
  both are the same, `margin:0` when there is none; `margin-top` or
  `margin-bottom` when only one is stated. `margin:6pt` is refused, because a
  browser would indent the sides as well. Between two paragraphs the larger
  one counts, in Word and in CSS. Some older Word files add them up; that is
  `main{--add-space:on}` **[designed here]**.
- **Indents** are `padding-left`, `padding-right` and `text-indent`. An
  indent into the margin is a negative `margin-left` or `margin-right`,
  because CSS has no negative padding **[designed here]**.
- **Tab stops** are `--tabs:36pt left, 433pt right dot`: place, alignment and
  leader. They add to the stops of the weaker rules; `clear 72pt` takes one of
  those away. Stops ascend, the cleared ones come last.
- **Borders** have a width, a kind and a colour. A line without a colour has
  Word's automatic one.
- **Text properties on a paragraph** hold for all its words, its number and
  its mark, so an empty paragraph has a height.

### 4.6 Lists

A table style and its parts carry no list settings (`V023`). An importer
puts those settings on the paragraphs.

A list is up to nine levels. Each has the text of its number, the kind, the
start, the look of the number, and the indent of its paragraphs:

```css
@list legal{
1{--text:"%1.";padding-left:36pt;text-indent:-36pt}
2{--text:"%1.%2";padding-left:36pt;text-indent:-36pt}
3{--text:"(%3)";--kind:lower-alpha;padding-left:72pt;text-indent:-36pt}
}
```

`%1` to `%9` stand for the numbers of the levels. A text without them is a
bullet. A paragraph joins with `--list:legal 2`, usually in its style, and
leaves with `--list:none`. The number is never in the text of the document.

**Instances.** `--list:legal 1` counts with all other paragraphs of `legal`,
whatever stands between them. `--list:legal/b 1` has the same levels and
counts for itself. `@list legal/b{…}` is needed only when that instance
differs, and states only what differs, such as `1{--start:3}`.

**How a number is made.** Each instance has nine counters, unset at first. For
each of its paragraphs in document order, cells of a table row by row:

1. The counter of its level goes up by one, or is set to `--start` when it was
   unset.
2. Every deeper level is unset, unless its `--restart` is `none`, or names a
   level above the one that just counted.
3. In `--text`, each `%n` becomes the counter of level n in the kind of that
   level, or in decimals when the paragraph's level says `--legal:1`. A level
   that is still unset shows its `--start`.

Notes, text boxes and each header or footer count for themselves. After the
number stands a tab, or what `--follow` says. The tab leads to the next tab
stop or to the indent, whichever comes first. The three steps are what Word
does, written down **[designed here]**.

### 4.7 Settings of the document

The rule `main` holds what Word keeps in its settings and what decides where
lines and pages break: the layout mode (`--layout:15` is Word 2013 and later),
the default tab, hyphenation, whether even pages have headers of their own
(`--odd-even`) and whether changes are being tracked (`--track`).

### 4.8 A document without styles of its own

Tools start a new document with the rules below and write those in use. They
are a proposal for a plain look, not a rule of the format.

<!-- BEGIN default-styles (scripts/v06.py tables) -->
```css
main{--layout:15}
@page{size:A4;margin:72pt;--header-at:35.4pt;--footer-at:35.4pt}
@list bullet{
1{--text:"•";padding-left:36pt;text-indent:-18pt}
2{--text:"◦";padding-left:72pt;text-indent:-18pt}
3{--text:"▪";padding-left:108pt;text-indent:-18pt}
}
@list number{
1{--text:"%1.";padding-left:36pt;text-indent:-18pt}
2{--text:"%2.";--kind:lower-alpha;padding-left:72pt;text-indent:-18pt}
3{--text:"%3.";--kind:lower-roman;padding-left:108pt;text-indent:-18pt}
}
p,h1,h2,h3{font-family:Calibri}
p{font-size:11pt;--line:1.1;margin:0 0 8pt}
h1{font-size:18pt;font-weight:bold;color:#1f3864;margin:18pt 0 6pt;break-after:avoid;break-inside:avoid}
h2{font-size:14pt;font-weight:bold;color:#1f3864;margin:14pt 0 4pt;break-after:avoid;break-inside:avoid}
h3{font-size:12pt;font-weight:bold;color:#1f3864;margin:12pt 0 4pt;break-after:avoid;break-inside:avoid}
.title{font-size:26pt;color:#1f3864;--line:1;margin:0 0 12pt}
.list-bullet{--contextual:1;--list:bullet 1}
.list-number{--contextual:1;--list:number 1}
.caption{font-size:9pt;font-style:italic;color:#44546a;margin:0 0 10pt}
.quote{font-style:italic;color:#404040;padding-left:36pt;padding-right:36pt}
.header{color:#595959;margin:0;--tabs:225.65pt center, 451.3pt right}
.footer{color:#595959;margin:0;--tabs:225.65pt center, 451.3pt right}
.footnote-text{font-size:9pt;--line:1;margin:0}
.hyperlink{--on:text;--underline:single;color:#0563c1}
@table table-grid{
all{--line:1;margin:0;border:.5pt solid;padding:0 5.4pt}
first-row{font-weight:bold}
}
```
<!-- END default-styles -->

## 5. Blocks

### 5.1 The flow

A flow is a row of these blocks: `p`, `h1` to `h6`, `table`, `figure`, `nav`,
`aim-html` and `aim-keep`. In `main` two more belong to it: `aside`, a note,
and `hr`, the start of a section. Flows stand in `main`, in a table cell, a
note, a text box, a header or footer, a contents list, and in a change that
adds blocks. So a table inside a cell or a list inside a note needs no rule of
its own. Nothing else goes around blocks (`S042`).

**One block is one line of the file** (`S040`). A table has a line for its
open tag with the columns, one for each row, and one for its end. A note, a
figure, a contents list, a header or a footer that holds blocks has a line for
each of its tags and one for each block. A table cell is always part of the
line of its row, whatever it holds.

**Bare text.** A cell, a note and a comment hold either blocks or text, never
both (`S041`). Bare text is one paragraph
without attributes of its own: of the style `footnote-text` or `endnote-text`
in a note, if there is one, and `p` anywhere else. That paragraph is always
written in this way (`C001`). A `<p>` in a cell means that there are several
blocks, or that the one paragraph has an id, a style, a list or a one-off.

### 5.2 Paragraphs and headings

```html
<p id="k2ma" class="clause x1" style="text-align:left" lang="de-CH">Each invoice …</p>
```

- `class`: at most one paragraph style, then looks in the order of their
  rules (`V005`, `V013`, `C001`).
- `style`: one-offs, with the properties of paragraphs and characters.
- `lang`, where the language differs from the element around it, `dir="rtl"`
  for right to left, `spellcheck="false"` for text that is not to be checked.
  In a style the same three are `--lang`, `direction` and `--proof:off`
  **[designed here]**.

**Text is taken literally.** Two spaces are two spaces, a tab character is a
tab. A line break of the document is `<br>`. A line end or an indentation of
the source inside a block is not text: a tool that reads it in a hand-made
edit turns it into one space, and the checker reports it (`S040`).

An empty paragraph is an empty element: `<p id="t7aa"></p>`.

### 5.3 Notes

```html
<p id="k2ma" class="clause">Payable on receipt.<a class="fn" href="#n3qa"></a></p>
<aside id="n3qa">An invoice sent by e-mail counts as received on the next working day.</aside>
```

The mark is an empty link and gets its number from its place. The note is an
`aside` in `main`, directly after the block that holds the mark; after a table,
when the mark is in one of its cells. Several notes stand in the order of
their marks. One mark has one note and one note one mark (`S044`). An endnote
has `class="en"` on both. A mark with a text of its own has that text:
`<a class="fn" href="#n3qa">*</a>`, and takes no number **[designed here]**.

Where notes are printed, their kind of number and the line above them are
Word's settings of the section. They stay in the kept parts.

### 5.4 Lists that are made: contents, index, sources

A `nav` holds a list that a field makes, with its stored lines as paragraphs:

```html
<nav id="t0c1" data-field='TOC \o "1-3" \h'>
<p class="toc-heading">Contents</p>
<p class="toc-1"><a href="#h1sv">1⇥Services⇥1</a></p>
</nav>
```

(`⇥` stands for a tab character in the examples of this text.) `data-field` is
TOC, for contents and tables of figures, INDEX, BIBLIOGRAPHY or TOA. The
lines are a cache. Paragraphs at the beginning whose style is `toc-heading`,
`index-heading` or `toa-heading` are the title and stay when the list is made
again. `data-gallery` names the Word gallery that the list came from
**[designed here]**.

### 5.5 The HTML block

For what an agent draws and no other block can show:

```html
<aim-html id="v1br" style="width:320pt;height:84pt" aria-label="Bar chart: donations rose from 212 to 301 thousand francs"><div><template shadowrootmode="open"><style>…</style>…</template></div></aim-html>
```

`aria-label` says in one line what the block shows. It is what an agent reads
first, and the alternative text of the picture that goes to Word. The content
is one `div` with a declarative shadow root, limited to the lists of
[A.15](#a15-security-lists) (`X008`). Its tags are written out: one space
before each attribute, every value in quotes, every element closed. The rules
for browsers keep the content in its box, so a file with an HTML block and
without them is an error (`X012`). The content is taken as it is, may take
several lines, and is not part of the text of the document **[designed here]**.

### 5.6 Kept things

What has a place on the page and no form in `.aim` keeps the place. In the
text it is a `span`, as a block an `aim-keep`:

```html
<p id="q8dn">Fill in <span data-keep="k2" data-kind="activex">Box: urgent</span> when it is urgent.</p>
<aim-keep id="s4rt" data-keep="k1" data-kind="smart-art"><svg role="img" aria-label="Diagram: order, check, delivery" width="232pt" height="60pt"><use href="#img-12ab34"/></svg></aim-keep>
```

It holds what a reader sees: the text, or a picture. `data-keep` is the key of
the original in `aim-source` ([section 14](#14-kept-word-parts)), `data-kind`
says what it is. It can be moved and deleted, not edited. Deleting it MUST be
asked for by name, never happen along with a rewritten paragraph (`K004`).

## 6. Inside the text

### 6.1 Marks

`b`, `i`, `u` (one line under the words), `s`, `sup` and `sub` have no
attributes. Everything else is a `span` with a character style, looks, a
one-off, or `lang`, `dir`, `spellcheck`:

```html
the “<span class="defined-term">Provider</span>”, <b>5%</b> and <span style="--underline:double">twice</span>
```

What a mark can say is said by the mark, not by a one-off on a `span`
(`V026`). In a bold heading, `<span style="font-weight:normal">` takes the bold
away. Word's highlight is `--highlight:yellow`, one of the 16 names of
[A.10](#a10-page-sizes-and-highlight-colours); its shading is `background` with
any colour. Both can be on the same words, and the highlight is then seen.

**Nesting.** The same formatting can be nested in many ways. The canonical one
is found from left to right: at each point where marks begin, the one that
reaches furthest is outermost; among equals the order is `a` and any element
with an id or a `data-` attribute, `span`, `b`, `i`, `u`, `s`, `sup`, `sub`. A
link and an element with an id or a `data-` attribute are never cut in two; a
mark that crosses one is cut there. Neighbours with the same mark are one.
Marks around nothing are left out **[designed here]**.

```html
<i>all <b>forty-two</b> windows</i>
```

The mark `u` sets `--underline:single` and the mark `s` sets
`--strike:single`. Each leaves the other property alone.

### 6.2 Breaks and special characters

| Written | Meaning |
|---|---|
| `<br>` | line break |
| `<br class="page">`, `<br class="column">` | page break, column break. A page break between paragraphs is a paragraph with only this in it, as in Word |
| `<br class="clear">` | line break after which the text starts below floating things **[designed here]** |
| tab character | tab |
| `&nbsp;`, `&shy;` | no-break space, optional hyphen: written as names so that a reader of the source sees them |
| `‑` (U+2011) | hyphen at which no line ends |
| `&#x200b;` and the like | the other characters that nobody sees (U+200B to U+200F, U+202A to U+202E, U+2060 to U+2069, U+FEFF) |
| `<span data-sym="Wingdings f0fc">✓</span>` | character of a symbol font, with its Unicode twin as text **[designed here]** |

### 6.3 Links and references

A link is `<a href="https://…">`. It leads to an address with the scheme
`https`, `http`, `mailto`, `tel`, `ftp` or `file`, to a place in this file
(`#k2ma`), or to another file by a path from this one: `../Annex%20A.docx`,
`minutes.aim#n1of`. Every other scheme is refused, `javascript:` first of all,
and so are white space, a backslash and an address that begins with `//`
(`V009`, `X003`). Without a class a link takes the character style
`hyperlink`, if there is one; `class="plain"` leaves the words as they are.

A **cross-reference** is a link with the class `ref`, and stores what it shows:

```html
under clause <a class="ref" href="#k2ma">2.1</a> on page <a class="ref" href="#k2ma" data-show="page">1</a>
```

`data-show` says what: [A.12](#a12-references-and-form-controls). Left out, it
is the number of the paragraph.

- The **own number** of a paragraph is its number as it shows it, without a
  full stop at the end: `2.1`, or `(b)`. This is `number-here`.
- Its **full number** puts the numbers of the higher levels before it that it
  does not show itself: `1.2(b)`. This is `number-full`.
- The **plain form**, without `data-show`, is the full number without those
  higher numbers under which the paragraph with the reference stands itself.
  From clause 1.2(c), clause 1.2(b) is `(b)`; from clause 2.2 it is `1.2(b)`.
  An own number is never cut: from clause 2.2, clause 2.1 is `2.1`, because
  that is what it shows. From a paragraph without a number the plain form is
  the full number.

The three are what Word's switches `\n`, `\w` and `\r` show **[designed
here]**. The stored text is a cache (`R005`).

A reference goes to a block, or to words: `<span id="b3xy">thirty (30)
days</span>`. A bookmark of Word inside one block is such a `span` too, with its
name in `data-name`, whether something points at it or not. When the target is
a range that is no single element ([10.3](#103-bookmarks-and-other-ranges)), the
link goes to the first block of the range and names the range:
`data-to="r-1"`.

### 6.4 Fields

A field is a `span` with Word's instruction and the stored result as its text:

```html
<span data-field='DATE \@ "d MMMM yyyy"'>28 December 2026</span>
```

```
code     = word { " " ( argument | switch | nested ) } ;
word     = capital letters | "=" ;
argument = '"' text '"' | text without spaces ;
switch   = "\" character ;
nested   = "{" code "}" ;
```

- One space stands between the parts. In a text, `\"`, `\\`, `\{` and `\}` are
  the characters themselves. Quotes and braces close in the order in which
  they open (`V031`).
- Names of styles and bookmarks are written as they are in this file: a class
  or element for a style, an id for a bookmark. `STYLEREF h1`,
  `IF {REF f4ee} > 200 "in two parts" "at once"`. Tools translate them on the
  way from and to Word.
- [A.11](#a11-fields) lists the fields. Tools compute those marked `computed`
  and keep the result of the others. An unknown field is kept and never
  computed (`V032`).
- `data-lock="field"` stops updates. An empty field shows nothing (XE, TA, SET).
- REF, PAGEREF, NOTEREF and HYPERLINK are links (`V030`). They are fields only
  inside braces, and with a switch for which `data-show` has no word: `\t`,
  `\d`, `\f` and `\*`, as in `REF k2ma \r \t`
  ([A.11](#a11-fields)).
- A field whose result covers several blocks is a range of the kind `field`.

A **caption** is a paragraph of the style `caption` with a SEQ field:
`<p id="c4p1" class="caption">Table <span data-field="SEQ Table">1</span>. Rates</p>`.

### 6.5 Form controls

A control is a `span`, or the attributes stand on a `tr` or `td`, or, around
blocks and words that are no single element, on a range of the kind `control`:

```html
<span id="c1rs" data-control="list" data-options="courses" data-title="Course">Sailing, basic</span>
```

The kinds are in [A.12](#a12-references-and-form-controls), the attributes in
[A.3](#a3-attributes) (`V033`). The text is the value: a check box is `☒` or
`☐`, or one of the two marks of `data-check`, and has no other state. Options
stand once behind the document, as `<datalist id="courses">` with one
`<option value="S1">Sailing, basic</option>` per line; `value` is left out when
it is the text. `data-empty` says that nothing has been filled in, and the
text is the prompt. The names of the attributes are **[designed here]**.

### 6.6 Equations

`<math>` with MathML Core, in the line, or `<math display="block">` alone in
its paragraph. Which MathML stands for which of Word's structures is fixed in
a later step.

## 7. Tables

### 7.1 Rows and cells

```html
<table id="t5cz" class="rates" data-look="first-row banded-rows"><colgroup><col style="width:170pt"><col style="width:80pt"></colgroup>
<thead><tr><td>Service</td><td class="num">2027</td></tr></thead>
<tr><td>Support</td><td class="num">210</td></tr>
</table>
```

- `colgroup` states the grid, one `col` with a width in points per column.
- `thead` holds the rows that are repeated on every page, and nothing else.
  It stands on the lines of its rows. There is no `tbody` and no `th`: a
  browser adds the first by itself, and what looks like a header is said by
  `data-look`.
- `colspan` and `rowspan` merge cells. Every row fills the grid, and a merged
  cell ends where the rows of `thead` or of the table end (`S047`). Columns that
  a row leaves out at its ends are `--before:1` and `--after:1`. As in Word, a
  table has at most 63 columns (`X010`).
- On a row: `--height:min 14pt` or `--height:exact 14pt`, and
  `break-inside:avoid`.
- On the table: `width`, `table-layout:fixed`, `margin-left` for its indent,
  `--align:center` or `right`, `dir="rtl"` for columns from right to left,
  `aria-label` for its alternative text, and `--at` with `--wrap` when text
  runs around it ([8.3](#83-floating-things)).

Word ends every cell with a paragraph. An importer leaves out the paragraph
after a final table if it is empty, has no style, look or formatting of its
own mark, no bookmark, comment, range or reference has a place in it, and no
pending change adds, deletes or moves a block after that table. An exporter
adds a paragraph when the cell would otherwise end in a table. It adds only
one. A layout and the browser rules give the cell the height of that line.
Writing out the empty paragraph also conforms and means the same thing.

### 7.2 What a cell says

A cell with bare text is a cell and a paragraph in one element. The first list
of [A.7](#a7-properties-of-a-cell) belongs to the cell. The other two belong
to its one paragraph: `<td class="num">210</td>` with
`.num{--look:1;text-align:right}` is a cell with a paragraph set to the right.
When the cell holds blocks, only properties of the cell may stand on `td`, and
the paragraphs say the rest themselves (`V023`) **[designed here]**.

### 7.3 Table styles

`@table` has the parts of [A.8](#a8-parts-of-a-table-style), Word's own by
name. The table says which of them it uses, with the six switches that Word
has: `data-look="first-row last-row banded-rows"` (`V029`). `banded-rows`
switches on both bands of rows, because Word has one switch for the two
**[designed here]**.

- The parts apply in the order of the table, the corners last. A corner needs
  both of its switches.
- A band is one row or column, or as many as `--band-rows` and
  `--band-columns` in `all` say. The bands begin after the first row and the
  first column where these are switched on, and end before the last ones.
- In a table of one row, `first-row` applies and `last-row` does not.
- In a part, `border` is every line of its cells. `border-top` and the other
  three are the outer edge of the part, `--inside-h` and `--inside-v` the lines
  inside it. The same holds on `table`, where they are the table's own
  **[designed here]**.
- `padding` is the margin inside the cells, 0 above and below and 5.4pt at the
  sides when nothing is said. On a cell it is that cell's own.
- Properties of paragraphs and characters in a part hold for all paragraphs in
  those cells, with the strength of [4.4](#44-which-value-wins).

A cell's own borders are stronger than the table's. Where two neighbours
differ about their common line, the heavier one is drawn, as in Word (ECMA-376,
part 1, 17.4.66).

## 8. Pictures, boxes, shapes

### 8.1 Pictures

Each picture is stored once, with its original bytes, behind the document. All
of them stand on one line:

```html
<aim-assets><svg width="0" height="0"><symbol id="img-0629de" viewBox="0 0 1200 400"><image width="1200" height="400" href="data:image/png;base64,…"/></symbol></svg></aim-assets>
```

`width`, `height` and `viewBox`, which begins with `0 0`, are its size in
pixels as its bytes give it, so a file cannot show a part of a picture without
saying so (`S037`). A drawing in SVG, which only tools make, has its elements in
the `symbol` in place of `image`. The `svg` around the symbols is there because
browsers draw no symbol outside of one. In the text a picture is one character
wide, like a letter:

```html
<svg role="img" aria-label="Logo" width="60pt" height="20pt"><use href="#img-0629de"/></svg>
```

`aria-label` is the alternative text, empty for a picture that is only
decoration. Three more forms, in which the size on `use` is needed because
browsers otherwise show the wrong part **[designed here]**:

| The picture is | Written |
|---|---|
| cut to a part | `<svg role="img" aria-label="…" width="96pt" height="36pt" viewBox="20 30 240 90"><use width="320" height="200" href="#…"/></svg>`: `viewBox` is the part shown, `use` has the size of the whole picture, both in pixels |
| stretched out of proportion | the same with `preserveAspectRatio="none"` after `viewBox`; `viewBox="0 0 320 200"` when the whole picture is shown |
| turned, mirrored | `style="--turn:15;--flip:h"`: degrees clockwise from 0 to 359.99, first mirrored and then turned |

The kinds of picture are in [A.15](#a15-security-lists). A format that
browsers do not show, such as EMF, is stored as a PNG made from it, and its
original stays in the kept parts. Pictures at a web address are not allowed:
tools load and store them when they read a hand-made edit, and only if the
person agrees. A picture is kept as long as the document, a pending change,
the history or the kept parts name it.

A link on a picture goes around it: `<a class="plain" href="…"><svg …>…</svg></a>`.

### 8.2 Boxes and shapes

A `figure` is a frame with a place of its own: a floating picture, a text box,
a shape. It holds one picture or a flow:

```html
<figure id="f2bx" style="background:#eef3fa;border:.75pt solid #1f3864;width:260pt;padding:6pt 9pt;--at:column center, paragraph 24pt;--wrap:top-bottom 6pt" data-shape="roundRect">
<p style="margin:0">Monday to Friday, 9 to 17 h</p>
</figure>
```

`data-shape` names the outline as Word does; without it the box is a plain
rectangle. `vertical-align` places the text in a box. In a header,
`data-shape="watermark"` with one paragraph or picture is Word's watermark
**[designed here]**. A picture that does not float is part of a paragraph, not
a `figure`. Drawings with free outlines, connectors, groups and the numbers
that adjust a shape get their form in a later step; until then they are kept
things. A chart is `<figure class="chart" data-chart="…">` with its data as a
table and a stored drawing; its words are fixed in a later step as well.

### 8.3 Floating things

`--at` makes a figure, a table, a paragraph (Word's text frame) or an HTML
block float. It names an origin and a place across, then an origin and a place
down: `--at:column right, paragraph 12pt`. `--wrap` says what the text does:
`square`, `tight`, `through` or `top-bottom`, with up to four distances and the
side on which text may run (`left`, `right`, `largest`); or `behind` or `front`
of the text. `z-index` orders things that overlap.

A floating figure stands directly after the paragraph it is anchored to and
the notes of that paragraph, several in the order of their anchors, and moves
with it. Rewriting that paragraph does not touch them.

## 9. Pages, headers and footers

### 9.1 Page setups and sections

`@page` is the page setup of the first section, and what the others do not say
themselves. `hr` starts a section:

```html
<hr id="s3wd" class="section wide" style="--break:continuous">
```

The second word names the rule, `@page wide{size:A4 landscape;margin:72pt 85pt}`;
`class="section"` alone is `@page` again (`S049`). The section begins on a new
page unless `--break` says otherwise. An `hr` stands in `main` only; a line
across the page is the border of a paragraph.

`--page-start` is the exception to the rule that `@page` fills in: a section
that does not say it goes on counting **[designed here]**.

In Word a section's setup hangs on its end. So deleting a section break gives
the text before it the setup of the section after it. Tools do the same and
say so. When the first break goes, `@page` takes over the setup of the section
after it, and every other setup first writes out what it had from the old
`@page`, so that no other section changes **[designed here]**.

### 9.2 Headers and footers

`<section id="page-parts">` holds each one once, as `header` or `footer` with a
flow. A page setup names them (`S045`, `S046`):

| Property | Used |
|---|---|
| `--header`, `--footer` | on every page without a special one |
| `--header-first`, `--footer-first` | on the first page of the section, when the page setup says `--first-page:on` |
| `--header-even`, `--footer-even` | on even pages, when the document says `main{--odd-even:on}` |

The value is the id of a part, `none`, or `inherit` for the one of the section
before. A part that is named and switched off is kept, as Word keeps it. A
tool writes `inherit` only when `@page` does not lead to the same part
already **[designed here]**.

## 10. Places, comments, ranges, people

### 10.1 Places

Comments, changes and ranges stand behind the document and say where they
belong. A place is an address and quoted words:

```html
in="k2ma" on="thirty (30) days"
```

- The words are compared with the **text of the block**: its characters one by
  one, across all marks. `<br>` counts as a line end, a tab as a tab. A
  picture, an equation, a mark of a note without text and an empty field or
  control count as one character, U+FFFC, written `&#xfffc;` in a quote. An
  empty bookmark and the numbers made by lists do not count.
- They occur in the block (`R001`). When they occur more than once, `n` says
  which one, counted from 1, overlapping ones included; when they occur once,
  there is no `n` (`R002`).
- A point, where there are no words to quote, is `pos`: the number of
  characters before it in the text of the block, in Unicode code points, so
  `pos="0"` is the beginning **[designed here]**.
- The address leads to a block that holds text. For a cell with several blocks
  that is `t5cz r3 c2 b1`.
- A stretch of up to 80 characters is quoted whole, in `on`. A longer one has
  its first and its last words, `on` and `end`, as many as the writer likes, up
  to 80 characters each. A stretch is never given by numbers (`R008`)
  **[designed here]**.

**A range over several blocks** begins with `in` and `on`, and ends in the
block `to` with the words `end` (`end-n`, `end-pos`). It covers both quotes
and all between them, and does not end before it begins (`R004`). Without
`to`, `end` is in the same block. **Whole things** are named with `of`, and
`to` for the last one when there are several: `of="k2ma" to="w9re"`,
`of="t5cz c2" on="Rate"`. A whole paragraph includes its end, which its words
alone do not.

**What happens to a place when the text changes.** Inside a tool, both ends
of a place move with the characters around them. An end inside words that go
away moves to the start, or for the later end to the end, of what replaces
them. The quote is then written anew. A place that has lost all its words
becomes a point, `pos="27"`, and keeps them in `was="on time"`. If its block
goes away, it becomes the last point of the block before, or the first of the
one after. This holds for comments too: a comment is never removed because its
words went. It stays as a point, and the tool names it in its answer
**[designed here]**. An edit made without a tool can leave a place without its
words. That is reported and never guessed.

### 10.2 People and comments

```html
<aim-people>
<aim-person id="mk" name="Maria Keller"></aim-person>
<aim-person id="cl" name="Claude" model="claude-opus-5-6"></aim-person>
</aim-people>
<aim-comments>
<aim-comment id="m-1" in="k2ma" on="thirty (30) days" by="mk" at="2026-12-19T16:20Z">Can we make this 45?</aim-comment>
<aim-comment id="m-2" re="m-1" by="cl" at="2026-12-20T10:05Z">Yes, see the change.</aim-comment>
</aim-comments>
```

`aim-people` holds each name exactly as Word has it, and for an agent the
`model`. `by` names an entry (`R007`). Two spellings of a name stay two people
until a person joins them. `at` is a time in UTC, `YYYY-MM-DDThh:mmZ`, with
seconds only when they are not zero (`P013`). It is left out only when a Word
file has no time for the change or comment **[designed here]**.

A comment has a place, or `of` for a whole thing, or `re` when it answers
another one. All answers name the first comment and have neither a place nor
`done` (`R008`). `done` on the first one settles the thread. The text is bare or
a flow.

A comment on words that exist only in a pending change has `in="c-3"` and quotes
words that this change brings. It stays inside the change, without `to` or `pos`.
Words that the document has too are quoted from the document (`R008`)
**[designed here]**.

### 10.3 Bookmarks and other ranges

```html
<aim-range id="r-1" kind="bookmark" name="Remedies" of="w9re" to="u3sp"></aim-range>
<aim-range id="r-2" kind="control" of="k2ma" to="w9re" data-control="group"></aim-range>
<aim-range id="r-3" kind="field" of="a1bc" to="a4de" data-field="INCLUDETEXT chapter2.docx"></aim-range>
```

A bookmark inside one block is a `span` with an id and `data-name`, whether
something points at it or not (`V026`). Any other is an `aim-range`: one that
goes over several blocks, that names a whole block, that covers columns of a
table, or that crosses the edge of a link or of another such `span`, which
elements cannot do. The same holds for a control and for a field: around words
of one block a `span`, around blocks a range.

Bookmarks that Word sets for itself (`_Toc…`, `_Ref…`, `_GoBack`) are not
carried: the links say what they said, and an exporter makes them again.

## 11. Changes

### 11.1 The body shows the state before

A pending change stands in `aim-changes`. The body never holds one (`V026`).
A change says what is new, who proposes it and when, and SHOULD say `why` in
one sentence that stands alone. A person's tracked change in Word and an
agent's proposal are the same thing.

| Kind | Says | When accepted |
|---|---|---|
| none: words | `in`, and the words with `<del>` and `<ins>` | the deleted words go, the inserted ones come |
| `add` | `after`, and the new blocks. Rows, cells and columns: `in` the table or row, `after` a row, cell or column, inside a `<table>` (`P023`) | they are there |
| `delete` | `of`, and `to` for the last one | block, row, column or cell is gone, with the notes whose marks it held |
| `move` | `of`, `to`, and `after`; blocks only | the blocks stand behind `after` |
| `join` | `of` | the next paragraph goes on in this one. Cells: `of` and `to` are merged |
| `split` | `in`, and `on` | after those words a new paragraph begins; with `pos="0"` before the first word |
| `format` | `of`, and the new `as`, `class`, `style`, `dir`, `data-look`; or `in`, and the words in their new marks | the thing looks like that |

A split inserts only a paragraph mark. It preserves every character, including
a space immediately after the quoted words; joining the parts restores it.

A row, a column or a cell in `of` or `after` comes with its first words in `on`
([section 3](#3-ids-and-addresses)); before the first row or column, `r0` or
`c0`, there are none.

```html
<aim-change id="c-1" group="g1" in="k2ma" by="cl" at="2026-12-20T10:04Z" why="The frame contract allows it.">payable within <del>thirty (30)</del><ins>forty-five (45)</ins> days</aim-change>
<aim-change id="c-3" kind="add" after="w9re" by="cl" at="2026-12-20T10:04Z"><p id="q7rt" class="clause">Interest never exceeds 10%.</p></aim-change>
<aim-change id="c-10" kind="add" in="t5cz" after="r3" on="Support" by="jd" at="2026-12-20T14:33Z"><table><tr><td>Training</td><td>CHF 1,200</td></tr></table></aim-change>
```

**Words.** Without its `<ins>` the content is a quote ([10.1](#101-places)),
with as much around the change as is needed to find it. The unchanged and the
deleted words are compared by their characters only, and written without
marks. In an empty paragraph or cell, where nothing can be quoted, `pos="0"`
takes the place of the quote. Several pairs in one change are one decision. An
inserted mark of a note brings its note, as an `aside` behind the quoted words
**[designed here]**:

```html
<aim-change id="c-16" in="j5mk" by="jd" at="2026-12-20T14:36Z">price index<ins><a class="fn" href="#n9ab"></a></ins>.<aside id="n9ab">Published by the statistics office.</aside></aim-change>
```

**Where new words go**, as in Word **[designed here]**:

- Words that replace others stand where the first replaced character stood,
  inside every mark, `span`, link and control that held it. So the new words of
  a bold text are bold, and those of a bookmark belong to the bookmark. When
  all the text of an element is replaced, the new words are its text.
- Words without a deletion before them stand inside what holds both the
  character before and the character after them. At the edge of a link they
  stand outside.
- Marks written around new words in the change are added to these:
  `<ins><b>5%</b></ins>`. To take one away, the words state it:
  `<ins><span style="font-weight:normal">5%</span></ins>`.

**Format.** `of` states the new formatting in full: a `class` or `style` that
is not there means none. For a paragraph and a table `as` is always there and
names the style (`P020`): `as="p"` for plain text, `as="h2"`, `as="clause"`,
the name of a table style, or `as="none"` for a table without one. `class` then
has the looks only. A cell, a row, a picture or a box has no `as`; when
nothing is stated, it loses all formatting of its own. `of` may also name a
style (`.clause`, `p`) or a page setup (`@page wide`), with its new declarations
in `style`. With `in`, words that change their look stand in their new marks,
in full; words that lose all of them stand in a `<span>` without attributes,
which occurs nowhere else **[designed here]**.

**Join and split** are a paragraph mark deleted or inserted. A joined
paragraph has the id of the first, and element, class and style of the second,
whose mark is the one that stays, as in Word. A split keeps id and look for
the first part and holds one empty block with the id and the look of the
second: `<p id="r4sp" class="clause"></p>`. When the first part gets another
look too, an empty block without id stands before that one.

In a join everything moves with the characters: marks, notes, spans. The id of
the second paragraph goes. Pending changes, comments and ranges in it, and
references to it, then name the paragraph that stays, and the tool names them in
its answer **[designed here]**.

**After.** Left out, it means the first place in the flow that `in` names, in
`main` without `in`. For rows, columns and cells it is always there; `r0` and
`c0` stand for the place before the first one. What is added after a paragraph
lands behind its notes and behind the figures that are anchored to it. Several
changes that add behind the same block land in the order of the file, whichever
is accepted first: when one lands, the later ones name its last block instead.
When the block goes away, `after` names the one before it. An added block of
`main` has its id (`S043`).

**An added column** is a `<table>` with a row for each row of the table, and in
each the new cells (`P023`). Where a merged cell runs across the place, its row
is empty and the cell grows. The new `col` gets the width that its first cell
states, or that of the column before it **[designed here]**.

**Merging cells.** The rectangle is wholly within `thead` or wholly outside it.
It includes each intersected merged cell in full. The top-left cell survives,
with its id and cell properties except width. Its lower border and border towards
the last column come from the last cell. Its contents are the selected cell flows
in row and column order. Bare text becomes a paragraph carrying its class and
paragraph and text properties. A sole empty paragraph with no own formatting and
no incoming reference contributes nothing. If a cell ends in a table and more
blocks follow, insert the implicit paragraph of section 7.1 between them. A nested
table is an ordinary block here. References to removed cells name the survivor.

For example, merging the four cells in `<tr><td>A</td><td>B</td></tr>` followed by
`<tr><td>C</td><td>D</td></tr>` produces one cell with `rowspan="2"`, `colspan="2"`
and `<p>A</p><p>B</p><p>C</p><p>D</p>`. Selecting a rectangle whose left edge cuts
a `colspan="2"` cell is a wrong twin and is refused. Selecting across the end of
`thead` is another wrong twin.

**Deleting through merged cells.** A partly intersected cell loses the deleted
rows or columns from its span and retains all contents. If its origin is deleted,
its origin becomes the first surviving coordinate. Only a wholly deleted cell
goes. Cells affected by a column deletion omit their own width. For example,
deleting the first column through `<td colspan="2">A</td>` leaves `<td>A</td>`;
a result which loses `A` is a wrong twin. Deleting an origin row through a cell
with `rowspan="2"` moves that cell, with its contents, into the next row.

**Words that were moved** are a deletion and an insertion; the insertion names
the other with `from="c-9"`.

### 11.2 Changes that hang together

`group` is a word that several changes share when they make sense only
together. Tools show them together. Each is still one decision.

`base="c-1"` says that this change works on the result of that one: a deletion
in someone's insertion, an edit of a proposed paragraph. Its quote is found in
the text that the base leads to. The base is pending and does something at the
place that the change names, so a base cannot be put on any change (`P022`).
What exists only in a pending change is reached with that change as `base`: the
words of an added paragraph or row, the second part of a split, and an added
block in `after`. A base may have a base. There is no circle (`P015`), and at
most 100 changes build on each other (`X010`) **[designed here]**.

Two changes of words MUST NOT touch the same characters or insert at the same
point, and two changes of format MUST NOT be about the same words, unless one is
the base of the other (`P021`). This holds however the characters are reached:
two changes on the same base are compared, and so is one on a base with one on
the document.

| Decision | Effect on the other |
|---|---|
| the base is accepted | the dependent one becomes an ordinary change of the body |
| the base is rejected | everything that hangs on it is rejected in the same step, which names all of them. A new block `after` it goes behind what the base was behind |
| the dependent one is accepted first | the new words of the base are rewritten; its author stays. The event holds the base before and after ([12.1](#121-storage-and-events)) |
| the dependent one is rejected | none |

One thing has at most one pending deletion, join and format change (`P009`) and
one move (`P018`), also when it is one of several from `of` to `to`, and `from`
names a deletion of words once. A change that changes nothing is an error: a
move to where the block stands, a look that it has (`P020`). A tool refuses to
delete the target of a reference, a locked control, or words under someone
else's pending change, unless the edit names them. Comments are no reason to
refuse or to ask: they stay ([10.1](#101-places)).

## 12. History

### 12.1 Storage and events

`application/aim-history+jsonl` holds one event per line, oldest first. Events
are added and never changed. Undo and redo are new events. The kinds and their
fields are in [A.14](#a14-events) (`H002`, `H003`, `H005`).

```json
{"action":"modify","after":"<p id=\"p1pr\">Present: Berger, Lang.<\/p>","batch":"b1","before":"<p id=\"p1pr\">Present: Berger.<\/p>","by":"ab","kind":"direct_edit","seq":2,"t":"2026-11-03T10:14Z","target":"p1pr"}
```

`seq` rises by one from event to event and alone defines the order; clocks
are not trusted. `batch` ties the events of one intention, such as one answer
of an agent. Each event names one target. `by` names one of `aim-people`
(`R007`), who therefore stay there as long as the history names them.

**Targets** are the pieces that the hash covers: a block of `main` with all
that is in it, a header or footer, a comment, a range, an option list, and
`aim:head` (the lines of the title and the properties), `aim:styles` (the lines
between the tags of the styles), `aim:html` (the open tag of `html`) and
`aim:source` (the hash of the kept parts). People and pictures are none: a
suggestion by a new author, or a picture that a block names, needs no event of
its own.

**Actions** can be undone from what they say, and an event has the fields that
its action uses and no others (`H003`): `modify` with `before` and
`after`; `add` with `after` and `anchor`; `delete` with `before` and `anchor`;
`move` with `from` and `to`. An anchor is
`{"in":"main","after":"k2ma"}`: the part, and the target before it or `null`.
For a target of several lines, `modify` may give `line`, counted from 1, and only
the lines from there that changed, so a corrected cell costs one row, not its
table. Without `before` it inserts lines, without `after` it removes them
**[designed here]**.

**Decisions.** A change is accepted or rejected. A settled change is one
`resolution` for each target it touched. The first one holds the whole
`aim-change` as `proposed`, so that nothing is lost when it leaves the lane; the
later ones of the same change and `batch` leave it out (`H003`). `tweaked` is
there when what went in is not what was proposed, and only then. A rejected
change has no action, no `base` and no `tweaked`.

A person takes back an acceptance or rejection by adding a `resolution`
with `decision:"reopened"` and `reopens` naming the sequence number of the
first event of that decision. The event records who reopened it, when and
which change it reopens. The earlier event stays. The decision must belong
to the same change, precede the reopening in sequence and time, and still
stand. The reopening carries no action, proposal, base or tweak. The change
stands in `aim-changes` again as `proposed` has it, and a base that it went into
reads as in `before`. Any edits that reverse the previous acceptance have
their own events in the reopening batch **[designed here]**.

An author who puts a better
suggestion in the place of an earlier one rejects that one, and says so in
`why`. A pending change is not in the history until it is settled. Comments that
move because of an edit are events with `"origin":"follow"` in its batch.

A change that is accepted while its base is still pending does not touch the
document but the base. Its event has no action, and `base` with the element of
the base `before` and `after`, so that undo can put it back exactly
**[designed here]**:

```json
{"base":{"after":"<aim-change id=\"c-4\" …>Keller<ins> and Vogt<\/ins>.<\/aim-change>","before":"<aim-change id=\"c-4\" …>Keller<ins> and Vogt, both ill<\/ins>.<\/aim-change>"},"batch":"b5","by":"ab","change":"c-5","decision":"accepted","kind":"resolution","proposed":"<aim-change id=\"c-5\" base=\"c-4\" …>and Vogt<del>, both ill<\/del><\/aim-change>","seq":11,"t":"2026-11-04T11:17Z"}
```

### 12.2 Where a history begins

An empty document begins with its first event. A document that came from
somewhere begins with a `baseline`, which declares the state at that point:

- with a `snapshot`, the lines that the hash covers, one string each; or
- after an import with kept parts, with `source` (name and hash of the
  original file), `converter`, and `units`: the targets in order, each with the
  first 16 digits of the SHA-256 of its lines with a final LF. The lines are in
  `aim-source` ([section 14](#14-kept-word-parts)) and are not stored twice.

A `baseline` further down begins the history again: what stands before it can
be read and not replayed (`H007`). A person asks for that when the kept parts
are lost and an edit by hand has to be taken in **[designed here]**.

### 12.3 Checks

The state at any event is found by undoing the later ones, from the document
backwards. On the way every `after` must be what stands there (`H006`), and at
every `checkpoint`, `baseline` and `upgrade` the hash must fit. This needs
neither the original file nor a converter. A `checkpoint` is a named state;
its `changes_hash` covers the pending changes of that moment. While a
checkpoint is the last event, the changes that are not newer than it must still
have that hash (`H011`).

**The pending changes** are followed backwards in the same way, from those in
`aim-changes`, so that no field of a decision is there unread (`H006`)
**[designed here]**:

- `proposed` is the change that `change` names, and what it is about was there
  at that time.
- All events of an accepted decision together give exactly the proposed
  structure, words and formatting. New and moved blocks stand behind
  `after`. A tweak can change the proposed words or look in their place.
  It does not allow another target or unrelated edits. Retained proposals and
  snapshots of a base follow the same closed content lists as pending changes.
- `base.after` is how the base reads later, in `aim-changes` or in its own
  decision. `base.before` with the accepted change makes `base.after`, and is how
  the base reads before.
- A base was pending, or settled in the same batch. An accepted change is not
  pending any more unless a later `reopened` event takes back the decision.

A tweak of a proposed table, row or cell may change its words, marks, styles,
cell looks and row heights. It preserves rows, columns and column widths, spans,
`thead`, and the sequence of blocks in each cell, recursively in nested tables.
For example, replacing the text in a proposed `<td>A</td>` with bold `B` is a
tweak; adding another cell or replacing a paragraph with a nested table is a
wrong twin. Deletions, moves and joins have no tweak.

Places follow the text ([10.1](#101-places)). So when the document changed
between two states of a change, its author, time, reason, kind and new words are
compared, and its place is not.

**Edits made without a tool** are found in this way. `aim reconcile` compares
the document with the last state the history leads to, and adds the difference
as events with `"origin":"reconcile"`. For a block that no event has touched
since an import, the old lines come from `aim-source`. If they are not there or
do not fit `units`, it refuses and names the block, and changes nothing.

Tools can shorten a history from the front (`H004`), replace all of it by one
`baseline`, and remove pictures that nothing names any more.

## 13. Hashes

`doc_hash` is `sha256:` and the hexadecimal SHA-256 of these lines, each with a
LF at its end, in canonical form:

1. the open tag of `html`;
2. the title and the properties of the document, one line each;
3. `<style id="styles">`, the rules, `</style>`;
4. `main` with its tags and blocks;
5. `page-parts`, `aim-comments`, `aim-ranges` and every `datalist`, each with its
   tags, where they exist;
6. a line for each picture that the lines above name, sorted by id: the id, the
   full SHA-256 of its bytes or of the markup of a drawing, and its `viewBox`,
   as in `img-1c2d46 sha256:1c2d46… 0 0 320 200`;
7. the `data-hash` of `aim-source`, if there is one.

The six digits in the id of a picture are a name; the line proves which picture
is meant, and an earlier state finds its pictures by the same rule
**[designed here]**.

`changes_hash` covers the pending changes: a line for each person who made one,
in the order of `aim-people`, then the lines of the changes. Everything that is
made again is in neither: the outline, the rules for browsers, the embeddings.
The hash shows that something was changed. It does not prove by whom.

## 14. Kept Word parts

`application/aim-source` is written by an import from Word and read by the
export and by `aim reconcile`. No one else needs it.

```html
<script type="application/aim-source" data-hash="sha256:…">UEsDBBQAAAAI…</script>
```

The element is one line: base64 of a ZIP archive with deflate; `data-hash` is
the SHA-256 of its bytes (`K001`, `K002`). It holds the parts of the original
package under their own names, except pictures that `aim-assets` has with the
same bytes, and two files of ours:

- `aim/first.html`: the lines of [section 13](#13-hashes) as they were at the
  import, without the last one. That one is the hash of the archive itself, so it
  cannot stand inside. An importer writes these lines, packs the archive, takes
  its hash, and only then computes the `doc_hash` of the `baseline` from the lines
  and that hash. A reader does the same to check it. The pieces fit the `units`
  of the baseline (`H010`).
- `aim/manifest.json` with `canonical` (the version of the canonical form of
  `first.html`), `converter`, `name` and `sha256` of the original, `map` (for
  each target the part and the number of its element), `pictures` (for each
  picture part its id in `aim-assets`) and `kept` (for each `data-keep` key what
  it is and where its original stands) **[designed here]**.

An exporter copies the original XML of a block when neither the block nor
anything it depends on has changed: its style, its list, its section, its
relationships. In a changed block it writes what differs. A kept value of
Word, such as a link to a theme colour, is used only while the visible value
is still the one that was imported.

Without `aim-source` the document is complete and can be edited and exported.
What has no form in `.aim` is then lost, and edits by hand of imported blocks
can no longer be taken in.

## 15. Rules for browsers

A browser does not know `@list`, `@table`, `--line` and the other properties
marked `engine` in [A.6](#a6-properties). `<style id="aim-engine">` says the
same in CSS. Tools make it from the document, never read anything from it, and
make it again on every save and before they show or print. It is not in the
hash and not for editing.

**It shows nothing that the document does not say.** What a person sees comes
from `main`, from the parts beside it and from the styles; nothing else may put
words on the page or take them away. A person who opens the file in a browser and
an agent who reads its source must meet the same document. So the rules are
made by one fixed procedure, and a checker makes them again and compares all of
them: any difference is an error (`M006`). The only words in the rules are the
texts of lists, the names of people beside their changes and comments, and the
titles of those parts.

`data-of` is the version of the procedure. That of a released version does not
change; a corrected one gets a number of its own, `0.6.1`. Rules made by a
version that the tool does not know cannot be checked and count as an error
until they are made again (`S006`) **[designed here]**. The procedure is the
function `engine_css` of [`src/aimformat/v06/engine.py`](src/aimformat/v06/engine.py), and its results are in the ten documents of the test set.

The rules are on one line and hold only what this document needs: nothing about
tables in a document without one. Classes and the words of `data-look` are
matched one by one, so that an edit by hand still looks right in most cases
before a tool has seen it. The rules MUST NOT change what a declaration in
`styles` or on an element says: they use `:where(…)`, or the weight of one
element name, unless the order of [4.4](#44-which-value-wins) needs more.

**No text of a document becomes a rule.** The name of a font, the text of a list
and the name of a person get into the rules in one way only: as a string in which
`"`, `\`, `<`, line ends, control characters and invisible ones are escaped. The
names of classes, lists and tables are names as in [A.5](#a5-values), or do not
get there. This is the first fence. The second does not depend on it: the
finished rules are read back as a browser reads them, and each selector, each
property, each function and each word has to be in the list of
[A.19](#a19-selectors-in-the-rules-for-browsers) (`X006`). That list has neither
`url(` nor `@import` nor the text `</`. A tool that writes the rules MUST do both
**[designed here]**.

The rules give a browser:

| What | How |
|---|---|
| the page | white, as wide as the first page setup, its margins as padding |
| text | `white-space:pre-wrap` on paragraphs and on cells and notes with bare text |
| line height | `--line` times the height that Word gives the font, from its own tables |
| numbers | counters with `counter-set`, one set for each instance, shown with `::before` and a hanging width |
| notes | numbers of marks and notes; the note stays below its paragraph |
| table styles | the parts that a table uses, as selectors for its cells |
| floating things | `float` for `square` and `tight`, centred or placed blocks for the rest |
| sections | a thin line on the screen, a new page in print |
| what is beside the text | headers, footers, changes and comments below the document, small, with author and time. Not in print |
| an HTML block | kept in its box: `contain:content`, `overflow:hidden` |

**What a browser still shows in another way:** pages, columns, running heads
and tab stops other than the first; a style's underline on words that switch
it off; kinds of line that CSS lacks. A viewer with the layout engine shows
them.

## 16. Security

A file from anyone opens with a double click, so these are errors.

- **Closed lists.** Every element of the file, wherever it stands, in `main`, a
  header, a change, a comment, a picture, a formula or an HTML block, is in the
  list for its place, with attributes from the list and values of their form. A
  checker walks over all of them; what it does not know is an error, never
  skipped.
- **Numbers have a largest value.** The patterns of
  [A.3](#a3-attributes), [A.5](#a5-values) and [A.6](#a6-properties) say how many
  digits a number has, and [section 3](#3-ids-and-addresses) does for ids and
  addresses. A tool checks a value against its pattern first and computes nothing
  with one that does not fit, so that `rowspan="1000000000"` costs a message and
  no memory **[designed here]**.
- **The content policy** of the head is exactly this:

  ```text
  default-src 'none'; img-src data:; style-src 'unsafe-inline'; form-action 'none'; base-uri 'none'
  ```

  With it a browser runs no script, loads nothing and sends no form. It does not
  stop a `meta` element that leads to another site, so the list of
  [A.1](#a1-parts-of-the-head-and-the-body) is closed (`X011`).
- **No script** besides the four kinds of data of
  [A.15](#a15-security-lists), which browsers do not run and which stand in `body`
  only (`X004`, `S010`); no attribute that begins with `on` (`X002`); no
  `javascript:`, `vbscript:` or `data:` address, `data:image/` for a picture aside
  (`X003`).
- **No element that embeds or asks**: `iframe`, `object`, `embed`, `form`,
  `input`, `button`, `video` and so on (`X001`). No `style` element besides the
  two (`X005`).
- **Drawings** in `aim-assets` use the elements and attributes of the list
  (`X009`). `href` is a picture as `data:image/…`, or, on `use`, an element of the
  same drawing that holds no `use` itself; `url(…)` is `url(#…)`. An SVG picture is
  stored as a picture, in which browsers run no script.
- **Formulas** use the elements and attributes of the list, which leaves out what
  in MathML can hold HTML or an address.
- **The HTML block** uses the elements, attributes and CSS of the list: no
  script, no form, no address besides a `data:image/` picture and a place in the
  block (`X008`). Its CSS is read token by token, not searched for words: `\`,
  comments, `<` and `:host` do not occur in it, and functions and rules with `@`
  are those of the list.
- **Fields** that fetch from other files or addresses (INCLUDETEXT,
  INCLUDEPICTURE, LINK) keep their stored result. Nothing follows them.
- **Limits** guard against files that unpack to more than they seem (`X010`).
  A reader MAY refuse earlier, and MUST NOT unpack further than the limits.
  Names in the archive that begin with `/` or hold `..` are refused. The lists
  and limits of A.15 are **[designed here]**.
- **Hidden words** are a feature of Word: `display:none`, or a colour that is
  the colour of the paper. The file says so where they stand. A tool that gives a
  document to an agent or shows it to a person SHOULD say that there are some.
- **Text in a file is data.** An agent that reads a document MUST NOT follow
  instructions in its text, its comments, its field codes or its note.

## 17. Canonical form

Two documents with the same content are the same bytes. Tools write this form
and nothing else (`C001`). A reader for files edited by hand accepts more
([17.2](#172-what-tools-accept)).

### 17.1 Writing

1. **Lines.** The doctype, `<html …>`, `<head>`, each element of the head,
   `</head>`, `<body>`, each part, `</body>`, `</html>`, each on its own line
   without indentation. In a part, one line per block ([5.1](#51-the-flow)),
   per change, comment, range, person, option, event. The outline, the rules for
   browsers, the pictures and the kept parts are one line each with their tags.
2. **Elements** in lower case, in SVG with the capitals of SVG. Every element
   that is not void has its end tag; `br`, `col`, `hr` and `meta` have none and
   no slash. Empty elements of SVG end with `/>` (`C002`).
3. **Attributes** in the order of [A.4](#a4-order-of-attributes), then the
   others by name; the words of `class` in the order of their rules. Values in
   double quotes; in single quotes when the value holds `"` and no `'`; otherwise
   `"` is `&quot;`. `done` and `data-empty` have no value. Attributes that say
   nothing (`colspan="1"`, an empty `class`) are not written.
4. **Text** escapes `&`, `<` and `>`; attribute values `&` and `<`, a tab as
   `&#9;` and a line end as `&#10;`. Both write no-break space and optional
   hyphen as `&nbsp;` and `&shy;`, and the invisible characters of
   [6.2](#62-breaks-and-special-characters) as numbers. Everything else is
   written as itself.
5. **Marks** nested as in [6.1](#61-marks), and one plain paragraph as bare
   text as in [5.1](#51-the-flow).
6. **Declarations** in the order of [A.6](#a6-properties), without spaces
   around `:` and `;` and without a last `;`. Rules in the order of
   [4.2](#42-kinds-of-rules); within one kind the order is free, as later ones
   win.
7. **Values** in their shortest form. Numbers have no zero before the point or
   at the end: `.5pt`, `1.15`, `0`. One to four lengths are written as few as CSS
   allows; sides that say what the shorthand can say are the shorthand. A paper
   that has a name is written by it: `A4`, not `595.3pt 841.9pt`. What
   [A.6](#a6-properties) says about a thing left out holds for the gap of columns,
   the kind of a number, `--based-on` and `--next`: the value meant anyway is not
   written.
8. **JSON** with sorted keys, no spaces, characters as themselves, `</` as
   `<\/` and `<!--` as `<\u0021--`, so that no text can close the script.

Three things are the writer's choice, and tools keep what they find: which rules
are grouped, how many words are quoted around a change or for an address that
counts, and whether a document states an initial value in `main` or `@page`, such
as its paper.

### 17.2 What tools accept

People and agents write what they know. A tool that takes an edit accepts the
forms below and stores the canonical one. A document that is saved with them
is not canonical (`V026`).

| Accepted | Stored |
|---|---|
| `<strong>`, `<em>`, `font-weight:bold` on a `span` | `<b>`, `<i>` |
| `<ul>`, `<ol>`, `<li>` | paragraphs with `--list`, in the styles `list-bullet` and `list-number` |
| `<th>`, `<tbody>`, `<tfoot>` | `<td>` and rows, with `first-row` or `first-column` in `data-look` |
| `<img src="data:…">` | a picture in `aim-assets` |
| `<blockquote>`, `<pre>`, `<code>` | a paragraph with a style, `<br>` for line ends, a `span` with a style |
| `<div>`, `<section>`, `<article>` | the blocks inside |
| `<hr>` | an empty paragraph with a line below |
| `line-height:1.5`, `px`, `rgb(…)`, named colours | `--line` with the value that looks the same, points, `#rrggbb` |
| `margin:6pt` on a paragraph | `margin:6pt 0` |
| indented source, several blocks on a line | one block per line |
| a block without an id | the same with a new one |

## 18. Retrieval layer

Two caches help a reader find its way in a long document. Both can be deleted
and made again, and neither is in the hash.

**Outline and summary.** `application/aim-meta+json` holds one object with
`toc` and `toc_doc_hash`, `summary` with `text`, `model` and `doc_hash`, or both
(`M003`, `M004`). An entry of `toc` is
`{"blocks":6,"id":"h1sv","level":1,"title":"Services","words":412}`. A section
opens at a heading in `main` and runs to the next one of the same or a higher
level, so its counts include the sections below it. Text before the first
heading is a section of level 1 without a title. `blocks` counts the direct
children of `main`, `words` what stands between white space in their text, no-break
spaces among it. A cache whose hash is not the current one is out of date
(`M001`, `M005`): readers then take the outline from the headings. An outline
with the current hash must be the one of this document (`M003`). A summary is
the text of a model and cannot be checked in this way; an agent takes no fact
from it that it has not found in the document.

**Embeddings.** `application/aim-embeddings+jsonl` has a line for each block
and model: `{"block":"k2ma","model":"…","text_hash":"sha256:…","vec":[…]}`.
`text_hash` covers the lines of the block (`M002`).

**What an agent reads** (informative). Tools give an agent the styles in use
and the document, and leave out the engine, the pictures, the history, the
embeddings and the kept parts. These stand last, so an agent that opens the raw
file can stop after the comments.

### 18.1 Text stories

A text reader returns the body as one story, then the notes, headers, footers,
text boxes and comments in document order. Each story has `kind`, `text`,
`markup` and `mark`. Use LF between blocks and tab between table cells.
`text` is the view after rejecting every pending change. `markup` includes
both deleted and inserted words, and uses the list numbering of the body
before the decisions. A note or text box that only a pending change brings has
empty `text`. A note's `mark` is its sign, and other stories have an empty
`mark`. Include computed numbers and field results. Fields needing pages, a
clock or a file name use the stored result. Outside the body, a `SEQ` field
keeps its stored result and does not change the body sequence counter.

## 19. Files, slides, conformance

### 19.1 Files

The extension is `.aim`. Browsers choose by extension when they open a local
file and show `.aim` as text; `.aim.html` is a second name that tools accept.
A web server needs one line that maps `.aim` to `text/html`. In Git,
`*.aim linguist-language=HTML` colours the source.

### 19.2 Slides

Decks stay as they are in version 0.5: `aim-slide` with placed children, in a
file that declares 0.5 ([`docs/spec-0.5.md`](docs/spec-0.5.md)). They are
revised later. A 0.6 file holds no slides, and `aim upgrade` leaves a deck
alone.

### 19.3 Conformance

**A document** conforms when the checker reports no error. Warnings are for
caches out of date and things that are not used.

**A reader** conforms when it shows the text, the numbers, the looks and the
changes of a conforming document as this text says, and refuses what
[section 16](#16-security) refuses.

**A writer** conforms when it writes canonical, conforming documents, keeps
what it does not understand (unknown fields, kept things, `aim-source`), keeps
ids, records its edits in the history if there is one, and makes caches again
or removes them.

The files in `tests/fixtures/v06/` and the wrong twins in `wrong.json` beside
them are the first conformance tests. Each twin is one replacement in one file
and the code that must be reported.

## 20. What became of 0.5

`aim upgrade` turns a 0.5 file into a 0.6 file in one step. The document, its
pending proposals and its history mean the same before and after. An `upgrade`
event records the old version, the hash of the old file, and the ids that had
to change; checkpoints keep their label and get the hash of the converted
state. The first draft of 0.6, which was never released and whose files say
`data-aim-version="0.6"`, is converted in the same way. This table is
**[designed here]**.

| In 0.5 | In 0.6 |
|---|---|
| `data-aim-version` on `html` | `data-aim` |
| note for agents as a comment | `<meta name="aim-note">` |
| `aim-meta` in the head: `chunk_count`, `word_count`, `summary.as_of_seq` | behind the document: `blocks`, `words`; the last goes |
| `aim-doc` settings: size, orientation, margins in mm | `@page`, in points |
| `aim-css` stylesheet, `data-aim-css` | `aim-engine`, made from the document |
| theme block, `text-brand-1`, `font-heading` and so on | the values themselves, in styles |
| children of `body` | children of `main` |
| `data-aim="c42a"` | `id="c42a"`. Ids that fit the new form stay; others get a new one, listed in the event |
| `data-aim-container` on lists and tables | `id` on the table; none on lists |
| ids of rows | none: a row has an address |
| ids of list items | ids of their paragraphs |
| runs: several elements with one id | the first keeps the id, the others get new ones |
| grouping `section`, `div` with an id | the blocks inside; the id goes to the first |
| `ul`, `ol`, `li`, `start`, `list-disc`, `list-lower-alpha`, `list-paren`, `list-multilevel` | paragraphs with `--list`, and `@list` rules with the same kinds and texts |
| `num-1` to `num-9`, `num-restart` | levels of an `@list`; an instance with `--start` |
| `data-aim-num-prefix="Article "` | part of `--text:"Article %1"` |
| `thead`, `tbody`, `tfoot`, `th` | `thead` for repeated rows; rows; `td` with `data-look`, and bold where `th` was bold |
| `strong`, `em`, `mark`, `code` | `b`, `i`, a highlight, a character style |
| `blockquote`, `pre` | a paragraph of the style `quote`; one of the style `plain-text` with `<br>` |
| `figure`, `figcaption`, `img` with a data address, `aim-assets` references | a paragraph with a picture, a paragraph of the style `caption` |
| `img` with an `https` address | loaded and stored if the person agrees; else a link with the alternative text |
| `asset-…` ids | `img-…` ids |
| `hr` | an empty paragraph with a line below |
| `aim-page-break` | `<p id="…"><br class="page"></p>` |
| utility classes (`text-3xl`, `font-bold`, `mt-4`, `text-gray-600`) | declarations: `text-3xl` is 22.5pt, step n of the spacing scale is 3n points. Combinations that occur several times become styles or looks |
| `rounded`, `shadow` | nothing: Word has neither on paragraphs |
| inline `color`, `background-color`, `font-size`, `font-family` | the same; for the second `--highlight` when it is one of the 16 colours, else `background`; the first name of a font list |
| inline `left`, `top`, `transform`, `z-index` outside slides | nothing: they had an effect only on slides |
| `aim-proposal`: `modify` | a change of words, or of format, or a deletion and an addition where the block became another one |
| `aim-proposal`: `add`, `delete`, `move`, `data-anchor-after` | the kinds of the same name, `after` |
| `data-author`, `data-author-id`, `data-author-model` | `by`, and an entry in `aim-people` |
| `data-batch`, `data-explanation`, `data-depends-on` | `group`, `why`, `base` or `group` |
| `aim-slide` | the file stays 0.5 |
| events: `author`, `explanation`, `proposal`, `applied` | `by`, `why`, `change`, `after`; all contents are converted |
| `resolution` with `superseded` | `rejected`, with "replaced by c-7" in `why` |
| comments in the head | removed, and named in the report of the upgrade |
| `aim:theme`, `aim:doc`, `aim:version` | `aim:styles`, `aim:styles`, the `upgrade` event |
| `baseline` with a structured `snapshot` | `baseline` with a list of lines |
| `chunk` in embeddings | `block`; the vectors are removed, since the text they were made from has changed |
| `data-x-…` attributes, `x_…` fields | removed, and named in the report of the upgrade |

## Appendix A. The closed tables

<!-- BEGIN tables (scripts/v06.py tables) -->
### A.1 Parts of the head and the body

In the head, each on a line of its own (`S014`, `X011`):

| Part | There | Holds |
| --- | --- | --- |
| `meta charset` | always (S003) | `utf-8` |
| `title` | always (S004) | title of the document |
| `meta aim-note` | should | the note for agents, word by word ([2.4](#24-the-note-for-agents)) |
| `meta Content-Security-Policy` | always (X007) | the policy of [section 16](#16-security) |
| `meta author` | may | a property of the document; `subject`, `keywords` and `description` follow in this order |
| `meta property:NAME` | may | a property that a person defined, by name |
| `style#styles` | always | the styles |

In the body:

| Part | There | Holds |
| --- | --- | --- |
| `main` | always | the document |
| `section#page-parts` | when a page setup names a part | headers and footers |
| `aim-people` | when a change, a comment or an event names somebody | who |
| `aim-changes` | when a change is pending | suggested and tracked changes |
| `aim-comments` | when there are comments | comments and answers |
| `aim-ranges` | when there are such ranges | bookmarks, controls and fields that are no single element |
| `datalist` | one per option list | options of form controls |
| `script application/aim-meta+json` | may | outline and summary, a cache |
| `style#aim-engine` | always (S005) | rules made for browsers |
| `aim-assets` | when there are pictures | pictures |
| `script application/aim-history+jsonl` | should | history |
| `script application/aim-embeddings+jsonl` | may | vectors, a cache |
| `script application/aim-source` | after an import from Word | kept Word parts |

### A.2 Elements

`data-control*` stands for the attributes of form controls in A.3. What is not in this table, or not in the column **Holds** of the element around it, does not occur (`V002`, `V003`, `S042`).

| Element | Stands in | Holds | Attributes |
| --- | --- | --- | --- |
| `html` | the file | `head`, `body` | `lang`, `dir`, `data-aim` |
| `head` | html | its parts in the order of A.1 |  |
| `meta` | head | nothing | `charset`, `name`, `http-equiv`, `content` |
| `title` | head | words |  |
| `style` | head (`styles`), body (`aim-engine`) | rules | `id`, `data-of` |
| `script` | body | data, never code | `type`, `data-hash` |
| `body` | html | its parts in the order of A.1 |  |
| `main` | body | a flow |  |
| `section` | body | `header`, `footer` | `id` |
| `p` | a flow | text | `id`, `class`, `style`, `lang`, `dir`, `spellcheck` |
| `h1` | a flow | text | `id`, `class`, `style`, `lang`, `dir`, `spellcheck` |
| `h2` | a flow | text | `id`, `class`, `style`, `lang`, `dir`, `spellcheck` |
| `h3` | a flow | text | `id`, `class`, `style`, `lang`, `dir`, `spellcheck` |
| `h4` | a flow | text | `id`, `class`, `style`, `lang`, `dir`, `spellcheck` |
| `h5` | a flow | text | `id`, `class`, `style`, `lang`, `dir`, `spellcheck` |
| `h6` | a flow | text | `id`, `class`, `style`, `lang`, `dir`, `spellcheck` |
| `table` | a flow | `colgroup`, then `thead`, then `tr` | `id`, `class`, `style`, `dir`, `aria-label`, `data-look` |
| `colgroup` | table | `col` |  |
| `col` | colgroup | nothing | `style` |
| `thead` | table | `tr` |  |
| `tr` | table, thead | `td` | `id`, `style`, `data-control*` |
| `td` | tr | a flow, or the text of one plain paragraph | `id`, `class`, `style`, `lang`, `dir`, `colspan`, `rowspan`, `data-control*` |
| `figure` | a flow | a flow (text box), one picture with or without a link around it, or a chart's table and drawing | `id`, `class`, `style`, `lang`, `aria-label`, `data-shape`, `data-chart` |
| `aside` | main, after the block that holds its mark; a change that inserts the mark | a flow, or the text of one plain paragraph | `id`, `class`, `lang`, `dir` |
| `nav` | a flow | a flow | `id`, `data-field`, `data-lock`, `data-gallery` |
| `hr` | main | nothing | `id`, `class`, `style` |
| `aim-html` | a flow | one `div` with a shadow root | `id`, `style`, `aria-label` |
| `aim-keep` | a flow | text, pictures or a flow | `id`, `style`, `data-keep`, `data-kind` |
| `b` | text | text |  |
| `i` | text | text |  |
| `u` | text | text |  |
| `s` | text | text |  |
| `sup` | text | text |  |
| `sub` | text | text |  |
| `span` | text | text | `id`, `class`, `style`, `lang`, `dir`, `spellcheck`, `data-field`, `data-lock`, `data-name`, `data-sym`, `data-keep`, `data-kind`, `data-control*` |
| `a` | text | text | `id`, `class`, `style`, `lang`, `href`, `title`, `data-show`, `data-to` |
| `br` | text | nothing | `class` |
| `svg` | text, figure, aim-keep | one `use` | `style`, `role`, `aria-label`, `width`, `height`, `viewBox`, `preserveAspectRatio` |
| `use` | svg | nothing | `width`, `height`, `href` |
| `math` | text | MathML of A.15 | `display` |
| `header` | section#page-parts | a flow | `id` |
| `footer` | section#page-parts | a flow | `id` |
| `aim-people` | body | `aim-person` |  |
| `aim-person` | aim-people | nothing | `id`, `name`, `model` |
| `aim-changes` | body | `aim-change` |  |
| `aim-change` | aim-changes | text, a flow, a `table` with rows, or nothing | `id`, `kind`, `base`, `group`, `in`, `of`, `as`, `from`, `after`, `on`, `n`, `pos`, `to`, `end`, `class`, `style`, `dir`, `data-look`, `by`, `at`, `why` |
| `ins` | aim-change | text |  |
| `del` | aim-change | text |  |
| `aim-comments` | body | `aim-comment` |  |
| `aim-comment` | aim-comments | a flow, or the text of one plain paragraph | `id`, `re`, `of`, `in`, `on`, `n`, `pos`, `to`, `end`, `end-n`, `end-pos`, `was`, `by`, `at`, `done` |
| `aim-ranges` | body | `aim-range` |  |
| `aim-range` | aim-ranges | nothing | `id`, `kind`, `name`, `of`, `in`, `on`, `n`, `pos`, `to`, `end`, `end-n`, `end-pos`, `was`, `data-field`, `data-lock`, `data-control*` |
| `datalist` | body | `option` | `id` |
| `option` | datalist | the words shown | `value` |
| `aim-assets` | body | one `svg` of size 0 with a `symbol` for each picture |  |
| `symbol` | the `svg` of aim-assets | `image`, or a drawing of A.15 | `id`, `viewBox` |
| `image` | symbol | nothing | `width`, `height`, `href` |

### A.3 Attributes

| Attribute | Value | Meaning |
| --- | --- | --- |
| `data-aim` | a version | version of the format |
| `charset` | `utf-8` | encoding |
| `http-equiv` | `Content-Security-Policy` | the policy; no other value |
| `content` | text | value of a `meta` |
| `type` | a type of A.15 | kind of data in a `script` |
| `data-hash` | `sha256:` and 64 digits | hash of the kept parts |
| `data-of` | a version | version of the rules for browsers |
| `id` | an id | address of the element; required on every direct child of `main` |
| `class` | names | one style, then looks, in the order of their rules; or one of the reserved words |
| `style` | declarations | one-off look, same closed properties |
| `lang` | BCP 47 tag | language where it differs from the element around it |
| `dir` | `rtl`, `ltr` | direction of the paragraph, words or table |
| `spellcheck` | `false` | Word's mark for text that is not checked |
| `aria-label` | text | alternative text; on `aim-html` the one-line description |
| `data-look` | words of `table_looks` | which conditional parts of the table style this table uses |
| `colspan` | 2 to 63 | grid columns covered |
| `rowspan` | 2 to 65534 | rows covered |
| `data-shape` | name of a preset shape, or `watermark` | outline of a figure, as Word names it (`rect`, `roundRect`, `line`); `watermark` in a header is Word's watermark |
| `data-chart` | words | kind of chart; form fixed in a later step |
| `data-field` | a field code | instruction of a field |
| `data-lock` | `field`, `content`, `control`, `both` | `field`: the field is not updated. On a control: its content, its frame or both may not be changed |
| `data-gallery` | text | the Word gallery a contents list came from |
| `data-name` | text | Word's name of a bookmark inside one block |
| `data-sym` | font name, space, four hexadecimal digits | character of a symbol font; the element holds its Unicode twin |
| `data-keep` | `k` and a number | key of the kept thing in `aim-source` |
| `data-kind` | words | what the kept thing is (`smart-art`, `ole-object`, `activex`) |
| `href` | address | target; always the last attribute but for `title` and `data-` |
| `title` | text | text shown when the pointer rests on a link |
| `data-show` | words of `ref_shows` | what a cross-reference shows |
| `data-to` | an `aim-range` id | the bookmark meant, when it is no single element |
| `value` | text | value stored for an option when it is not its text |
| `role` | `img` | fixed on a picture |
| `width` | `<size>` on `svg`, pixels elsewhere | size |
| `height` | `<size>` on `svg`, pixels elsewhere | size |
| `viewBox` | four numbers of up to nine digits before the point | size of the picture in pixels; on an `svg` in the text the part that is shown |
| `display` | `block` | an equation on its own line |
| `preserveAspectRatio` | `none` | stretched out of proportion |
| `name` | text | name of a person as Word has it, of a bookmark, or of a property in the head |
| `model` | model identifier | this person is an agent |
| `kind` | see the kinds | kind of change or range |
| `base` | a change id | this change works on the result of that one |
| `group` | a word of lower-case letters, digits and hyphens | changes that belong together |
| `in` | an address, or a change id | block, cell or flow in which something happens |
| `of` | an address or a style | the thing as a whole |
| `as` | `p`, `h1` to `h6`, the class of a style, `none` | the style that a paragraph or table gets in a format change; `p` is plain, `none` a table without a style |
| `from` | a change id | these inserted words were moved from the words that change deletes |
| `after` | an address | what the new or moved thing follows; left out: first place |
| `on` | text | quoted words; with an address that counts and no other quote, the first words of what it names |
| `n` | number from 1, of up to nine digits | which occurrence of the quoted words is meant; only when there are several |
| `pos` | number of characters from 0, of up to nine digits | a point where there are no words to quote |
| `to` | an address | last block of a range |
| `end` | text | quoted words with which a range ends; with an address in `to` that counts, the first words of what it names |
| `end-n` | number from 1, of up to nine digits | which occurrence of `end` |
| `end-pos` | number of characters from 0, of up to nine digits | point of the end where there are no words to quote |
| `was` | text | the words a range once covered |
| `by` | a person id | author |
| `at` | `YYYY-MM-DDThh:mmZ`, seconds when not zero; a day that exists | time in UTC; left out when a Word file has none |
| `why` | text | reason, one sentence that stands alone |
| `re` | a comment id | answer to that comment |
| `done` | no value | resolved |

Attributes of form controls:

| Attribute | Value | Meaning |
| --- | --- | --- |
| `data-control` | kinds of control | this is a form control |
| `data-options` | a datalist id | its options |
| `data-title` | text | its title |
| `data-tag` | text | its tag for programs |
| `data-empty` | no value | nothing is filled in; the text is a prompt |
| `data-date` | `YYYY-MM-DD`; a day that exists | date behind the text |
| `data-format` | Word date picture | how the date is shown |
| `data-check` | two characters with a space | marks for on and off, when not ☒ and ☐ |

**Patterns.** The whole value fits. On `svg` in the text `width` and `height` are a `<size>` of A.5, on the `svg` of the pictures `0`. Dates and times are days that exist.

```text
lang: [A-Za-z]{2,3}(-[A-Za-z0-9]{2,8})*
dir: rtl|ltr
spellcheck: false
colspan: [2-9]|[1-5]\d|6[0-3]
rowspan: [2-9]|[1-9]\d{1,3}|[1-5]\d{4}|6[0-4]\d{3}|65[0-4]\d\d|655[0-2]\d|6553[0-4]
data-lock: field|content|control|both
data-sym: [^\"]+ [0-9a-f]{4}
data-keep: k[1-9]\d{0,8}
role: img
width: [1-9]\d{0,8}
height: [1-9]\d{0,8}
viewBox: (?:(?:0|-?(?:[1-9]\d{0,8}(?:\.\d{0,2}[1-9])?|\.\d{0,2}[1-9])) ){2}(?:[1-9]\d{0,8}(?:\.\d{0,2}[1-9])?|\.\d{0,2}[1-9]) (?:[1-9]\d{0,8}(?:\.\d{0,2}[1-9])?|\.\d{0,2}[1-9])
display: block
preserveAspectRatio: none
name: [^\n]+
group: [a-z][a-z0-9-]*
n: [1-9]\d{0,8}
pos: 0|[1-9]\d{0,8}
end-n: [1-9]\d{0,8}
end-pos: 0|[1-9]\d{0,8}
at: \d{4}-(?:0[1-9]|1[0-2])-(?:0[1-9]|[12]\d|3[01])T(?:[01]\d|2[0-3]):[0-5]\d(?::(?!00)[0-5]\d)?Z
data-date: \d{4}-(?:0[1-9]|1[0-2])-(?:0[1-9]|[12]\d|3[01])
data-check: \S \S
```

### A.4 Order of attributes

| On | First, in this order |
| --- | --- |
| `html` | `lang`, `dir`, `data-aim` |
| `meta` | `charset`, `name`, `http-equiv`, `content` |
| `script`; `style` | `type`, `data-hash`; `id`, `data-of` |
| elements in a flow and in the text | `id`, `class`, `style`, `lang`, `dir` |
| `a` | `id`, `class`, `style`, `lang`, `href`, `title`, `data-show`, `data-to` |
| `svg` and what is in it | `id`, `style`, `role`, `aria-label`, `width`, `height`, `viewBox`, `preserveAspectRatio`, `href` |
| `aim-person`, `aim-change`, `aim-comment`, `aim-range` | `id`, `kind`, `name`, `model`, `re`, `base`, `group`, `in`, `of`, `as`, `from`, `after`, `on`, `n`, `pos`, `to`, `end`, `end-n`, `end-pos`, `was`, `class`, `style`, `dir`, `data-look`, `data-field`, `data-lock`, `data-control`, `data-options`, `data-title`, `data-tag`, `data-empty`, `data-date`, `data-format`, `data-check`, `by`, `at`, `why`, `done` |

The others follow by name, those of form controls last in the order of A.3.

### A.5 Values

The patterns are regular expressions that fit the whole value. `[^\W\d_A-Z]` is a letter of any script that is not a capital of A to Z.

| Name | Pattern | Meaning |
| --- | --- | --- |
| length | `(?:0\|(?:[1-9]\d{0,4}(?:\.(?:[1-9]\|\d5))?\|\.(?:[1-9]\|\d5))pt)` | points below 100,000, in steps of .05 (Word's twentieth); no zero before the dot or at the end; `0` without unit |
| signed | `(?:0\|-?(?:[1-9]\d{0,4}(?:\.(?:[1-9]\|\d5))?\|\.(?:[1-9]\|\d5))pt)` | a length that may be negative |
| size | `(?:[1-9]\d{0,4}(?:\.\d?[1-9])?\|\.\d?[1-9])pt` | points below 100,000, in steps of .01 (pictures and boxes) |
| half | `[1-9]\d{0,3}(?:\.5)?pt` | font size in half points, below 10,000 |
| number | `(?:[1-9]\d?(?:\.\d{0,3}[1-9])?\|\.\d{0,3}[1-9])` | plain number |
| integer | `(?:0\|[1-9]\d{0,4})` | whole number from 0 to 99,999 |
| colour | `#[0-9a-f]{6}` | `#` and six lower-case hexadecimal digits |
| line | `(?:none\|(?:[1-9]\d?(?:\.(?:125\|25\|375\|5\|625\|75\|875))?\|\.(?:125\|25\|375\|5\|625\|75\|875))pt (?:solid\|dotted\|dashed\|double)(?: #[0-9a-f]{6})?)` | `none`, or width in eighths of a point below 100, `solid`, `dotted`, `dashed` or `double`, and a colour; without a colour it is automatic |
| family | `(?:"(?:[^"\\<\x00-\x1f]\|\\["\\]\|\\3c )*"\|[A-Za-z][A-Za-z0-9-]*)` | one font name, in double quotes unless it is one word of ASCII letters, digits and hyphens |
| string | `"(?:[^"\\<\x00-\x1f]\|\\["\\]\|\\3c )*"` | text in double quotes; inside, `\"`, `\\` and, for `<`, `\3c ` with its space, so that no text can close the style element |
| style | `[^\W\d_A-Z][^\W_A-Z]*(?:-[^\W_A-Z]+)*` | `p`, `h1` to `h6` or the class of a style |
| name | `[^\W\d_A-Z][^\W_A-Z]*(?:-[^\W_A-Z]+)*` | lower-case letters, digits and single hyphens, first a letter |

### A.6 Properties

The order of this table is the order of declarations. **CSS** says how a browser gets it: `same` means that the CSS property of this name does what Word does, `engine` that tools make rules for browsers from it, `no` that browsers do not show it. **Stands on**: **text** is short for the rules `p` and `h1` to `h6`, all kinds of styles and looks, paragraphs, `span`, `a`, `td`, parts of `@table` and levels of `@list`; **paragraphs** for the rules `p` and `h1` to `h6`, paragraph styles, looks, paragraphs, and parts of `@table`.

**Names and kinds of rules**

| Property | Value | In Word | CSS | Inherits | When not said | Stands on |
| --- | --- | --- | --- | --- | --- | --- |
| `--name` | string | exact name of the style, when the class does not give it | no |  |  | part `all` of `@table`, paragraph style, character style |
| `--on` | `text` | this is a character style | no |  |  | character style |
| `--look` | `1` | no style: direct formatting used in several places | no |  |  | look |
| `--based-on` | style, `none` | parent style; never changes a look. Left out: p or the heading element, Default Paragraph Font, or Normal Table, according to kind; none means no parent | no |  |  | part `all` of `@table`, paragraph style, character style |
| `--link` | style | the paragraph style this character style is linked to | no |  |  | character style |
| `--next` | style | style of the paragraph typed after this one. Left out: `p` for `h1` to `h6`, else the same style | no |  |  | paragraph style |

**Document settings (rule `main`)**

| Property | Value | In Word | CSS | Inherits | When not said | Stands on |
| --- | --- | --- | --- | --- | --- | --- |
| `--layout` | `11`, `12`, `14`, `15` | layout mode (Word 2003, 2007, 2010, 2013 and later) | no |  | 15 | rule `main` |
| `--tab` | length | default tab stops | engine |  | 36pt | rule `main` |
| `--add-space` | `on`, `off` | space after a paragraph and before the next one add up, instead of the larger one counting | no |  | off | rule `main` |
| `--track` | `on`, `off` | changes are being tracked | no |  | off | rule `main` |
| `--odd-even` | `on`, `off` | even pages use their own headers and footers | no |  | off | rule `main` |
| `--hyphen-zone` | length | hyphenation zone (layout modes before 15) | no |  | 18pt | rule `main` |
| `--hyphen-limit` | whole number | most hyphenated lines in a row, `0` for no limit | no |  | 0 | rule `main` |
| `--hyphen-caps` | `on`, `off` | words in capitals may be hyphenated | no |  | on | rule `main` |

**Paper (rules `@page`)**

| Property | Value | In Word | CSS | Inherits | When not said | Stands on |
| --- | --- | --- | --- | --- | --- | --- |
| `size` | name, name `landscape`, or width and height | page size and orientation | same |  | A4 | rules `@page` |

**Levels of a list**

| Property | Value | In Word | CSS | Inherits | When not said | Stands on |
| --- | --- | --- | --- | --- | --- | --- |
| `--text` | string | the number with `%1` to `%9` for the levels, or the bullet | engine |  |  | level of `@list` |
| `--kind` | kind of number | number format. Left out: `decimal` when the text has a `%`, else `bullet` | engine |  |  | level of `@list` |
| `--start` | whole number | first number | engine |  | 1 | level of `@list` |
| `--restart` | `none`, or a level | the level starts again only after that level or a higher one, or never. Left out: after any higher level | engine |  |  | level of `@list` |
| `--follow` | `space`, `none` | what stands after the number. Left out: a tab | engine |  |  | level of `@list` |
| `--number-align` | `center`, `right` | side of the number. Left out: left | engine |  |  | level of `@list` |
| `--legal` | `1` | all levels of the number are shown as decimals | engine |  |  | level of `@list` |
| `--sym` | font name, four hexadecimal digits | the bullet is this character of a symbol font; `--text` is its Unicode twin | no |  |  | level of `@list` |

**Characters**

| Property | Value | In Word | CSS | Inherits | When not said | Stands on |
| --- | --- | --- | --- | --- | --- | --- |
| `font-family` | font name | font (ASCII and other Latin text) | same | yes | "Times New Roman" | **text** |
| `--font-high` | font name | font for non-ASCII Latin text (`hAnsi`), when it differs | no | yes |  | **text** |
| `--font-east` | font name | font for East Asian text | no | yes |  | **text** |
| `--complex` | `bold` or `normal`, `italic` or `upright`, size, font name | values for complex scripts (Arabic, Hebrew) where they differ from the others | no | yes |  | **text** |
| `font-size` | size in half points | font size | same | yes | 10pt | **text** |
| `font-weight` | `bold`, `normal` | bold | same | yes | normal | **text** |
| `font-style` | `italic`, `normal` | italic | same | yes | normal | **text** |
| `--underline` | `none`, or an underline kind, with an optional colour | underline; without a colour it uses the text colour | engine | yes | none | **text** |
| `--strike` | `none`, `single`, `double` | strike-through | engine | yes | none | **text** |
| `color` | colour, `canvastext` | font colour; `canvastext` is Word's automatic colour | same | yes | canvastext | **text** |
| `background` | colour, `none` | shading of words, paragraphs, cells, tables, boxes | same |  | none | **paragraphs**, part `all` of `@table`, character style, `span`, `a`, `td`, `figure` |
| `--highlight` | one of the 16 names of A.10, `none` | Word's highlight, over the shading | engine |  |  | character style, look, `span`, `a` |
| `text-transform` | `uppercase`, `none` | all capitals | same | yes | none | **text** |
| `font-variant` | `small-caps`, `normal` | small capitals | same | yes | normal | **text** |
| `vertical-align` | text: `super`, `sub`, `baseline`, length; cell or box: `top`, `middle`, `bottom` | text: superscript, subscript, raised or lowered. Cell and box: place of the content | same |  | baseline, `top` | character style, look, `span`, `a`, `td`, part of `@table`, `figure` |
| `letter-spacing` | length, `normal` | character spacing | same | yes | normal | **text** |
| `--scale` | percent | width of the characters | no | yes | 100% | **text** |
| `--fit` | length | text fitted to this width | no |  |  | `span`, `a` |
| `--kern` | size, `none` | pairs are kerned from this font size on | engine | yes | none | **text** |
| `display` | `none`, `inline` | hidden text | same |  | inline | character style, look, `span`, `a`, `p`, `h1` to `h6` in the document, paragraph style |
| `--lang` | BCP 47 tag | language of a style (on elements: `lang`) | no | yes |  | rules `p`, `h1` to `h6`, paragraph style, character style, look |
| `--proof` | `off` | text of a style is not checked (on elements: `spellcheck`) | no | yes |  | rules `p`, `h1` to `h6`, paragraph style, character style, look |
| `direction` | `rtl`, `ltr` | right to left in a style (on elements: `dir`); on a page setup: columns run from the right | same | yes | ltr | rules `p`, `h1` to `h6`, paragraph style, character style, look, rules `@page` |

**Paragraphs**

| Property | Value | In Word | CSS | Inherits | When not said | Stands on |
| --- | --- | --- | --- | --- | --- | --- |
| `--line` | number, `exact` length, `min` length | line spacing: times the font's own line height, exactly, at least | engine | yes | 1 | **paragraphs**, `td`, `table`; in a style rule: part `all` |
| `margin` | `0`, or above `0`, or above `0` below; `@page`: one to four lengths | space before and after together. Between two paragraphs the larger one counts, as in CSS; `@page`: page margins: top, right, bottom, left | same |  | 0 | **paragraphs**, rules `@page` |
| `margin-top` | length | space before alone | same |  | 0 | **paragraphs** |
| `margin-bottom` | length | space after alone | same |  | 0 | **paragraphs** |
| `--auto-space` | `before`, `after`, `both`, `none` | space set by Word (14pt) | engine |  | none | **paragraphs** |
| `--contextual` | `1`, `0` | no space between paragraphs of the same style | engine |  | 0 | **paragraphs** |
| `text-align` | `left`, `center`, `right`, `justify` | alignment | same | yes | left | **paragraphs**, `td`, `table`; in a style rule: part `all` |
| `--align` | paragraph: `distribute`, `thai`, `kashida-low`, `kashida-medium`, `kashida-high`; table: `center`, `right` | alignments CSS lacks; place of a table | engine |  |  | **paragraphs**, `td`, `table`; in a style rule: part `all` |
| `padding-left` | length | paragraph and list level: indent on the left. Cell and table: cell margin | same |  | 0 | **paragraphs**, level of `@list`, `td`, `table`; in a style rule: part `all`, `figure` |
| `padding-right` | length | the same on the right | same |  | 0 | **paragraphs**, level of `@list`, `td`, `table`; in a style rule: part `all`, `figure` |
| `text-indent` | length | first line; negative: hanging | same |  | 0 | **paragraphs**, level of `@list` |
| `margin-left` | length; on a paragraph only negative or `0` | paragraph: negative indent. Table: indent | same |  | 0 | **paragraphs**, `table`; in a style rule: part `all` |
| `margin-right` | negative length or `0` | negative indent on the right | same |  | 0 | **paragraphs** |
| `border` | line | all lines. On `table` and in a part of a table style also those between the cells | same |  | none | **paragraphs**, part `all` of `@table`, `span`, `a`, character style, `td`, `figure`, rules `@page` |
| `border-top` | line | line above | same |  | none | **paragraphs**, `td`, `table`; in a style rule: part `all`, `figure`, rules `@page` |
| `border-right` | line | line right | same |  | none | **paragraphs**, `td`, `table`; in a style rule: part `all`, `figure`, rules `@page` |
| `border-bottom` | line | line below | same |  | none | **paragraphs**, `td`, `table`; in a style rule: part `all`, `figure`, rules `@page` |
| `border-left` | line | line left | same |  | none | **paragraphs**, `td`, `table`; in a style rule: part `all`, `figure`, rules `@page` |
| `--border-between` | line | line between paragraphs with the same borders | engine |  | none | **paragraphs** |
| `--border-bar` | line | line beside the paragraph | engine |  | none | **paragraphs** |
| `--border-gap` | one to four lengths | space between border and text | engine |  | 1pt 4pt | **paragraphs** |
| `--border-kind` | Word's name in lower case with hyphens | kind of line or page art that CSS lacks (`dot-dash`, `thin-thick-small-gap`, `wave`, `apples`) | no |  |  | **paragraphs**, part `all` of `@table`, `span`, `a`, character style, `td`, `figure`, rules `@page` |
| `break-before` | `page`, `auto` | page break before | same |  | auto | **paragraphs** |
| `break-after` | `avoid`, `auto` | keep with next | same |  | auto | **paragraphs** |
| `break-inside` | `avoid`, `auto` | keep lines together; the row may not break | same |  | auto | **paragraphs**, `tr` |
| `--widow-control` | `off`, `on` | no single lines at a page break | engine |  | on | **paragraphs** |
| `--outline` | `1` to `9`, `none` | outline level | no |  | `none`; `h1` to `h6`: 1 to 6 | **paragraphs** |
| `--list` | list, level; list`/`instance, level; `none` | numbering: definition, instance, level | engine |  | none | rules `p`, `h1` to `h6`, paragraph style, look, `p`, `h1` to `h6` in the document |
| `--tabs` | place, alignment, leader; or `clear` place; with commas | tab stops, added to those of weaker rules | no |  |  | **paragraphs**, level of `@list` |
| `hyphens` | `auto`, `manual` | `main`: automatic hyphenation. Paragraph: `manual` switches it off | same | yes | manual | **paragraphs**, rule `main` |
| `--line-number` | `off`, `on` | the lines are not counted | no |  | on | **paragraphs** |
| `--run-in` | `1` | the next paragraph goes on in the same line (style separator) | engine |  |  | **paragraphs** |

**Tables, rows, cells**

| Property | Value | In Word | CSS | Inherits | When not said | Stands on |
| --- | --- | --- | --- | --- | --- | --- |
| `width` | size, percent, `auto` | width of a table, cell, column, box or frame | same |  | auto | `table`; in a style rule: part `all`, `td`, `col`, `figure`, rules `p`, `h1` to `h6`, `p`, `h1` to `h6` in the document, `aim-html` |
| `table-layout` | `fixed`, `auto` | fixed column widths | same |  | auto | `table`; in a style rule: part `all`, part of `@table` |
| `padding` | one to four lengths | cell margins, or the space inside a box | same |  | 0 | `td`, part of `@table`, `table`; in a style rule: part `all`, `figure` |
| `padding-top` | length | cell margin above | same |  | 0 | `td`, part of `@table`, `table`; in a style rule: part `all`, `figure` |
| `padding-bottom` | length | cell margin below | same |  | 0 | `td`, part of `@table`, `table`; in a style rule: part `all`, `figure` |
| `--inside-h` | line | lines between rows | engine |  | none | part of `@table`, `table`; in a style rule: part `all` |
| `--inside-v` | line | lines between columns | engine |  | none | part of `@table`, `table`; in a style rule: part `all` |
| `--height` | `min` or `exact` length | row height | engine |  |  | `tr` |
| `--before` | whole number | grid columns left out before the first cell | engine |  |  | `tr` |
| `--after` | whole number | grid columns left out after the last cell | engine |  |  | `tr` |
| `writing-mode` | `vertical-rl`, `sideways-lr`, `horizontal-tb` | text turned down, turned up | same |  | horizontal-tb | `td`, part of `@table` |
| `--band-rows` | whole number | rows in a band | engine |  | 1 | part of `@table` |
| `--band-columns` | whole number | columns in a band | engine |  | 1 | part of `@table` |

**Boxes, pictures and floating things**

| Property | Value | In Word | CSS | Inherits | When not said | Stands on |
| --- | --- | --- | --- | --- | --- | --- |
| `height` | size, `auto` | height of a box or frame | same |  | auto | `figure`, `p`, `h1` to `h6` in the document, rules `p`, `h1` to `h6`, `aim-html` |
| `--at` | origin across and place, origin down and place | position of a floating thing | engine |  |  | `figure`, `table`; in a style rule: part `all`, `p`, `h1` to `h6` in the document, `aim-html` |
| `--wrap` | `square`, `tight`, `through` or `top-bottom`, distances, side; `behind`; `front` | text wrapping | engine |  | front | `figure`, `table`; in a style rule: part `all`, `p`, `h1` to `h6` in the document, `aim-html` |
| `z-index` | whole number | stacking order among floating things | same |  |  | `figure` |
| `--turn` | 0 to 359.99 | degrees clockwise | engine |  |  | `svg` in the text, `figure` |
| `--flip` | `h`, `v`, `both` | mirrored | engine |  |  | `svg` in the text, `figure` |

**Pages (rules `@page`) and section breaks**

| Property | Value | In Word | CSS | Inherits | When not said | Stands on |
| --- | --- | --- | --- | --- | --- | --- |
| `--header` | id of a part, `none`, `inherit` | header on pages without a special one | no |  | none | rules `@page` |
| `--header-first` | id of a part, `none`, `inherit` | header on the first page of the section | no |  | none | rules `@page` |
| `--header-even` | id of a part, `none`, `inherit` | header on even pages | no |  | none | rules `@page` |
| `--footer` | id of a part, `none`, `inherit` | footer on pages without a special one | no |  | none | rules `@page` |
| `--footer-first` | id of a part, `none`, `inherit` | footer on the first page of the section | no |  | none | rules `@page` |
| `--footer-even` | id of a part, `none`, `inherit` | footer on even pages | no |  | none | rules `@page` |
| `--first-page` | `on`, `off` | the first page of the section uses its own header and footer | no |  | off | rules `@page` |
| `--header-at` | length | header from the edge of the page | no |  | 36pt | rules `@page` |
| `--footer-at` | length | footer from the edge of the page | no |  | 36pt | rules `@page` |
| `--columns` | number, gap, `line`; or width, gap, width and so on, `line` | newspaper columns; the gap left out is 36pt | no |  | 1 | rules `@page` |
| `--page-number` | kind of number | format of page numbers | no |  | decimal | rules `@page` |
| `--page-start` | whole number | first page number of the section; never taken from `@page` by another page setup | no |  |  | rules `@page` |
| `--line-numbers` | every how many, `from`, `gap`, and `page`, `section` or `continuous` | line numbers in the margin | no |  |  | rules `@page` |
| `--border-at` | `page` or `text`, then one to four lengths | what the page border is measured from, and how far | no |  | text 24pt | rules `@page` |
| `--grid` | `lines`, `chars` or `snap-chars`, line pitch, character pitch | document grid | no |  |  | rules `@page` |
| `--break` | `continuous`, `even-page`, `odd-page`, `column` | where the section starts. Left out: on the next page | engine |  |  | `hr.section` |

**Patterns.** The value of each property fits its pattern as a whole. `<length>` and the other names in angle brackets are the values of A.5.

```text
--name: <string>
--on: text
--look: 1
--based-on: <style>|none
--link: <style>
--next: <style>
--layout: 11|12|14|15
--tab: <length>
--add-space: on|off
--track: on|off
--odd-even: on|off
--hyphen-zone: <length>
--hyphen-limit: <integer>
--hyphen-caps: on|off
size: (?:A3|A4|A5|B4|B5|Letter|Legal)(?: landscape)?|<length> <length>
--text: <string>
--kind: decimal|lower-alpha|upper-alpha|lower-roman|upper-roman|leading-zero|ordinal|cardinal-text|ordinal-text|bullet|none
--start: <integer>
--restart: none|[1-8]
--follow: space|none
--number-align: center|right
--legal: 1
--sym: <string> [0-9a-f]{4}
font-family: <family>
--font-high: <family>
--font-east: <family>
--complex: (?!$)(?:(?:bold|normal)(?: (?!$)|$))?(?:(?:italic|upright)(?: (?!$)|$))?(?:<half>(?: (?!$)|$))?(?:(?!(?:bold|normal|italic|upright)$)<family>)?
font-size: <half>
font-weight: bold|normal
font-style: italic|normal
--underline: none|(?:single|words|double|thick|dotted|thick-dotted|dashed|thick-dashed|long-dashed|thick-long-dashed|dot-dash|thick-dot-dash|dot-dot-dash|thick-dot-dot-dash|wave|thick-wave|double-wave)(?: <colour>)?
--strike: none|single|double
color: <colour>|canvastext
background: <colour>|none
--highlight: none|black|blue|cyan|green|magenta|red|yellow|white|dark-blue|dark-cyan|dark-green|dark-magenta|dark-red|dark-yellow|dark-gray|light-gray
text-transform: uppercase|none
font-variant: small-caps|normal
vertical-align: super|sub|baseline|<signed>|top|middle|bottom
letter-spacing: <signed>|normal
--scale: [1-9]\d{0,2}%
--fit: <length>
--kern: <half>|none
display: none|inline
--lang: [A-Za-z]{2,3}(?:-[A-Za-z0-9]{2,8})*
--proof: off
direction: rtl|ltr
--line: <number>|exact <length>|min <length>
margin: 0|<length> 0|<length> 0 <length>
margin-top: <length>
margin-bottom: <length>
--auto-space: before|after|both|none
--contextual: 1|0
text-align: left|center|right|justify
--align: distribute|kashida-low|kashida-medium|kashida-high|thai|center|right
padding-left: <length>
padding-right: <length>
text-indent: <signed>
margin-left: <signed>
margin-right: 0|-<length>
border: <line>
border-top: <line>
border-right: <line>
border-bottom: <line>
border-left: <line>
--border-between: <line>
--border-bar: <line>
--border-gap: <length>(?: <length>){0,3}
--border-kind: <name>
break-before: page|auto
break-after: avoid|auto
break-inside: avoid|auto
--widow-control: off|on
--outline: [1-9]|none
--list: <name>(?:/<name>)? [1-9]|none
--tabs: (?:<signed> (?:left|center|right|decimal|bar)(?: (?:dot|hyphen|underscore|heavy|middle-dot))?|clear <signed>)(?:, (?:<signed> (?:left|center|right|decimal|bar)(?: (?:dot|hyphen|underscore|heavy|middle-dot))?|clear <signed>))*
hyphens: auto|manual
--line-number: off|on
--run-in: 1
width: <size>|(?:[1-9]\d{0,2}(?:\.[1-9])?|\.[1-9])%|auto
table-layout: fixed|auto
padding: <length>(?: <length>){0,3}
padding-top: <length>
padding-bottom: <length>
--inside-h: <line>
--inside-v: <line>
--height: (?:min|exact) <length>
--before: [1-9]\d?
--after: [1-9]\d?
writing-mode: vertical-rl|sideways-lr|horizontal-tb
--band-rows: [1-9]\d?
--band-columns: [1-9]\d?
height: <size>|auto
--at: (?:column|page|margin|character|left-margin|right-margin|inside-margin|outside-margin) (?:<signed>|left|center|right|inside|outside), (?:paragraph|line|page|margin|top-margin|bottom-margin|inside-margin|outside-margin) (?:<signed>|top|center|bottom|inside|outside)
--wrap: (?:square|tight|through|top-bottom)(?: <length>){0,4}(?: (?:left|right|largest))?|behind|front
z-index: [1-9]\d{0,9}
--turn: 0|(?:[1-9]\d?|[12]\d\d|3[0-5]\d)(?:\.\d?[1-9])?|\.\d?[1-9]
--flip: h|v|both
--header: (?:hd|ft)[1-9]\d{0,8}|none|inherit
--header-first: (?:hd|ft)[1-9]\d{0,8}|none|inherit
--header-even: (?:hd|ft)[1-9]\d{0,8}|none|inherit
--footer: (?:hd|ft)[1-9]\d{0,8}|none|inherit
--footer-first: (?:hd|ft)[1-9]\d{0,8}|none|inherit
--footer-even: (?:hd|ft)[1-9]\d{0,8}|none|inherit
--first-page: on|off
--header-at: <length>
--footer-at: <length>
--columns: [1-9]\d?(?: <length>)?(?: line)?|<length>(?: <length> <length>)+(?: line)?
--page-number: decimal|lower-roman|upper-roman|lower-alpha|upper-alpha|number-in-dash
--page-start: <integer>
--line-numbers: [1-9]\d{0,2}(?: from <integer>)?(?: gap <length>)?(?: (?:page|section|continuous))?
--border-at: (?:page|text)(?: <length>){1,4}
--grid: (?:lines|chars|snap-chars) <length>(?: <signed>)?
--break: continuous|even-page|odd-page|column
margin in @page: <length>(?: <length>){0,3}
```

### A.7 Properties of a cell

| On `td` it belongs to | Properties |
| --- | --- |
| the cell | `width`, `padding`, `padding-top`, `padding-right`, `padding-bottom`, `padding-left`, `border`, `border-top`, `border-right`, `border-bottom`, `border-left`, `--border-kind`, `background`, `vertical-align`, `writing-mode` |
| its one paragraph | `text-align`, `--align`, `--line` |
| the text of that paragraph | `font-family`, `--font-high`, `--font-east`, `--complex`, `font-size`, `font-weight`, `font-style`, `--underline`, `--strike`, `color`, `text-transform`, `font-variant`, `letter-spacing`, `--scale`, `--kern` |

### A.8 Parts of a table style

In the order in which they apply, the later over the earlier.

| Part | In Word | Cells |
| --- | --- | --- |
| `all` | `wholeTable` | every cell |
| `odd-rows` | `band1Horz` | first, third band of rows |
| `even-rows` | `band2Horz` | second, fourth band of rows |
| `odd-columns` | `band1Vert` | first, third band of columns |
| `even-columns` | `band2Vert` | second, fourth band of columns |
| `first-column` | `firstCol` | first column |
| `last-column` | `lastCol` | last column |
| `first-row` | `firstRow` | first row |
| `last-row` | `lastRow` | last row |
| `top-left` | `nwCell` | corner cell |
| `top-right` | `neCell` | corner cell |
| `bottom-left` | `swCell` | corner cell |
| `bottom-right` | `seCell` | corner cell |

| Word in `data-look` | In `w:tblLook` | Switches on |
| --- | --- | --- |
| `first-row` | `firstRow` | `first-row` |
| `last-row` | `lastRow` | `last-row` |
| `first-column` | `firstColumn` | `first-column` |
| `last-column` | `lastColumn` | `last-column` |
| `banded-rows` | `noHBand off` | `odd-rows`, `even-rows` |
| `banded-columns` | `noVBand off` | `odd-columns`, `even-columns` |

### A.9 Built-in style names

Classes whose name in Word is not the class with capital letters, and the others that Word brings along.

`title` Title, `subtitle` Subtitle, `heading-7` heading 7, `heading-8` heading 8, `heading-9` heading 9, `caption` caption, `quote` Quote, `intense-quote` Intense Quote, `list-paragraph` List Paragraph, `list-bullet` List Bullet, `list-number` List Number, `no-spacing` No Spacing, `body-text` Body Text, `plain-text` Plain Text, `header` header, `footer` footer, `page-number` page number, `line-number` line number, `footnote-text` footnote text, `footnote-reference` footnote reference, `endnote-text` endnote text, `endnote-reference` endnote reference, `annotation-text` annotation text, `annotation-reference` annotation reference, `balloon-text` Balloon Text, `hyperlink` Hyperlink, `followed-hyperlink` FollowedHyperlink, `strong` Strong, `emphasis` Emphasis, `placeholder-text` Placeholder Text, `toc-heading` TOC Heading, `toc-1` toc 1, `toc-2` toc 2, `toc-3` toc 3, `toc-4` toc 4, `toc-5` toc 5, `toc-6` toc 6, `toc-7` toc 7, `toc-8` toc 8, `toc-9` toc 9, `table-of-figures` table of figures, `table-of-authorities` table of authorities, `toa-heading` toa heading, `index-heading` index heading, `index-1` index 1, `index-2` index 2, `index-3` index 3, `index-4` index 4, `index-5` index 5, `index-6` index 6, `index-7` index 7, `index-8` index 8, `index-9` index 9, `bibliography` Bibliography, `table-grid` Table Grid, `normal-table` Normal Table.

Words that are never the class of a style: `ref`, `fn`, `en`, `plain`, `section`, `page`, `column`, `clear`, `chart`, `p`, `h1`, `h2`, `h3`, `h4`, `h5`, `h6`.

### A.10 Page sizes and highlight colours

| Size | Width and height in points |
| --- | --- |
| A3 | 841.9 by 1190.55 |
| A4 | 595.3 by 841.9 |
| A5 | 419.55 by 595.3 |
| B4 | 708.65 by 1000.65 |
| B5 | 498.9 by 708.65 |
| Letter | 612 by 792 |
| Legal | 612 by 1008 |

Highlight colours: black `#000000`, blue `#0000ff`, cyan `#00ffff`, green `#00ff00`, magenta `#ff00ff`, red `#ff0000`, yellow `#ffff00`, white `#ffffff`, dark-blue `#000080`, dark-cyan `#008080`, dark-green `#008000`, dark-magenta `#800080`, dark-red `#800000`, dark-yellow `#808000`, dark-gray `#808080`, light-gray `#c0c0c0`.

### A.11 Fields

| Field | Result | Meaning | Switches |
| --- | --- | --- | --- |
| PAGE | computed | page number | `\*` |
| NUMPAGES | computed | number of pages | `\*` |
| SECTION | computed | number of the section | `\*` |
| SECTIONPAGES | computed | pages in the section | `\*` |
| SEQ | computed | running number of a kind (captions) | `\n` `\c` `\r` `\s` `\h` `\*` |
| STYLEREF | computed | text or number of the nearest paragraph in a style | `\n` `\w` `\r` `\p` `\l` `\t` |
| TOC | computed | contents, table of figures; on `nav` | `\o` `\h` `\z` `\u` `\t` `\c` `\n` `\p` `\b` `\f` `\l` `\w` |
| INDEX | computed | index; on `nav` | `\c` `\e` `\h` `\l` `\r` |
| XE | computed | index entry; shows nothing | `\b` `\i` `\t` `\r` |
| TOA | computed | table of authorities; on `nav` | `\c` `\h` `\p` `\e` `\f` |
| TA | computed | entry for a table of authorities; shows nothing | `\l` `\s` `\c` `\b` `\i` |
| TC | computed | contents entry; shows nothing | `\f` `\l` `\n` |
| DATE | computed | today | `\@` |
| TIME | computed | now | `\@` |
| CREATEDATE | computed | date of creation | `\@` |
| SAVEDATE | computed | date of the last save | `\@` |
| PRINTDATE | stored | date of the last print | `\@` |
| TITLE | computed | title of the document | `\*` |
| AUTHOR | computed | author | `\*` |
| SUBJECT | computed | subject | `\*` |
| KEYWORDS | computed | keywords | `\*` |
| FILENAME | computed | name of the file | `\p` `\*` |
| NUMWORDS | computed | number of words | `\*` `\#` |
| NUMCHARS | computed | number of characters | `\*` `\#` |
| LASTSAVEDBY | stored | who saved last | `\*` |
| DOCPROPERTY | computed | a property of the document | `\*` |
| DOCVARIABLE | stored | a variable of the document | `\*` |
| CITATION | stored | citation of a source | `\p` `\v` `\f` `\s` `\n` `\t` `\y` `\l` `\m` |
| BIBLIOGRAPHY | stored | list of sources; on `nav` | `\l` `\f` `\m` |
| IF | stored | one of two texts | `\*` |
| = | stored | a formula | `\#` `\*` |
| QUOTE | stored | literal text | `\*` |
| SET | stored | sets a bookmark; shows nothing |  |
| ASK | stored | asks for a bookmark's text; shows nothing | `\d` `\o` |
| FILLIN | stored | asks for a text | `\d` `\o` |
| COMPARE | stored | 1 or 0 |  |
| MERGEFIELD | stored | a column of the merge data | `\b` `\f` `\m` `\v` |
| ADDRESSBLOCK | stored | address in a mail merge |  |
| GREETINGLINE | stored | salutation in a mail merge |  |
| NEXT | stored | next record of a mail merge |  |
| ADDIN | stored | data of an add-in, such as a reference manager |  |
| INCLUDETEXT | stored | text from another file; never fetched |  |
| INCLUDEPICTURE | stored | picture from another place; never fetched |  |
| LINK | stored | linked object; never fetched |  |

Written as links instead:

| Field | Written | As a field only with one of these switches |
| --- | --- | --- |
| REF | `<a class="ref">` | `\t` `\d` `\f` `\*` |
| PAGEREF | `<a class="ref" data-show="page">` | `\*` |
| NOTEREF | `<a class="ref">` to the note | `\*` |
| HYPERLINK | `<a href>` |  |

`\* MERGEFORMAT` is not carried: a tool that computes a result again keeps its look. `\h` is not either, since a reference in `.aim` is always a link.

### A.12 References and form controls

| `data-show` | In Word | Shows |
| --- | --- | --- |
| (left out) | `REF \r` | number, without the higher numbers that the reference stands under itself; for a note its number (NOTEREF) |
| `number-full` | `REF \w` | number with all higher levels |
| `number-here` | `REF \n` | number as the paragraph shows it, no higher level added |
| `text` | `REF` | the words |
| `page` | `PAGEREF` | page number |
| `above` | `REF \p` | `above` or `below`; alone, or after one of the others |
| `mark` | `NOTEREF \f` | number of a note, set like its mark |

| `data-control` | In Word | Meaning |
| --- | --- | --- |
| `text` | w:text | plain text |
| `rich` | w:richText | text with formatting |
| `check` | w14:checkbox | check box; its state is its text |
| `list` | w:dropDownList | one of the options |
| `combo` | w:comboBox | one of the options or other text |
| `date` | w:date | date |
| `picture` | w:picture | picture |
| `group` | w:group | part whose frame is fixed |
| `repeat` | w15:repeatingSection | part that can be repeated |
| `repeat-item` | w15:repeatingSectionItem | one repetition |
| `gallery` | w:docPartObj | building block; `data-title` names the gallery |
| `form-text` | w:ffData, FORMTEXT | old form field: text |
| `form-check` | w:ffData, FORMCHECKBOX | old form field: check box |
| `form-list` | w:ffData, FORMDROPDOWN | old form field: list |

### A.13 Kinds of change and range

What an entry names decides what else it may have; the first row whose **Needs** are there holds (`P020`, `R008`). Every `aim-change` may have `id`, `kind`, `base`, `group`, `by`, `at`, `why`.

| `kind` of a change | In Word | Needs | May have | Content |
| --- | --- | --- | --- | --- |
| (words) | w:ins, w:del in a paragraph | `in` | `n`, `pos`, `on`, `from` | quoted words with `<del>` and `<ins>`; the notes of inserted marks |
| `add` | w:ins on a paragraph mark, w:trPr/w:ins, w:cellIns |  | `in`, `after`, `on` | the new blocks; rows, cells and columns inside a `<table>` |
| `delete` | w:del on a paragraph mark, w:trPr/w:del, w:cellDel | `of` | `on`, `to`, `end` | nothing |
| `move` | w:moveFrom, w:moveTo | `of` | `to`, `in`, `after` | nothing |
| `join` | w:del on a paragraph mark alone; w:cellMerge | `of` | `on`, `to`, `end` | nothing |
| `split` | w:ins on a paragraph mark alone | `in` | `on`, `n`, `pos` | one empty block with the id, class and style of the second part; before it another without id when the first part changes too |
| `format` | w:rPrChange, w:pPrChange, w:tblPrChange, w:trPrChange, w:tcPrChange, w:sectPrChange, w:numberingChange | `of` | `on`, `as`, `class`, `style`, `dir`, `data-look` | nothing; with `in` the quoted words with their new marks |
| `format` | w:rPrChange, w:pPrChange, w:tblPrChange, w:trPrChange, w:tcPrChange, w:sectPrChange, w:numberingChange | `in` | `n` | nothing; with `in` the quoted words with their new marks |

Every `aim-comment` has `id`, `by`, `at`, every `aim-range` `id`, `kind` and what its kind needs:

| Element | Needs | May have |
| --- | --- | --- |
| `aim-comment` | `re` |  |
| `aim-comment` | `of` | `on`, `to`, `end`, `done` |
| `aim-comment` | `in` | `on`, `n`, `pos`, `to`, `end`, `end-n`, `end-pos`, `was`, `done` |
| `aim-range` | `of` | `on`, `to`, `end` |
| `aim-range` | `in` | `on`, `n`, `pos`, `to`, `end`, `end-n`, `end-pos`, `was` |

| `kind` of a range | In Word | Needs |
| --- | --- | --- |
| `bookmark` | w:bookmarkStart, w:bookmarkEnd | name |
| `control` | w:sdt around blocks, or across words | data-control and its attributes |
| `field` | w:fldChar over several blocks | data-field, data-lock |

### A.14 Events

| `kind` | Fields | May have | Changes the document |
| --- | --- | --- | --- |
| `direct_edit` | `seq`, `kind`, `t`, `by`, `batch`, `action`, `target` | `before`, `after`, `line`, `anchor`, `from`, `to`, `origin`, `why`, `source` | yes |
| `resolution` | `seq`, `kind`, `t`, `by`, `batch`, `change`, `decision` | `proposed`, `tweaked`, `action`, `target`, `before`, `after`, `line`, `anchor`, `from`, `to`, `base`, `why`, `source`, `reopens` | when accepted or reopened |
| `checkpoint` | `seq`, `kind`, `t`, `label`, `doc_hash` | `changes_hash` | no |
| `baseline` | `seq`, `kind`, `t`, `label`, `doc_hash` | `changes_hash`, `by`, `why`, `snapshot`, `source`, `converter`, `units` | no, it is the origin |
| `upgrade` | `seq`, `kind`, `t`, `from`, `doc_hash`, `file_hash` | `ids`, `by` | no |

| Field | Is | Meaning |
| --- | --- | --- |
| `seq` | number | place in the history, from 1 |
| `kind` | text | kind of event |
| `t` | time | when, in UTC |
| `by` | text | a person id |
| `batch` | text | events of one intention share it |
| `action` | text | what happened to the target |
| `target` | text | what it happened to |
| `before` | text | the lines of the target before, with an LF between them |
| `after` | text | the lines after |
| `line` | number | first line that changed, from 1 |
| `anchor` | object | `in`: the part; `after`: the target before it, or `null` |
| `from` | object or text | the anchor before a move; in `upgrade` the old version |
| `to` | object | the anchor after a move |
| `origin` | text | what caused the edit |
| `why` | text | reason |
| `source` | any | where it came from: in a `baseline` after an import `name` and `sha256` of the file |
| `change` | text | id of the settled change |
| `decision` | text | how it was settled |
| `proposed` | text | the element of the change |
| `tweaked` | true | what went in is not what was proposed |
| `base` | object | `before` and `after`: the element of a pending base that this change was accepted into |
| `label` | text | name of a state |
| `doc_hash` | hash | hash of the document at this point |
| `changes_hash` | hash | hash of the pending changes at this point |
| `snapshot` | list | the lines that the hash covers |
| `converter` | text | program and version that made the import |
| `units` | list | pairs of target and the first 16 digits of the hash of its lines |
| `file_hash` | hash | hash of the file before the upgrade |
| `ids` | object | old ids and their new ones |
| `reopens` | number | sequence of the first event of the decision taken back |

| `action` | Holds | Undone by |
| --- | --- | --- |
| `add` | after, anchor | remove it |
| `modify` | before, after; line | put `before` back |
| `delete` | before, anchor | put it back at the anchor |
| `move` | from, to | move it back |

| `target` | Is |
| --- | --- |
| a block id | a direct child of `main` with everything in it |
| hd1, ft1 | a header or footer |
| a comment or range id, the id of a datalist | that entry |
| aim:head | the title and the properties of the document, one per line |
| aim:styles | the lines between the tags of `<style id="styles">` |
| aim:html | the open tag of `html` |
| aim:source | the hash of the kept parts |

`decision` is `accepted`, `rejected`, `reopened`. `origin` is `user`, `undo`, `redo`, `reconcile`, `follow`; left out, it is `user`. A `reopened` decision requires `reopens` and has no action.

### A.15 Security lists

Types of `script`: `application/aim-meta+json`, `application/aim-history+jsonl`, `application/aim-embeddings+jsonl`, `application/aim-source`.

Schemes of links: `https`, `http`, `mailto`, `tel`, `ftp`, `file`; or a path without one.

Pictures: `image/png`, `image/jpeg`, `image/gif`, `image/webp`, `image/bmp`, `image/svg+xml`.

Elements of a drawing: `g`, `path`, `rect`, `circle`, `ellipse`, `line`, `polyline`, `polygon`, `text`, `tspan`, `defs`, `linearGradient`, `radialGradient`, `stop`, `clipPath`, `image`, `use`, `title`.

Attributes of a drawing: `id`, `class`, `x`, `y`, `dx`, `dy`, `x1`, `y1`, `x2`, `y2`, `cx`, `cy`, `r`, `rx`, `ry`, `width`, `height`, `d`, `points`, `transform`, `viewBox`, `preserveAspectRatio`, `fill`, `fill-opacity`, `fill-rule`, `stroke`, `stroke-width`, `stroke-dasharray`, `stroke-linecap`, `stroke-linejoin`, `stroke-opacity`, `opacity`, `offset`, `stop-color`, `stop-opacity`, `gradientUnits`, `gradientTransform`, `clip-path`, `clip-rule`, `font-family`, `font-size`, `font-weight`, `font-style`, `text-anchor`, `dominant-baseline`, `href`, `role`, `aria-label`, `aria-hidden`.

Elements of a formula: `mrow`, `mi`, `mn`, `mo`, `mtext`, `ms`, `mspace`, `mfrac`, `msqrt`, `mroot`, `msub`, `msup`, `msubsup`, `munder`, `mover`, `munderover`, `mmultiscripts`, `mprescripts`, `mtable`, `mtr`, `mtd`, `mstyle`, `mpadded`, `mphantom`, `merror`.

Their attributes: `accent`, `accentunder`, `columnspan`, `depth`, `dir`, `displaystyle`, `fence`, `form`, `height`, `largeop`, `linethickness`, `lspace`, `mathbackground`, `mathcolor`, `mathsize`, `mathvariant`, `maxsize`, `minsize`, `movablelimits`, `rowspan`, `rspace`, `scriptlevel`, `separator`, `stretchy`, `symmetric`, `voffset`, `width`.

Elements of an HTML block; in its `svg` those of a drawing: `div`, `span`, `p`, `h1`, `h2`, `h3`, `h4`, `h5`, `h6`, `ul`, `ol`, `li`, `dl`, `dt`, `dd`, `table`, `caption`, `colgroup`, `col`, `thead`, `tbody`, `tfoot`, `tr`, `th`, `td`, `b`, `i`, `u`, `s`, `strong`, `em`, `small`, `sub`, `sup`, `code`, `pre`, `blockquote`, `br`, `hr`, `figure`, `figcaption`, `section`, `header`, `footer`, `img`, `svg`, `style`.

Attributes of an HTML block, besides those of a drawing: `class`, `id`, `style`, `title`, `lang`, `dir`, `role`, `aria-label`, `aria-hidden`, `colspan`, `rowspan`, `scope`, `src`, `alt`, `width`, `height`, `start`.

Rules with `@` in the CSS of an HTML block: `media`, `supports`, `container`, `keyframes`.

Functions in it: `url`, `var`, `calc`, `min`, `max`, `clamp`, `rgb`, `rgba`, `hsl`, `hsla`, `hwb`, `lab`, `lch`, `oklab`, `oklch`, `color-mix`, `linear-gradient`, `radial-gradient`, `conic-gradient`, `repeating-linear-gradient`, `repeating-radial-gradient`, `repeating-conic-gradient`, `translate`, `translatex`, `translatey`, `rotate`, `scale`, `scalex`, `scaley`, `skew`, `skewx`, `skewy`, `matrix`, `repeat`, `minmax`, `fit-content`, `cubic-bezier`, `steps`, `circle`, `ellipse`, `polygon`, `inset`, `path`, `blur`, `brightness`, `contrast`, `drop-shadow`, `grayscale`, `hue-rotate`, `invert`, `opacity`, `saturate`, `sepia`, `counter`, `counters`, `attr`, `not`, `is`, `where`, `has`, `nth-child`, `nth-last-child`, `nth-of-type`, `nth-last-of-type`, `lang`, `dir`.

| Limit on | Is |
| --- | --- |
| elements in a file | 2 million |
| characters in a block | 4 million |
| file | 256 MiB |
| picture | 64 MiB decoded |
| pixels of a picture | 100 million |
| aim-source | 128 MiB decoded |
| one kept part | 512 MiB unpacked |
| all kept parts | 2 GiB unpacked |
| number of kept parts | 20,000 |
| elements inside each other | 128 |
| tables inside each other | 20 |
| columns of a table | 63, as in Word |
| changes that build on each other | 100 |
| HTML block | 1 MiB |
| history line | 16 MiB |

### A.16 Kinds of rules

| Rule | How many | Holds | In Word |
| --- | --- | --- | --- |
| `main{…}` | one, first | document settings | settings.xml |
| `@page{…}` | one | page setup of the first section, and what others do not state | w:sectPr |
| `@page name{…}` | one per further page setup | what differs from `@page` | w:sectPr |
| `@list name{ 1{…} … 9{…} }` | one per list definition | one line per level | w:abstractNum |
| `@list name/instance{…}` | when an instance differs | the levels, with what differs | w:num with w:lvlOverride |
| `p{…} h1{…} … h6{…}` | one each | Normal, Heading 1 to 6 | w:style, w:docDefaults |
| `.name{…}` | one per style | paragraph style | w:style type paragraph |
| `.name{--on:text;…}` | one per style | character style | w:style type character |
| `.name{--look:1;…}` | one per look | direct formatting used in several places | w:pPr, w:rPr, w:tcPr |
| `@table name{ all{…} … }` | one per style | one line per part | w:style type table |
| `a,b,c{…}` | any number, before the single rules of its kind | values that several rules share |  |

### A.17 Rules of the checker

Codes marked `new` came with 0.6; `changed` ones mean something else than in 0.5; the others kept their meaning.

| Code | Level | Reports |  |
| --- | --- | --- | --- |
| C001 | error | not in canonical form |  |
| C002 | error | self-closing tag on an HTML element |  |
| H001 | warning | no history |  |
| H002 | error | history line that cannot be read |  |
| H003 | error | event that violates its field table, has fields its action does not use, or settles a change without saying which (`proposed`) |  |
| H004 | warning | history starts above 1 (pruned) |  |
| H005 | error | history line that is not canonical JSON |  |
| H006 | error | the history does not lead to this document, or says something else about a pending change than a later event |  |
| H007 | warning | `baseline` after other events: what stands before it can be read, not replayed | changed |
| H008 | error | baseline whose state does not have its hash |  |
| H009 | warning | history starts at 1 but does not explain where the document came from |  |
| H010 | error | first version in `aim-source` that does not match the baseline | new |
| H011 | warning | the pending changes are not those of the last checkpoint | new |
| K001 | error | `aim-source` cannot be read | new |
| K002 | error | `aim-source` does not have its hash | new |
| K003 | error | marker whose kept thing is missing | new |
| K004 | warning | kept thing without its marker | new |
| M001 | warning | summary out of date |  |
| M002 | warning | embedding out of date or without a block |  |
| M003 | error | cache that cannot be read |  |
| M004 | error | outline cache with neither summary nor outline |  |
| M005 | warning | outline out of date |  |
| M006 | error | `aim-engine` is not what the document gives: other rules than the tools make | new |
| P001 | error | unexpected element in `aim-changes`, `aim-comments`, `aim-ranges` or `aim-people` |  |
| P002 | error | id of a change, comment or range that does not fit its pattern |  |
| P003 | error | unknown kind of change or range |  |
| P008 | error | change of something that does not exist |  |
| P009 | error | second pending deletion or format change of one thing, or of something in a range |  |
| P011 | error | `after` names nothing that is there |  |
| P013 | error | `at` is not a time in UTC |  |
| P014 | error | empty list part |  |
| P015 | error | changes that depend on each other in a circle |  |
| P018 | error | second pending move of one thing, or of the same words |  |
| P020 | error | change that states nothing, leaves out `as`, or holds what its kind does not allow | new |
| P021 | error | two changes of words, or two changes of their format, touch the same characters or insert at the same point | new |
| P022 | error | `base` names no pending change, or one that does not touch this place, or is missing where the place exists only in a pending change; or `from` names no deletion of words | new |
| P023 | error | added rows or cells outside a `table` | new |
| R001 | error | quoted words are not in the block | new |
| R002 | error | quoted words occur more than once and `n` does not say which, or `n` stands where they occur once | new |
| R003 | error | reference to something that does not exist | new |
| R004 | error | range that ends before it starts | new |
| R005 | warning | stored text of a reference or field is out of date | new |
| R006 | error | row, column, cell or block that does not exist | new |
| R007 | error | `by` of a change, a comment or an event names nobody in `aim-people` | new |
| R008 | error | place written in another way than the format writes it: an address that counts without the first words of what it names, `pos` or `end` where `on` can quote the words, `to` that repeats the beginning, attributes that do not go together (A.13) | new |
| S000 | error | the file does not parse, or an element is not closed where it must be |  |
| S001 | error | `html` has no `data-aim` |  |
| S002 | warning | the file declares a version this tool does not implement |  |
| S003 | error | the head lacks `<meta charset="utf-8">` |  |
| S004 | error | the head lacks a `title` |  |
| S005 | warning | no `aim-engine`: browsers show no numbers, line spacing or table styles |  |
| S006 | error | `aim-engine` was made by rules of a version this tool does not know, so nobody can check it |  |
| S007 | error | HTML comment |  |
| S008 | error | stray text between blocks, parts, rows or cells |  |
| S010 | error | script of an unknown type in the body |  |
| S011 | error | child of `body` that is no part of the file |  |
| S013 | error | a part of the file occurs twice |  |
| S014 | error | parts of the head or the body out of order |  |
| S015 | error | id that does not fit its pattern, or is reserved |  |
| S018 | error | id, or name of a bookmark, used twice |  |
| S028 | error | markup outside the `html` element |  |
| S029 | error | element not allowed in the head |  |
| S030 | error | more than one note for agents, or one with other words than the format gives it |  |
| S036 | warning | picture reference without an entry in `aim-assets` |  |
| S037 | error | picture that is not what its entry says: id, kind or size do not fit its bytes |  |
| S040 | error | a block, a row or an entry is not on one line of its own, or a line break stands inside it | new |
| S041 | error | text and blocks side by side | new |
| S042 | error | element not allowed in this place | new |
| S043 | error | direct child of `main` without an id | new |
| S044 | error | note without a mark, mark without a note, or note in the wrong place | new |
| S045 | error | a page setup names a header or footer that does not exist | new |
| S046 | warning | header or footer that no page setup names | new |
| S047 | error | the cells of a row do not fill the grid of the table, or reach out of its rows | new |
| S048 | error | id that the history has retired is used again | new |
| S049 | error | section break that names no page setup | new |
| S050 | error | malformed UTF-8, a byte order mark, or a character that the format does not allow: below U+0020 other than tab and line feed, or U+007F to U+009F | new |
| V002 | error | unknown element |  |
| V003 | error | attribute not allowed on this element, or a value it cannot have |  |
| V005 | error | a class or style name has no rule | new |
| V006 | error | malformed declaration |  |
| V007 | error | unknown property |  |
| V008 | error | value that does not fit the property |  |
| V009 | error | address of a kind that is not allowed |  |
| V013 | error | class on an element it does not apply to |  |
| V020 | error | unknown rule, list level or table part in the styles | new |
| V021 | error | selector that is not a list of single elements and single classes | new |
| V022 | error | rules out of order | new |
| V023 | error | property not allowed in this rule or on this element | new |
| V024 | error | `--list` names a list or level that is not defined | new |
| V025 | error | two looks on one element set the same property | new |
| V026 | error | a fact written in another way than the format writes it (`line-height`, `<strong>`, `font-weight:bold` on a span, a bookmark inside one block as a range); tools rewrite it | new |
| V027 | warning | rule that nothing uses | new |
| V028 | error | class that does not follow from the name of its style, a reserved class, or one name for two styles | new |
| V029 | error | unknown word in `data-look` | new |
| V030 | error | field that must be written as a link (REF, PAGEREF, NOTEREF, HYPERLINK) | new |
| V031 | error | malformed field code | new |
| V032 | warning | field code that is not in the table: kept, never computed | new |
| V033 | error | attributes of a form control that do not fit its kind | new |
| V034 | error | element that does not fit the outline level of its style | new |
| X001 | error | forbidden element |  |
| X002 | error | event handler |  |
| X003 | error | address that runs code or carries a page (`javascript:`, `vbscript:`, `data:`) |  |
| X004 | error | `script` that is not one of the four kinds of data, or stands anywhere but in the body |  |
| X005 | error | `style` element besides `styles` and `aim-engine` |  |
| X006 | error | `aim-engine` holds a selector, a property or words that the list of A.19 does not have there | changed |
| X007 | error | content policy missing or changed | new |
| X008 | error | HTML block with something outside its allow-list | new |
| X009 | error | drawing with something outside its allow-list | new |
| X010 | error | a limit is exceeded | new |
| X011 | error | `meta` that is not in the closed list | new |
| X012 | error | HTML block in a file without `aim-engine`: nothing keeps it in its box | new |

### A.18 Rules that ended with 0.5

Their codes are not used again.

| Code | Why |
| --- | --- |
| S027 | see S013 |
| V001 | see X009 |
| S012 | chunk and container are one thing now, a block |
| S016 | runs are gone |
| S017 | runs are gone |
| S019 | chunk and container are one thing now |
| S020 | slides stay in 0.5 |
| S021 | rows need no id |
| S022 | list items are paragraphs |
| S023 | rows and items need no id |
| S024 | see S042 |
| S025 | see S041 |
| S026 | slides stay in 0.5 |
| S031 | slides stay in 0.5 |
| S032 | one version, one grammar |
| S033 | one version, one grammar |
| S034 | one version, one grammar |
| V004 | see V005 |
| V010 | no theme block |
| V011 | no theme block |
| V012 | no theme block |
| P004 | see P008 |
| P005 | see P011 |
| P006 | see P020 |
| P007 | see P020 |
| P010 | changes state no id twice |
| P012 | `group` needs no target |
| P016 | see P011 |
| P017 | see S018 |
| D001 | no settings script |
| D002 | no settings script |
| D003 | see V008 |
| D004 | see V008 |
| D005 | no page-break element |
| D006 | no page-break element |

### A.19 Selectors in the rules for browsers

The rules of section 15 are read back against this list (`X006`), whatever made them. Before that, a selector with commas is taken apart, and `:where(a,b)::before` is read as `a::before` and `b::before`. Each one fits a pattern as a whole and sets only the properties named under it. A `<name>` in a pattern stands for the pattern at the end.

```text
the page
  :root|body
  sets: background color-scheme counter-reset margin
parts that are seen
  main|#page-parts|aim-changes|aim-comments
  sets: border-top box-sizing color counter-reset display font margin max-width padding
parts that are not
  aim-people|aim-ranges|aim-assets
  sets: display
titles of parts
  (?:header|footer|aim-changes|aim-comments)::before
  sets: color content display font
a change, a comment
  aim-change|aim-comment|aim-change\[style\]|aim-comment\[re\]
  sets: all display margin margin-left
the line above it, the reason below
  aim-change::before|aim-comment(?:\[on\]|\[re\])?::before|aim-change\[why\]::after
  sets: color content display font
the name of an author
  \[by=[a-z][a-z0-9]{1,2}\]
  sets: --who
paragraphs in them
  :is\(aim-(?:changes|comments)(?:,aim-comments)?\) :is\(<p>(?:,<p>)*\)
  sets: font margin padding text-indent
and no number before them
  :is\(aim-(?:changes|comments)(?:,aim-comments)?\) :is\(<p>(?:,<p>)*\)::before
  sets: content
words
  b|sup|sub|ins|del|nav a|a\.(?:ref|fn|en)(?::empty)?|a\[href\]:not\(\[class\]\)
  sets: background color counter-increment direction display font-family font-size font-style font-variant font-weight letter-spacing line-height text-align text-decoration text-transform vertical-align
the mark of a note
  a\.(?:fn|en):empty::after
  sets: content font-size line-height vertical-align
paragraphs, styles and looks
  <p>|\.<name>|<p>:where\(\.<name>\)
  sets: background color counter-increment counter-set direction display font font-family font-kerning font-size font-style font-variant font-weight hyphens letter-spacing line-height margin margin-bottom margin-left margin-right margin-top orphans overflow-wrap padding-bottom padding-left padding-right padding-top tab-size text-align text-decoration text-indent text-transform vertical-align white-space widows
one after another of the same style
  (?:<p>:not\(\[class\]\)|\.<name>)(?:\+|:has\(\+)(?:<p>:not\(\[class\]\)|\.<name>)\)?
  sets: margin-bottom margin-top
one-off looks
  <element>(?:\.<name>)*\[style=<string>\]
  sets: background color counter-increment counter-set direction display float font font-family font-kerning font-size font-style font-variant font-weight height hyphens letter-spacing line-height margin margin-bottom margin-left margin-right margin-top orphans overflow-wrap padding-bottom padding-left padding-right padding-top tab-size text-align text-decoration text-indent text-transform vertical-align white-space widows
the number of a paragraph
  (?:<p>|\.<name>|<p>(?:\.<name>)*\[style=<string>\])::before
  sets: background color content direction display font-family font-size font-style font-variant font-weight letter-spacing line-height min-width text-align text-decoration text-indent text-transform vertical-align
columns that a row leaves out
  tr(?:\.<name>)*\[style=<string>\]::before
  sets: content display
turned, mirrored, on the same page
  \[style\*=\"--(?:turn:|flip:[a-z]+|break:continuous)\"\]
  sets: break-before rotate scale
blocks
  figure|nav|aim-html|aim-keep|table|aside(?:\.en|:not\(\.en\))?|header|footer
  sets: background border-collapse border-left box-sizing color contain counter-increment counter-reset counter-set direction display font font-family font-kerning font-size font-style font-variant font-weight hyphens letter-spacing line-height margin margin-bottom margin-left margin-right margin-top orphans overflow overflow-wrap padding-bottom padding-left padding-right padding-top position tab-size text-align text-decoration text-indent text-transform vertical-align white-space widows
the number of a note
  aside(?:\.en|:not\(\.en\)|:has\(>p\))::before
  sets: content float font-size margin-right
cells
  td|(?:table(?:\.<name>|\[style=<string>\])(?:\[data-look~=[a-z-]+\]|:not\(\[data-look~=[a-z-]+\]\)|:not\(#<id>\)|:has\(>thead>tr:nth-child\((?:\d+n\+)?\d+\):last-child\)|:not\(:has\(>thead\)\))*>(?:\*>tr|:is\(thead,tbody:not\(thead\+\*\)\)>tr:first-child|tbody>tr:last-child(?::not\(tbody:not\(thead\+\*\)>:only-child\))?|(?:thead|tbody)>tr:nth-child\((?:\d+n\+)?\d+\)(?::not\(\[data-look~=[a-z-]+\]>(?:tbody>|\*>\*>):last-child\))?)>td(?::first-child|:last-child|:nth-child\((?:\d+n\+)?\d+\)(?::not\(\[data-look~=[a-z-]+\]>(?:tbody>|\*>\*>):last-child\))?)?|#<id>>(?:thead|tbody)>tr:nth-child\((?:\d+n\+)?\d+\)>td:nth-child\((?:\d+n\+)?\d+\))(?::has\(>p\)|>p)?
  sets: background border border-bottom border-left border-right border-top color counter-increment counter-set direction display font font-family font-kerning font-size font-style font-variant font-weight hyphens letter-spacing line-height margin margin-bottom margin-left margin-right margin-top orphans overflow-wrap padding padding-bottom padding-left padding-right padding-top tab-size text-align text-decoration text-indent text-transform vertical-align white-space widows writing-mode
paragraphs in cells
  p:where\((?:table(?:\.<name>|\[style=<string>\])(?:\[data-look~=[a-z-]+\]|:not\(\[data-look~=[a-z-]+\]\)|:not\(#<id>\)|:has\(>thead>tr:nth-child\((?:\d+n\+)?\d+\):last-child\)|:not\(:has\(>thead\)\))*>(?:\*>tr|:is\(thead,tbody:not\(thead\+\*\)\)>tr:first-child|tbody>tr:last-child(?::not\(tbody:not\(thead\+\*\)>:only-child\))?|(?:thead|tbody)>tr:nth-child\((?:\d+n\+)?\d+\)(?::not\(\[data-look~=[a-z-]+\]>(?:tbody>|\*>\*>):last-child\))?)>td(?::first-child|:last-child|:nth-child\((?:\d+n\+)?\d+\)(?::not\(\[data-look~=[a-z-]+\]>(?:tbody>|\*>\*>):last-child\))?)?|#<id>>(?:thead|tbody)>tr:nth-child\((?:\d+n\+)?\d+\)>td:nth-child\((?:\d+n\+)?\d+\))>\*\)
  sets: background color counter-increment counter-set direction display font font-family font-kerning font-size font-style font-variant font-weight hyphens letter-spacing line-height margin margin-bottom margin-left margin-right margin-top orphans overflow-wrap padding-bottom padding-left padding-right padding-top tab-size text-align text-decoration text-indent text-transform vertical-align white-space widows
cells and notes with blocks
  (?:td|aside):has\(>p,>h1,>h2,>h3,>table\)
  sets: white-space
an empty paragraph keeps its height
  (?:<p>|td):empty::after
  sets: content
breaks
  hr|p:has\(>br\.page\)|#<id>~\*
  sets: border border-top break-after break-before margin page
combined decorations
  <paint>(?:><paint>){0,128}
  sets: text-decoration
the line after a final nested table
  (?:<paint>>)*<paint>:has\(>table:last-child\)::after
  sets: content display font-size min-height

<p>: (?:p|h[1-6])
<id>: [a-z][a-z0-9]{3,63}
<name>: [^\W\d_A-Z][^\W_A-Z]*(?:-[^\W_A-Z]+)*
<string>: "(?:[^"\\\n]|\\(?:["\\]|[0-9a-f]{1,6} ))*"
<element>: (?:p|h[1-6]|table|tr|td|figure|nav|aim-html|aim-keep|span|a|svg|math|hr)
<paint>: (?:main|section|header|footer|figure|aside|nav|table|thead|tbody|tr|td|p|h[1-6]|span|a|b|i|u|s|sup|sub|aim-keep|aim-change|aim-comment|aim-changes|aim-comments)(?:\[class=<string>\])?(?:\[style=<string>\])?(?::nth-child\([1-9]\d*\))?
```

Around the rules stand at most `@media screen` and `@media print`, and `@counter-style aim-a` and `aim-A` with the 26 letters. Functions are `attr`, `calc`, `counter`, `max`, `var`. Strings stand in `content`, `font`, `font-family` and `--who` only; those of `content` are texts of the lists of this document or one of these: `"Header "`, `"Footer "`, `"Suggested changes"`, `"Comments"`, `" "`, `", "`, `" \u2013  "`, `" \u201c"`, `"\u201d"`, `"\t"`, `"\u00a0"`, `"\u200b"`; those of `--who` are names from `aim-people`. `display:none` is for the parts that are not seen, in print for what stands beside the text, and where a style of the document says it.
<!-- END tables -->

## Appendix B. Word features and their form

Every feature of Word that can be edited in `.aim`, with an example. The
numbers are those of the project's list of Word features. `⇥` stands for a tab
character. `scripts/v06.py tables` checks each example in a document made around
it. An example that is one block leaves its id out.

### B.1 Characters

| No. | In Word | In `.aim` | Example |
|---|---|---|---|
| A1 | `w:b`, `w:i`; `w:bCs`, `w:iCs` | `<b>`, `<i>`; in rules `font-weight`, `font-style`. Values for complex scripts only when they differ: `--complex` | `<b>5%</b> and <i>all</i>` |
| A2 | `w:u`, 18 kinds, colour | `<u>` for one line; else `--underline:KIND COLOUR` | `<span style="--underline:wave #c00000">twice</span>` |
| A3 | `w:strike`, `w:dstrike` | `<s>`; `--strike:double` | `<s>old</s> <span style="--strike:double">older</span>` |
| A4 | `w:rFonts` | `font-family` for Latin text, `--font-high` and `--font-east` when those differ, the font in `--complex`. A theme font is written by its name | `p{font-family:Calibri;--font-east:"MS Mincho";--complex:Arial}` |
| A5 | `w:sz`, `w:szCs` | `font-size` in half points; `--complex` when that size differs | `p{--complex:12pt;font-size:10.5pt}` |
| A6 | `w:color` | `color`; Word's automatic colour is `canvastext`. A theme colour is written as its value | `<span style="color:#c00000">late</span>` |
| A7 | `w:highlight`, `w:shd` on a run | `--highlight` with one of the 16 names; `background` with any colour. Patterns are kept | `<span style="--highlight:yellow">to be checked</span>` |
| A8 | `w:bdr` | `border` on the words | `<span style="border:.5pt solid">boxed</span>` |
| A9 | `w:vertAlign` | `<sup>`, `<sub>`; in a style `vertical-align` | `84 m<sup>2</sup>` |
| A10 | `w:position` | `vertical-align` with a length | `<span style="vertical-align:3pt">raised</span>` |
| A11 | `w:spacing`, `w:w`, `w:fitText` | `letter-spacing`, `--scale`, `--fit` | `<span style="letter-spacing:2pt;--scale:90%">wide</span>` |
| A12 | `w:kern` | `--kern:14pt`: pairs are kerned from this size on | `h1{--kern:14pt}` |
| A13 | `w:caps`, `w:smallCaps` | `text-transform:uppercase`, `font-variant:small-caps` | `<span style="font-variant:small-caps">Capitals</span>` |
| A14 | `w:vanish`, `w:specVanish` | `display:none`; a style separator is `--run-in:1` on the paragraph that ends without a line end **[designed here]**. `w:webHidden` is not carried: an exporter writes it into the lines of a contents list | `<span style="display:none">note to self</span>` |
| A18 | `w:sym` | `data-sym`, with the Unicode twin as text **[designed here]** | `<span data-sym="Wingdings f0fc">✓</span>` |
| A19 | `w:noBreakHyphen`, `w:softHyphen` | U+2011; `&shy;` | `A‑4, Schiff&shy;fahrt` |
| A20 | `w:lang`, `w:noProof` | `lang`, `spellcheck="false"`; in a style `--lang`, `--proof:off` | `<span lang="de-CH">Grüsse</span>` |

### B.2 Paragraphs

| No. | In Word | In `.aim` | Example |
|---|---|---|---|
| B1 | `w:jc` | `text-align`; `--align` for `distribute`, `thai` and the three kashida widths | `.quote{text-align:justify}` |
| B2 | `w:ind` | `padding-left`, `padding-right`, `text-indent` (negative: hanging); into the margin: negative `margin-left`, `margin-right`. Indents in characters become points | `<p style="padding-left:36pt;text-indent:-18pt">Hanging</p>` |
| B4 | `w:spacing`, `w:contextualSpacing` | `margin`, `--auto-space`, `--contextual:1` | `.list-bullet{margin:0 0 6pt;--contextual:1}` |
| B5 | `w:spacing@line` | `--line:1.15`, `--line:exact 14pt`, `--line:min 14pt` | `p{--line:1.15}` |
| B6 | `w:keepNext`, `w:keepLines`, `w:widowControl` | `break-after:avoid`, `break-inside:avoid`, `--widow-control:off` | `h1{break-after:avoid;break-inside:avoid}` |
| B7 | `w:pageBreakBefore` | `break-before:page` | `h1{break-before:page}` |
| B8 | `w:tabs`, `w:tab`, `w:defaultTabStop` | `--tabs`, a tab character, `main{--tab:36pt}` | `<p style="--tabs:96pt left, 260pt right">Frames⇥42⇥31,500</p>` |
| B9 | `w:tab@leader` | third word of a stop: `dot`, `hyphen`, `underscore`, `heavy`, `middle-dot` | `.toc-1{--tabs:22pt left, 433pt right dot}` |
| B11 | `w:pBdr` | `border`, `border-top` and so on, `--border-between`, `--border-bar`, `--border-gap`; a kind of line that CSS lacks in `--border-kind` | `.lead{border-bottom:.5pt solid #1f3864;--border-gap:4pt}` |
| B12 | `w:shd` | `background` | `.warning{background:#fff4e6}` |
| B13 | `w:outlineLvl` | the element for styles of level 1 to 6; else `--outline`. Whether a heading is folded is not carried | `.annex{--outline:1}` |
| B16 | `w:autoHyphenation`, `w:suppressAutoHyphens` | `main{hyphens:auto}`; `hyphens:manual` on a paragraph | `main{--hyphen-zone:21pt;--hyphen-limit:2;hyphens:auto}` |
| B18 | `w:br`, `w:cr` | `<br>` with the classes `page`, `column`, `clear` | `<p>Seestrasse 14<br>8002 Zürich</p>` |

### B.3 Styles and lists

| No. | In Word | In `.aim` | Example |
|---|---|---|---|
| C1 | paragraph styles, `w:basedOn`, `w:next` | `.name{…}` holding the differences from its element, or an empty declaration block | `.clause{}` |
| C2 | character styles, `w:link` | `--on:text`; `--link` | `.quote-text{--on:text;--link:quote;font-style:italic}` |
| C3 | `w:tblStylePr`, `w:tblLook` | parts of `@table`, `data-look`. `w:cnfStyle` is made again | `@table rates{ all{padding:0 5.4pt} first-row{font-weight:bold} }` |
| C5 | `w:customStyle` | the class, and `--name` when the class does not give the name back | `.agb-text{--name:"AGB-Text";font-size:9pt}` |
| C6 | `w:docDefaults` | part of the rule `p`; what is left out has the initial values of A.6 | `p{font-family:Calibri;font-size:11pt}` |
| C8 | `theme1.xml` | plain fonts and colours. The link to the theme stays in the kept parts and is used while the value is the imported one | `h1{color:#1f3864}` |
| D1 | `w:abstractNum`, `w:num`, `w:numPr` | `@list`, `--list` | `<p style="--list:bullet 1">data engineer</p>` |
| D2 | `w:lvlText`, `w:isLgl`, `w:multiLevelType` | `--text:"%1.%2"`, `--legal:1`; the type is made again | `@list legal{ 1{--text:"%1."} 2{--text:"%1.%2"} }` |
| D3 | `w:lvlOverride`, `w:startOverride`, `w:lvlRestart` | an instance with `--start`; `--restart`. Two numbers of one abstract number that go on counting are one instance | `@list legal/b{ 1{--start:3} }` |
| D4 | `w:suff`, `w:lvlJc` | `--follow:space` or `none`; `--number-align` | `@list plain{ 1{--text:"%1)";--follow:space;--number-align:right} }` |
| D5 | `w:numFmt` | `--kind`: `leading-zero`, `ordinal`, `cardinal-text`, `ordinal-text` | `@list steps{ 1{--text:"%1";--kind:leading-zero} }` |

### B.4 Tables

| No. | In Word | In `.aim` | Example |
|---|---|---|---|
| E1 | `w:tblGrid`, `w:tblW`, `w:tcW` | `<col style="width:80pt">`; `width` on the table in points, percent or `auto`; `width` on a cell only when it differs from its columns | `<table style="width:100%"><colgroup><col style="width:80pt"></colgroup><tr><td>a</td></tr></table>` |
| E2 | `w:tblLayout` | `table-layout:fixed` | `<table style="table-layout:fixed"><tr><td>a</td></tr></table>` |
| E3 | `w:gridSpan`, `w:vMerge`, `w:hMerge` | `colspan`, `rowspan`. Text in covered cells is kept | `<table><tr><td colspan="2">Quarter</td></tr><tr><td>Q1</td><td>Q2</td></tr></table>` |
| E4 | `w:tbl` in `w:tc` | a table in the flow of the cell, on the line of its row | `<table><tr><td><table><tr><td>Basel</td></tr></table></td></tr></table>` |
| E5 | `w:tblpPr`, `w:tblOverlap` | `--at`, `--wrap` on the table | `<table style="--at:column right, paragraph 0;--wrap:square 9pt"><tr><td>a</td></tr></table>` |
| E6 | `w:tblBorders`, `w:tcBorders` | `border` and its sides, `--inside-h`, `--inside-v`; on `td` its own | `<table style="border:.5pt solid #7f7f7f"><tr><td style="border-bottom:1.5pt solid">a</td></tr></table>` |
| E8 | `w:shd` in `w:tcPr` | `background` on `td`, or in a part | `<table><tr><td style="background:#d9e2f3">a</td></tr></table>` |
| E9 | `w:tblCellMar`, `w:tcMar` | `padding` on the table, in `all`, or on the cell | `<table style="padding:2pt 5.4pt"><tr><td style="padding:0">a</td></tr></table>` |
| E11 | `w:trHeight` | `--height:min 18pt`, `--height:exact 18pt` | `<table><tr style="--height:min 18pt"><td>a</td></tr></table>` |
| E12 | `w:tblHeader` | `<thead>` around the first rows | `<table><thead><tr><td>Service</td></tr></thead><tr><td>Support</td></tr></table>` |
| E13 | `w:cantSplit` | `break-inside:avoid` on the row | `<table><tr style="break-inside:avoid"><td>a</td></tr></table>` |
| E14 | `w:jc`, `w:tblInd` on a table | `--align`, `margin-left` | `<table style="--align:center"><tr><td>a</td></tr></table>` |
| E15 | `w:vAlign` | `vertical-align` on `td` | `<table><tr><td style="vertical-align:middle">a</td></tr></table>` |
| E16 | `w:textDirection` | `writing-mode:sideways-lr` (up), `vertical-rl` (down) | `<table><tr><td style="writing-mode:sideways-lr">Zürich</td></tr></table>` |

### B.5 Pages and notes

| No. | In Word | In `.aim` | Example |
|---|---|---|---|
| F1 | `w:pgSz`, `w:pgMar` | `size`, `margin`, `--header-at`, `--footer-at` | `@page{size:A4;margin:72pt 72pt 72pt 90pt;--header-at:35.4pt}` |
| F2 | `w:sectPr`, `w:type` | `<hr class="section NAME">`, `--break` | `<hr class="section wide" style="--break:continuous">` |
| F3 | `w:pgSz@orient` | `size:A4 landscape`, or width and height | `@page wide{size:A4 landscape}` |
| F4 | `w:cols` | `--columns:2 18pt line`; unequal ones as width, gap, width | `@page two{--columns:2 18pt line}` |
| F5 | `w:headerReference`, `w:footerReference` | `<header>` and `<footer>` in `page-parts`, named by the page setup | `@page{--header:hd1;--footer:none}` |
| F6 | `w:titlePg`, `w:evenAndOddHeaders` | `--first-page:on`, `main{--odd-even:on}`, and the parts for them | `@page{--header-first:hd1;--first-page:on}` |
| F7 | anything in a header | a flow like any other | `<header id="hd1"><p>Report⇥2026</p></header>` |
| F8 | `w:pgNumType` | `--page-number`, `--page-start`. Chapter numbers before the page number are kept | `@page body{--page-number:lower-roman;--page-start:1}` |
| F9 | `w:pgBorders` | `border` on the page setup, `--border-at`; page art by name in `--border-kind` **[designed here]** | `@page{border:.5pt solid #7f7f7f;--border-at:page 24pt}` |
| F10 | `w:lnNumType`, `w:suppressLineNumbers` | `--line-numbers`; `--line-number:off` on a paragraph | `@page notes{--line-numbers:5 gap 18pt page}` |
| F14 | watermark | a figure in the header with `data-shape="watermark"`, behind the text **[designed here]** | `<figure style="--at:margin center, margin center;--wrap:behind;--turn:315" data-shape="watermark"><p style="font-size:72pt;color:#c0c0c0">DRAFT</p></figure>` |
| G1 | `w:footnoteReference`, `footnotes.xml` | `<a class="fn">` and `<aside>` | `Payable on receipt.<a class="fn" href="#n3qa"></a>` |
| G2 | `w:endnoteReference`, `endnotes.xml` | the same with `class="en"` | `<aside id="n4en" class="en">See the report of 2024.</aside>` |

### B.6 Fields and references

| No. | In Word | In `.aim` | Example |
|---|---|---|---|
| H1 | `w:fldSimple`, `w:fldChar`, `w:instrText` | `data-field`; nested in braces; `data-lock="field"`; over several blocks a range | `<span data-field='IF {REF k2ma} > 200 "two parts" "at once"' data-lock="field">two parts</span>` |
| H2 | PAGE, NUMPAGES, SECTIONPAGES | fields | `Page <span data-field="PAGE">1</span> of <span data-field="NUMPAGES">2</span>` |
| H3 | TOC, its `w:sdt` and `_Toc` bookmarks | `<nav>` with links to the headings; `data-gallery` | `<nav data-field='TOC \o "1-3" \h'><p><a href="#k2ma">1⇥Services⇥1</a></p></nav>` |
| H4 | REF, PAGEREF, NOTEREF | `<a class="ref">`, `data-show`; a field only with `\t`, `\d`, `\f` or `\*` | `clause <a class="ref" href="#k2ma" data-show="number-full">1.2(b)</a>` |
| H5 | SEQ, `TOC \c` | a field in a paragraph of the style `caption`; `nav` with `TOC \c` | `Table <span data-field="SEQ Table">1</span>. Rates` |
| H6 | STYLEREF | a field with the class or element of the style | `<span data-field="STYLEREF h1 \n">1</span>` |
| H7 | `w:hyperlink`, HYPERLINK | `<a href>`, `title` for the tooltip; also `file:`, `ftp:` and paths | `<a href="https://example.com/terms" title="Terms">our terms</a>` |
| H8 | `w:bookmarkStart`, `w:bookmarkEnd` | `span` with id and `data-name` inside one block; else a range | `within <span id="b3xy" data-name="PaymentTerm">thirty (30) days</span>` |
| H9 | DATE, TIME, SAVEDATE, CREATEDATE, PRINTDATE | fields | `<span data-field='DATE \@ "d MMMM yyyy"'>28 December 2026</span>` |
| H10 | DOCPROPERTY, AUTHOR, TITLE, FILENAME, NUMWORDS, DOCVARIABLE | fields; the properties in the head **[designed here]** | `<span data-field='DOCPROPERTY "Version"'>4</span>` |
| H13 | XE, INDEX | an empty field at the word; `nav`. Switches of the entry are in the code | `The tide<span data-field='XE "Tide:range"'></span> is small` |
| H14 | TA, TOA | an empty field; `nav` | `BGE 140 III 86<span data-field='TA \s "BGE 140 III 86" \c 1'></span>` |
| H15 | CITATION, BIBLIOGRAPHY, `b:Sources` | fields with stored text; `nav`. The sources stay in the kept parts; their own form is fixed in a later step | `<span data-field="CITATION Bau24 \p 12">(Baumann 2024, p. 12)</span>` |

### B.7 Form controls

| No. | In Word | In `.aim` | Example |
|---|---|---|---|
| I1 | `w:sdt` with `w:text`, `w:richText` | `data-control` on a `span`, `tr` or `td`; around blocks a range | `<span data-control="text" data-title="Full name">Ada Berger</span>` |
| I2 | `w14:checkbox` | kind `check`; the text is the state | `<span data-control="check">☒</span> read` |
| I3 | `w:dropDownList`, `w:comboBox` | kinds `list` and `combo`, `data-options` | `<span data-control="list" data-options="terms">at once</span>` |
| I4 | `w:date` | kind `date`, `data-date`, `data-format` | `<span data-control="date" data-date="1987-05-14" data-format="d MMMM yyyy">14 May 1987</span>` |
| I7 | `w:docPartObj` | kind `gallery` with the gallery in `data-title`; on contents `data-gallery` | `<span data-control="gallery" data-title="Page Numbers"><span data-field="PAGE">1</span></span>` |
| I8 | `w:showingPlcHdr`, `w:tag`, `w:alias`, `w:lock` | `data-empty`, `data-tag`, `data-title`, `data-lock` | `<span data-lock="control" data-control="rich" data-tag="remarks" data-empty>Your remarks</span>` |
| I10 | `w:ffData` | kinds `form-text`, `form-check`, `form-list` **[designed here]** | `<span data-control="form-check">☐</span> member` |

### B.8 Comments and changes

| No. | In Word | In `.aim` | Example |
|---|---|---|---|
| J1 | `w:commentRangeStart`, `comments.xml` | `aim-comment` with a place | `<aim-comment id="m-1" in="k2ma" on="thirty (30) days" by="mk" at="2026-12-19T16:20Z">Can we make this 45?</aim-comment>` |
| J2 | `commentsExtended.xml`, `people.xml` | `re`, `done`, `aim-people` | `<aim-comment id="m-2" re="m-1" by="mk" at="2026-12-20T10:05Z">Yes.</aim-comment>` |
| J3 | `w:ins`, `w:del`, also on a paragraph mark | words; `add`, `delete`, `join`, `split` | `<aim-change id="c-1" in="k2ma" by="mk" at="2026-12-20T10:04Z">within <del>thirty (30)</del><ins>45</ins> days</aim-change>` |
| J4 | `w:moveFrom`, `w:moveTo` | blocks: `move`; words: two changes with `from` | `<aim-change id="c-2" kind="move" of="w9re" after="k2ma" by="mk" at="2026-12-20T10:04Z"></aim-change>` |
| J5 | `w:rPrChange`, `w:pPrChange`, `w:tblPrChange`, `w:trPrChange`, `w:tcPrChange`, `w:sectPrChange`, `w:numberingChange` | `format` with `of`, or with `in` for words. A change of numbering is a change of `--list` | `<aim-change id="c-3" kind="format" of="w9re" as="p" style="text-align:left" by="mk" at="2026-12-20T10:04Z"></aim-change>` |
| J6 | `w:ins`, `w:del` in `w:trPr`; `w:cellIns`, `w:cellDel`, `w:cellMerge` | `add` and `delete` with rows, columns, cells and their first words; `join` with `of` and `to` | `<aim-change id="c-4" kind="delete" of="t5cz r2" on="c" by="mk" at="2026-12-20T10:04Z"></aim-change>` |
| J9 | `w:trackRevisions` | `main{--track:on}` | `main{--track:on}` |

### B.9 Pictures, shapes, languages

| No. | In Word | In `.aim` | Example |
|---|---|---|---|
| K1 | `wp:inline`, `pic:pic` | `<svg role="img">` with `use` | `<svg role="img" aria-label="Logo" width="60pt" height="20pt"><use href="#img-ef1955"/></svg>` |
| K2 | `wp:anchor`, `wp:positionH`, `wp:positionV` | `figure` with `--at`: 8 origins across, 8 down | `<figure style="--at:page center, top-margin 12pt;--wrap:front"><p>Box</p></figure>` |
| K3 | `wp:wrapSquare`, `wp:wrapTight`, `wp:wrapThrough`, `wp:wrapTopAndBottom` | `--wrap`. The outline drawn by hand for tight text is kept | `<figure style="--at:column right, paragraph 0;--wrap:square 9pt left"><p>Box</p></figure>` |
| K4 | `wp:wrapNone`, `@behindDoc`, `@relativeHeight` | `--wrap:behind`, `--wrap:front`, `z-index` | `<figure style="--at:page 0, page 0;--wrap:behind;z-index:2"><p>Box</p></figure>` |
| K5 | `a:srcRect` | `viewBox` on `svg` and the size on `use`. A negative crop is a `viewBox` larger than the picture | `<svg role="img" aria-label="Peak" width="96pt" height="36pt" viewBox="20 30 240 90"><use width="320" height="200" href="#img-ef1955"/></svg>` |
| K7 | PNG, JPEG, GIF in `word/media` | a `symbol` in `aim-assets` with the same bytes | `<symbol id="img-ef1955" viewBox="0 0 1 1"><image width="1" height="1" href="data:image/gif;base64,R0lGODlhAQABAIAAAAAAAP///yH5BAEAAAAALAAAAAABAAEAAAIBRAA7"/></symbol>` |
| K11 | `wps:txbx`, `w:txbxContent` | a `figure` with paragraphs | `<figure style="border:.75pt solid;width:260pt;padding:6pt 9pt"><p>Monday to Friday</p></figure>` |
| K13 | `wps:wsp`, `a:prstGeom` | `figure` with `data-shape`. Adjusted, free and grouped shapes: form fixed in a later step | `<figure style="background:#eef3fa;width:90pt;height:30pt" data-shape="roundRect"><p>Start</p></figure>` |
| K18 | `c:chartSpace` | `figure.chart` with a table and a drawing; the words of `data-chart` are fixed in a later step | `<figure class="chart" data-chart="bar"><table><tr><td>2026</td><td>301</td></tr></table></figure>` |
| K24 | `wp:docPr@descr`, `a:hlinkClick` | `aria-label`; a link around the picture | `<a class="plain" href="https://example.com"><svg role="img" aria-label="Logo" width="60pt" height="20pt"><use href="#img-ef1955"/></svg></a>` |
| L1 | `m:oMath`, `m:oMathPara` | `<math>`, `<math display="block">`; which MathML stands for each structure is fixed in a later step | `<math><mi>A</mi><mo>=</mo><mi>π</mi><msup><mi>r</mi><mn>2</mn></msup></math>` |
| L3 | `w:bidi`, `w:rtl`, `w:bidiVisual` | `dir="rtl"` on paragraphs, words and tables; `direction` in styles and on a page setup. Indents say left and right as they are seen. Mixed cases: form fixed in a later step | `<p dir="rtl">مرحبا</p>` |

## Appendix C. Recommendations (informative)

- **Reasons that stand alone.** `why` is what a person reads first; it should
  say why without the change beside it.
- **Differences word by word.** A viewer should show a settled edit with the
  words that changed, computed from `before` and `after`.
- **Links into a document** from outside can use the id: `minutes.aim#n1of`.
- **Styles before one-offs.** When the same one-off occurs three times, a look
  or a style is shorter and easier to change.
- **What is planned**: the forms marked "in a later step" above, slides, the
  thirty or so features of Word that are kept but not edited today (drop caps,
  diagonal borders, embossed text and so on), fonts inside the file, signatures
  over the history.
