
#!/usr/bin/env python3
"""
addbooks — run it in a folder with new books (.pdf / .epub):

  1. adds every book to Apple Books (skips broken files and ones already in Books)
  2. waits until Books has registered them
  3. for every book in Books without a shortcut: creates a Shortcuts-app shortcut
     named with the next number (57, 58, ...) containing one "Open Book" action
     — you click "Add Shortcut" once per book
  4. adds a reminder: book name + shortcuts://run-shortcut?name=<N>
  5. moves the processed files into a "_in_Books" subfolder so they aren't imported twice

Usage:
  cd ~/folder/with/new/books && python3 addbooks.py
  python3 addbooks.py /path/to/folder
Options:
  --dry-run        show what would happen, change nothing
  --list NAME      Reminders list (default: Tasks)
  --keep           don't move processed files into _in_Books
  --no-reminders   only shortcuts
If a shortcut named "Add Book Reminder" exists, it is used so the link lands in the
reminder's URL field; otherwise the link goes into the reminder notes (still clickable).
Safe to re-run: it always continues where it stopped.
"""
import argparse, glob, os, plistlib, re, shutil, sqlite3, subprocess, sys, tempfile, time, uuid
from urllib.parse import quote

HELPER = "Add Book Reminder"
DONE_DIR = "_in_Books"
MIN_SIZE = 10 * 1024
SC_DB = os.path.expanduser("~/Library/Shortcuts/Shortcuts.sqlite")
BK_GLOB = os.path.expanduser(
    "~/Library/Containers/com.apple.iBooksX/Data/Documents/BKLibrary/BKLibrary-*.sqlite")


# ---------------- data sources ----------------
def ro(path):
    return sqlite3.connect(f"file:{path}?mode=ro", uri=True)


def library_books():
    db = glob.glob(BK_GLOB)
    if not db:
        sys.exit("Apple Books library not found — open Books once and try again.")
    rows = ro(db[0]).execute(
        "select ZASSETID, ZTITLE from ZBKLIBRARYASSET "
        "where ZASSETID is not null and ZTITLE is not null and ZPATH is not null").fetchall()
    return dict(rows)


def books_with_shortcuts():
    ids = set()
    for (blob,) in ro(SC_DB).execute("select ZDATA from ZSHORTCUTACTIONS"):
        try:
            for a in plistlib.loads(blob):
                t = a.get("WFWorkflowActionParameters", {}).get("target")
                if isinstance(t, dict) and t.get("identifier"):
                    ids.add(t["identifier"])
        except Exception:
            pass
    return ids


def shortcut_names():
    out = subprocess.run(["shortcuts", "list"], capture_output=True, text=True).stdout
    return set(out.splitlines())


def norm(s):
    s = s.replace(" ", " ").lower()
    s = re.sub(r"-safe$", "", s)
    return re.sub(r"[\W_]+", "", s)


def clean(title):
    t = title.replace(" ", " ")
    t = re.sub(r"-safe$", "", t).replace("_", " ")
    return re.sub(r"\s+", " ", t).strip()


# ---------------- step 1–2: import ----------------
def import_books(folder, dry):
    files = sorted(f for f in glob.glob(os.path.join(folder, "*"))
                   if f.lower().endswith((".pdf", ".epub")))
    if not files:
        print("No .pdf/.epub files here — only checking for books without shortcuts.")
        return []

    before = library_books()
    known = {norm(t) for t in before.values()}
    to_import, processed = [], []
    for f in files:
        name = os.path.basename(f)
        if os.path.getsize(f) < MIN_SIZE:
            print(f"  SKIP (broken, {os.path.getsize(f)} bytes)  {name}")
        elif norm(os.path.splitext(name)[0]) in known:
            print(f"  already in Books  {name}")
            processed.append(f)
        else:
            print(f"  import            {name}")
            to_import.append(f)
    if dry or not to_import:
        return processed

    for f in to_import:
        subprocess.run(["open", "-g", "-a", "Books", f])
        time.sleep(1)

    print(f"\nWaiting for Books to register {len(to_import)} book(s)…")
    deadline = time.time() + 60 + 10 * len(to_import)
    last, stable = -1, 0
    while time.time() < deadline:
        new = len(set(library_books()) - set(before))
        if new >= len(to_import):
            break
        stable = stable + 1 if new == last else 0
        last = new
        time.sleep(3)
    new = len(set(library_books()) - set(before))
    print(f"  Books registered {new}/{len(to_import)}")
    if new < len(to_import):
        print("  (some are still importing — they'll be picked up on the next run)")
        return processed  # don't move anything we can't confirm
    return processed + to_import


