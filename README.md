# books-to-shortcuts

Add a folder of ebooks to **Apple Books**, give every book its own **Shortcuts** shortcut, and put a **Reminders** entry (book title + a link that opens the book) next to your to-do's. One command.

- Input: a folder with `.pdf` / `.epub` files
- Output: books in Apple Books, one numbered shortcut per book, one reminder per book with a clickable link
- Standard Python only, no packages to install
- Safe to re-run: it continues where it stopped

> **Scope: macOS only.** The script talks to Apple Books, the Shortcuts app and Reminders, and reads their local databases under `~/Library`. It does not run on Linux or Windows.

## Why this script

Apple Books has no "open this book from outside" link. A shortcut with the **Open Book** action does open a book, though, and a shortcut can be started from a URL: `shortcuts://run-shortcut?name=57`. A reminder can hold that URL, so a to-do list can double as a reading list: click the link in the reminder and the book opens in Books.

Doing this by hand for every book is slow: import the book, create a shortcut, pick the book in the *Open Book* action, copy the shortcut name into a reminder. This script does it for a whole folder at once.

## How it works

```
  folder with new books (.pdf / .epub)
              |
              v
  +---------------------+
  |     addbooks.py     |
  +---------------------+
     |
     | 1. open -a Books                      (broken files < 10 KB are skipped)
     v
  +---------------------+
  |     Apple Books     |  every book gets an internal ID
  +---------------------+
     |
     | 2. build "Open Book <ID>" shortcut, sign it, open it
     |    (you click "Add Shortcut" once per book)
     v
  +---------------------+
  |    Shortcuts app    |  shortcut "57" = Open Book -> <book>
  +---------------------+
     |
     | 3. shortcuts run "Add Book Reminder"  (book title + URL)
     v
  +--------------------------------------------------------------+
  |  Reminders app, list "Tasks"                                 |
  |    Book title                                                |
  |    URL: shortcuts://run-shortcut?name=57                     |
  +--------------------------------------------------------------+
     |
     | click the link
     v
  shortcut "57" runs  ->  the book opens in Apple Books
```

Step 3 uses a small helper shortcut, **Add Book Reminder**, because AppleScript cannot fill a reminder's **URL** field and a shortcut can. You create it once by hand (see below).

## Result

The reminders end up in the list you choose (default `Tasks`), each with the title and a link chip in the URL field:

![Reminders list with book titles and shortcuts:// links](docs/books_app.png)

## Requirements

- macOS with Apple Books, Shortcuts and Reminders, signed in to iCloud and online (signing a shortcut needs Apple's server)
- Python 3.8 or newer
- Apple Books opened at least once (so its library database exists)
- Terminal permissions, see [Permissions](#permissions)

## Install

```bash
git clone https://github.com/Avidei/books-to-shortcuts.git
cd books-to-shortcuts
python3 addbooks.py --help
```

There is nothing to `pip install`. To call it from any folder, make it a command:

```bash
mkdir -p ~/bin && cp addbooks.py ~/bin/addbooks && chmod +x ~/bin/addbooks
echo 'export PATH="$HOME/bin:$PATH"' >> ~/.zshrc && source ~/.zshrc
```

## One-time setup: create the helper shortcut by hand

**Do this before the first run.** Open the Shortcuts app, create a new shortcut and name it exactly `Add Book Reminder`:

![The Add Book Reminder helper shortcut](docs/shortcuts.png)

Add these actions in this order:

| # | Action | Settings |
|---|--------|----------|
| 1 | **Split Text** | *Shortcut Input* by *New Lines* |
| 2 | **Get Item from List** | *First Item* of *Split Text* |
| 3 | **Set Variable** | name it `Title` |
| 4 | **Get Item from List** | *Last Item* of *Split Text* |
| 5 | **Set Variable** | name it `URL` |
| 6 | **Add New Reminder** | title: variable `Title` · list: *Tasks* (or your own) · expand the action (**Show More**) and set **URL** to the variable `URL` |

Details that are easy to get wrong:

- In *Split Text*, click the blue **Text** placeholder and choose **Shortcut Input**. It is a variable, not an action you can search for.
- In *Add New Reminder* the title must be the **variable** `Title` (a chip with an orange `x`), not the placeholder word "Title". Otherwise every reminder is literally called "Title". Insert it with right-click → **Insert Variable** → **Title**.
- The *URL* field must also contain the **variable** `URL`, not typed text.
- Keep the actions in this order: `Set variable URL` has to come **before** *Add New Reminder*.
- The *Receive … input from Nowhere* line on top can stay as it is.
- Press ▶ once in the Shortcuts app and allow access to Reminders.

Test it from Terminal:

```bash
printf 'Test book\nshortcuts://run-shortcut?name=12' > /tmp/t.txt
shortcuts run "Add Book Reminder" -i /tmp/t.txt
```

A reminder called **Test book** should appear in your list, with `shortcuts://run-shortcut?name=12` as a link chip in the URL field. Delete it afterwards. A line like `NSKeyedArchiver warning: replacing existing value for key 'promptingBehaviour'` is harmless noise from the `shortcuts` tool.

If the helper is missing, the script stops before it changes anything and prints these steps. Use `--notes` to put the link into the reminder notes instead.

## Permissions

The script reads the Books and Shortcuts databases (read-only) in `~/Library`, which macOS protects.

- **Full Disk Access** for the app that runs the script: *System Settings → Privacy & Security → Full Disk Access*. Add **Terminal** (or **PyCharm**, iTerm, ...), then quit and reopen it. Without this you get `unable to open database file`.
- **Automation / Reminders** prompts ("Terminal wants to access Reminders", or to control Reminders / Shortcuts) can appear on first use. Allow them.

## Usage

Go to the folder with the new books and run:

```bash
cd ~/Downloads/new-books
addbooks --dry-run     # preview, changes nothing
addbooks               # do it
```

(or `python3 /path/to/addbooks.py ...` if you did not install it as a command; you can also pass the folder as an argument: `addbooks ~/Downloads/new-books`.)

What happens:

1. Every `.pdf` / `.epub` in the folder is opened in Apple Books. Files under 10 KB are skipped as broken.
2. The script waits until Books has registered them.
3. For every book in Books that has no shortcut yet, a shortcut is created with the next free number (`57`, `58`, ...). macOS shows an **Add Shortcut** window for each one: click it. Apple does not allow importing shortcuts silently.
4. After each shortcut appears, the reminder (title + link) is added.
5. Processed files are moved into a `_in_Books/` subfolder so a second run does not import them again.

### Options

| Option | What it does |
| --- | --- |
| `--dry-run` | Show what would happen, change nothing |
| `--list NAME` | Reminders list to use (default `Tasks`) |
| `--keep` | Do not move processed files into `_in_Books/` |
| `--no-reminders` | Create shortcuts only |
| `--notes` | Put the link into the reminder notes when the helper shortcut is missing |
| `--fix-urls` | Convert existing reminders that have the link in their notes, so it is in the URL field |
| `--rebuild` | Repair: delete reminders literally named "Title" and recreate them with the book names |
| `--from N` | Lowest shortcut number `--rebuild` may recreate (default `17`) |

### Interrupted run

Run the same command again. Books that are already in Books are not imported twice, books that already have a shortcut are skipped, and numbering continues after the highest number. If a run stopped between a shortcut and its reminder, add that one reminder by hand (title, URL `shortcuts://run-shortcut?name=<N>`) or use `--rebuild`.

## Files

| File | Purpose |
| --- | --- |
| `addbooks.py` | The script |
| `docs/books_app.png`, `docs/shortcuts.png` | Screenshots used in this README |
| `_in_Books/` | Created in your book folder: files that were already processed |

## Troubleshooting

- **`Helper shortcut ... not found`** → create `Add Book Reminder` (see above) or run with `--notes`.
- **`unable to open database file`** → give your terminal / PyCharm *Full Disk Access* and restart it. It works in Terminal but not in PyCharm? That is the same reason: each app has its own permission.
- **Reminders are all called "Title"** → in the helper, the *Add New Reminder* title is the placeholder text instead of the variable. Fix the helper, then run `addbooks --rebuild`.
- **`Signing failed ... NSURLErrorDomain error 500`** → Apple's signing server refused for a moment. The script retries automatically with growing pauses; if it still stops, wait 10-15 minutes and run it again.
- **`shortcuts run` prints `error 1`** → the helper does not exist yet, or it has never been run by hand and has no permission for Reminders. Run it once with ▶ in the Shortcuts app.
- **No reminder after clicking "Add Shortcut"** → the script waits up to 5 minutes for the shortcut to appear; if the window was closed, the book is retried on the next run.

## Caveats

- Deleting a shortcut while the book stays in Books makes the next run create a new shortcut (with a new number) for that book.
- The "already in Books" check compares file names with book titles. An epub whose metadata title differs from its file name can be imported twice.
- The script relies on the internal database layouts of Books and Shortcuts, which Apple can change in a macOS update.
- The reminder title comes from the title Books stores for the book (cleaned of `_` and a trailing `-safe`).

## Disclaimer

This is an unofficial tool and is not affiliated with Apple. It uses undocumented local data and may stop working after a macOS update.