# ---------------- step 3: shortcut ----------------
def build_signed(name, asset_id, title, workdir):
    action = {
        "WFWorkflowActionIdentifier": "com.apple.iBooksX.OpenBookIntent",
        "WFWorkflowActionParameters": {
            "AppIntentDescriptor": {
                "AppIntentIdentifier": "OpenBookIntent",
                "BundleIdentifier": "com.apple.iBooksX",
                "Name": "Books",
                "TeamIdentifier": "0000000000",
            },
            "UUID": str(uuid.uuid4()).upper(),
            "mode": "specific",
            "target": {"identifier": asset_id,
                       "title": {"key": title}, "subtitle": {"key": title}},
        },
    }
    wf = {
        "WFWorkflowActions": [action],
        "WFWorkflowClientVersion": "3000",
        "WFWorkflowMinimumClientVersion": 900,
        "WFWorkflowMinimumClientVersionString": "900",
        "WFWorkflowImportQuestions": [],
        "WFWorkflowInputContentItemClasses": [],
        "WFWorkflowOutputContentItemClasses": [],
        "WFWorkflowTypes": [],
        "WFQuickActionSurfaces": [],
        "WFWorkflowHasOutputFallback": False,
        "WFWorkflowHasShortcutInputVariables": False,
    }
    raw = os.path.join(workdir, f"raw-{name}.shortcut")
    signed = os.path.join(workdir, f"{name}.shortcut")  # imported name = file name
    with open(raw, "wb") as f:
        plistlib.dump(wf, f, fmt=plistlib.FMT_BINARY)
    # Apple's signing server sometimes returns HTTP 500 / rate-limits — retry with backoff
    for attempt, wait in enumerate([0, 10, 30, 60, 120, 240]):
        if wait:
            print(f"    signing failed, retry {attempt}/5 in {wait}s…")
            time.sleep(wait)
        r = subprocess.run(["shortcuts", "sign", "--mode", "anyone",
                            "--input", raw, "--output", signed], capture_output=True, text=True)
        if r.returncode == 0 and os.path.exists(signed):
            return signed
    err = [l for l in r.stderr.splitlines() if not l.startswith("ERROR: Unrecognized attribute")]
    sys.exit(f"\nSigning failed for {name}: {' '.join(err).strip()}\n"
             "Apple's signing server is refusing right now — wait 10–15 minutes and run "
             "the script again; it continues where it stopped.")


def wait_for_shortcut(name, timeout=300):
    end = time.time() + timeout
    while time.time() < end:
        if name in shortcut_names():
            return True
        time.sleep(1.5)
    return False


# ---------------- step 4: reminder ----------------
def add_reminder(title, url, list_name, use_helper, workdir):
    if use_helper:
        p = os.path.join(workdir, "reminder.txt")
        with open(p, "w", encoding="utf-8") as f:
            f.write(f"{title}\n{url}")
        r = subprocess.run(["shortcuts", "run", HELPER, "-i", p], capture_output=True, text=True)
    else:
        r = subprocess.run([
            "osascript",
            "-e", "on run {t, u, l}",
            "-e", 'tell application "Reminders"',
            "-e", "if not (exists list l) then make new list with properties {name:l}",
            "-e", "tell list l to make new reminder with properties {name:t, body:u}",
            "-e", "end tell",
            "-e", "end run",
            title, url, list_name], capture_output=True, text=True)
    return r.returncode == 0, r.stderr.strip()


HELPER_HELP = f"""\
The link can only go into the reminder's URL field through a helper shortcut,
and "{HELPER}" doesn't exist yet. Create it once in the Shortcuts app:

  1. New shortcut, named exactly: {HELPER}
  2. Actions, in order:
       Split Text            (Shortcut Input, separator: New Lines)
       Get Item from List    (First Item of Split Text)  -> Set Variable  Title
       Get Item from List    (Last Item of Split Text)   -> Set Variable  URL
       Add New Reminder      (text: Title, list: Tasks; expand it, URL: the URL variable)
  3. Press play once and allow access to Reminders.
  4. Test:
       printf 'Test\\nshortcuts://run-shortcut?name=12' > /tmp/t.txt
       shortcuts run "{HELPER}" -i /tmp/t.txt

Then run this script again. (Run with --notes to put the link in the notes instead.)"""


def fix_urls(list_name, dry):
    """Recreate reminders whose notes hold a shortcuts:// link, with the link in the URL field."""
    if HELPER not in shortcut_names():
        sys.exit(HELPER_HELP)
    jxa = '''
function run([listName]) {
  const R = Application('Reminders');
  const out = [];
  for (const r of R.lists.byName(listName).reminders()) {
    const b = r.body() || '';
    if (/^\\s*shortcuts:\\/\\/run-shortcut\\?name=/.test(b))
      out.push({id: r.id(), name: r.name(), url: b.trim()});
  }
  return JSON.stringify(out);
}'''
    r = subprocess.run(["osascript", "-l", "JavaScript", "-e", jxa, list_name],
                       capture_output=True, text=True)
    if r.returncode != 0:
        sys.exit(f"Could not read list '{list_name}': {r.stderr.strip()}")
    import json
    items = json.loads(r.stdout.strip() or "[]")
    print(f"{len(items)} reminder(s) in '{list_name}' have the link in notes.")
    if dry or not items:
        for it in items:
            print(f"  {it['url'].split('=')[-1]:>4}  {it['name']}")
        return
    delete_js = '''
function run([listName, id]) {
  const R = Application('Reminders');
  R.lists.byName(listName).reminders.byId(id).delete();
}'''
    with tempfile.TemporaryDirectory() as work:
        for it in items:
            ok, err = add_reminder(it["name"], it["url"], list_name, True, work)
            if not ok:
                print(f"  FAILED (kept old)  {it['name']}  {err}")
                continue
            d = subprocess.run(["osascript", "-l", "JavaScript", "-e", delete_js,
                                list_name, it["id"]], capture_output=True, text=True)
            print(f"  converted  {it['name']}" + ("" if d.returncode == 0
                  else "   (old one NOT deleted — remove it by hand)"))


def rebuild(list_name, first, dry):
    """Repair: delete reminders literally named 'Title' and recreate every missing
    reminder (shortcut number >= first) with the book name taken from the shortcut."""
    import json
    if HELPER not in shortcut_names():
        sys.exit(HELPER_HELP)
    scan_js = '''
function run([listName]) {
  const R = Application('Reminders');
  const out = {junk: [], bodies: []};
  for (const r of R.lists.byName(listName).reminders()) {
    if (r.name() === 'Title') out.junk.push(r.id());
    const m = (r.body() || '').match(/shortcuts:\\/\\/run-shortcut\\?name=(\\d+)/);
    if (m) out.bodies.push(m[1]);
  }
  return JSON.stringify(out);
}'''
    r = subprocess.run(["osascript", "-l", "JavaScript", "-e", scan_js, list_name],
                       capture_output=True, text=True)
    if r.returncode != 0:
        sys.exit(f"Could not read list '{list_name}': {r.stderr.strip()}")
    scan = json.loads(r.stdout.strip())
    have = set(scan["bodies"])          # reminders that still keep the link in their notes

    books = library_books()
    rows = ro(SC_DB).execute(
        "select s.ZNAME, a.ZDATA from ZSHORTCUT s "
        "join ZSHORTCUTACTIONS a on a.ZSHORTCUT = s.Z_PK").fetchall()
    todo = []
    for name, blob in rows:
        if not (name or "").isdigit() or int(name) < first or name in have:
            continue
        try:
            t = plistlib.loads(blob)[0]["WFWorkflowActionParameters"]["target"]
            title = clean(books.get(t["identifier"]) or t["title"]["key"])
        except Exception:
            continue
        todo.append((int(name), title))
    todo.sort()

    print(f"{len(scan['junk'])} reminder(s) named 'Title' to delete; "
          f"{len(todo)} reminder(s) to create:")
    for n, t in todo:
        print(f"  {n:>4}  {t}")
    if dry:
        return

    delete_js = '''
function run([listName, id]) {
  Application('Reminders').lists.byName(listName).reminders.byId(id).delete();
}'''
    for i in scan["junk"]:
        subprocess.run(["osascript", "-l", "JavaScript", "-e", delete_js, list_name, i],
                       capture_output=True, text=True)
    with tempfile.TemporaryDirectory() as work:
        for n, t in todo:
            ok, err = add_reminder(t, f"shortcuts://run-shortcut?name={n}", list_name, True, work)
            print(f"  {'created' if ok else 'FAILED '}  {n}  {t}  {err if not ok else ''}")


# ---------------- main ----------------
def main():
    ap = argparse.ArgumentParser(description="Add books to Apple Books + Shortcuts + Reminders")
    ap.add_argument("folder", nargs="?", default=os.getcwd())
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--list", default="Tasks")
    ap.add_argument("--keep", action="store_true")
    ap.add_argument("--no-reminders", action="store_true")
    ap.add_argument("--notes", action="store_true",
                    help="allow putting the link in the reminder notes when the helper is missing")
    ap.add_argument("--fix-urls", action="store_true",
                    help="convert existing reminders (link in notes) so the link is in the URL field")
    ap.add_argument("--rebuild", action="store_true",
                    help="repair reminders named 'Title': delete them and recreate with book names")
    ap.add_argument("--from", dest="first", type=int, default=17,
                    help="lowest shortcut number --rebuild may recreate (default 17)")
    a = ap.parse_args()
    folder = os.path.abspath(a.folder)

    if a.rebuild:
        rebuild(a.list, a.first, a.dry_run)
        return

    if a.fix_urls:
        fix_urls(a.list, a.dry_run)
        return

    if not a.no_reminders and not a.notes and HELPER not in shortcut_names():
        sys.exit(HELPER_HELP)

    print(f"== 1. Adding books from {folder}")
    processed = import_books(folder, a.dry_run)

    print("\n== 2. Shortcuts + reminders")
    names = shortcut_names()
    used = books_with_shortcuts()
    todo = sorted([(i, t) for i, t in library_books().items() if i not in used],
                  key=lambda x: clean(x[1]).lower())
    n = max([int(x) for x in names if x.isdigit()] + [0]) + 1
    plan = []
    for asset_id, title in todo:
        while str(n) in names:
            n += 1
        plan.append((str(n), asset_id, title))
        n += 1

    if not plan:
        print("  Every book in Books already has a shortcut.")
    for name, _, title in plan:
        print(f"  {name:>4}  {clean(title)}")

    if a.dry_run:
        print("\n(dry run — nothing changed)")
        return

    use_helper = HELPER in names
    if plan and not a.no_reminders:
        where = "URL field (via helper)" if use_helper else "notes"
        print(f'\n  Reminders → list "{a.list}", link in {where}')

    with tempfile.TemporaryDirectory() as work:
        for name, asset_id, title in plan:
            print(f"\n[{name}] {clean(title)}")
            subprocess.run(["open", build_signed(name, asset_id, title, work)])
            print("    → click 'Add Shortcut' in the window that opened…")
            if not wait_for_shortcut(name):
                print("    timed out waiting for import — skipping reminder")
                continue
            if a.no_reminders:
                continue
            ok, err = add_reminder(clean(title), f"shortcuts://run-shortcut?name={quote(name)}",
                                   a.list, use_helper, work)
            print("    reminder added" if ok else f"    reminder FAILED: {err}")

    if processed and not a.keep:
        dest = os.path.join(folder, DONE_DIR)
        os.makedirs(dest, exist_ok=True)
        for f in processed:
            shutil.move(f, os.path.join(dest, os.path.basename(f)))
        print(f"\nMoved {len(processed)} file(s) to {dest}")

    print("\nDone.")


if __name__ == "__main__":
    main()
