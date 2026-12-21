# AutoSite Leads

A free B2B lead finder for local businesses. Type what you want in plain
English, like "dog groomers in Milwaukee" or "plumbers in Austin TX with a
phone number", and get a list of matching businesses you can filter by
website and phone and export to Excel or CSV. It runs on your own computer.

It knows about 30 kinds of local business (restaurants, salons, trades, auto
repair, pet grooming and more) and any US city. Results come from public map
data, so check each lead before you contact it.

Two lead sources:

- **OpenStreetMap** (free, no key, used by default while
  `GOOGLE_PLACES_API_KEY` is empty). One request per run. It misses many
  small shops, and a missing website tag doesn't prove a shop has no site,
  so these leads are marked "unverified": open the Maps link and check
  before you rely on it.
- **Google Places** (better coverage, ratings and review counts; needs a key
  and billing, see below). Used automatically once the key is set.

When both find the same shop (matched by phone), the second listing fills in
missing fields on the first instead of adding a duplicate.

## The app (easiest way)

AutoSite Leads has a desktop app: type what you want in plain English, see the
leads in a table you can filter, and save them to Excel or CSV. It runs only
on your own computer; nothing is put online.

### One-time setup (Windows)

1. Install Python 3.12 or newer from https://www.python.org/downloads/
   (tick "Add python.exe to PATH" in the installer).
2. Download this project: on GitHub click **Code > Download ZIP** and unzip it
   somewhere easy to find, such as `C:\Users\<you>\Projects\autosite-leads`
   (or `git clone` it if you use Git).
3. Open PowerShell in that folder (the one that contains
   `pyproject.toml`, for example `C:\Users\<you>\...\Autosite`). In File
   Explorer, open that folder, click the address bar, type `powershell` and
   press Enter. Then run these one at a time:

   ```
   py -m venv .venv
   .venv\Scripts\python -m pip install -e ".[dev]"
   .venv\Scripts\python -m autosite shortcut
   ```

   You never need to "activate" anything: each line calls the folder's own
   Python directly, so PowerShell's script-permission setting doesn't matter.

The last command puts an **AutoSite Leads** icon on your Desktop and in the
Start Menu.

### Opening it

Double-click **AutoSite Leads** on your desktop, or press **Ctrl+Alt+L**
anywhere. (You can also double-click `AutoSite.bat` in the project folder.)
It opens in its own window, like a normal app.

### The pages

- **Search**: type what you want and press Enter. Under the box the app
  shows how it understood you (business type, city, website, phone, source);
  click any of those to change it. While it searches you see live progress,
  then a summary with a button to view the leads. Big cities can take up to a
  minute; press **Cancel** in the progress panel to stop and search something
  else. Press Ctrl+K or `/` from anywhere to jump to the search box.
  - **Several business types**: click as many type chips as you like (up to
    12). One map search covers all of them.
  - **Counties and regions**: switch "Where" to **Counties**, pick a state and
    click counties on the map (up to 30). **Save as region** keeps the set
    under a name (say "Milwaukee metro") so you can load it with one click.
    Removing a county or deleting a region can be undone from the toast.
  - Each county is its own map search, run one at a time with a short pause
    so the free OpenStreetMap server isn't overloaded. The loading screen
    shows which county is running, how many are done and the time left. If a
    county fails twice it is skipped and the summary says which.
- **Results**: every lead in a table. Filter by text, status, business type,
  city, source, "has phone" and website; click a column title to sort; click
  a row for details (Maps link, notes, status). **Export** saves exactly what
  you see (after filters) as **Excel (.xlsx)** or **CSV**. Files go to your
  normal Downloads folder.
- **Favorites**: every lead you have starred, with its newest note and how
  long ago you wrote it. Search by name, phone or note text, and sort by
  recently starred, recent notes or name. Click one to open it.
- **Pipeline**: a board of your starred leads in columns: Qualified, Site
  built, Contacted, Won, and Closed (Lost, Opted out). Drag a card to move it,
  or focus it and press `[` / `]`, or use its **Move** button. Every move has
  **Undo**. Switch on **All qualified leads** to see unstarred ones too.
- **History**: your past searches with their counts. Click one to open its
  leads, or press **Run again** to search it once more.

Example searches:

- `Chicago restaurants without websites`
- `plumbers in Austin TX with a phone number`
- `auto repair Milwaukee`
- `coffee shops in Madison, WI`
- `all bakeries in Denver` (with or without a website)
- `plumbers and electricians in Milwaukee County, WI`

Searches for a kind of business the app doesn't know (say "dog walkers")
can't run on the free map data; the app says so and suggests the closest
built-in types. For now a search like `mexican restaurants` searches **all
restaurants**: it can't narrow by cuisine yet.

### Favorites and notes

A small CRM that lives in the same local database as your leads. Nothing
leaves your computer.

- **Star a lead** with the star in the first column of Results, in its side
  panel, or by pressing `F` on a focused row. A toast offers **Undo**. On the
  Results page, switch on **Favorites only** to see just the starred ones.
- **Notes**: open a lead and type in **Add a note** (Ctrl+Enter adds it).
  Each note keeps its date; the newest is on top. **Edit** or **Delete** any
  note; a deleted note can be brought back with **Undo**. Click a step in
  the panel's status track (Qualified, Site built, Contacted, Won, or
  **Other…**) to change the status; it saves at once, also with Undo.
- **Lead panel shortcuts**: **Copy phone**, **Call**, **Check for a website**
  (a Google search for the name and city, to verify OpenStreetMap leads) and
  **Google Maps**. Press `J` / `K` for the next or previous lead.
- The **Search** page shows "Pick up where you left off": your totals and
  your latest starred leads with their newest note.
- Searching again never touches your stars or notes. Excel and CSV exports
  get a **Favorite** column, and the **Notes** column holds every note, oldest
  first, each starting with its date.
- Older notes you typed before this feature became the lead's first note
  automatically.

### Good to know

- Without a Google key the app uses OpenStreetMap, which is free. Its "no
  website" leads are **unverified**: OpenStreetMap often just doesn't list a
  shop's site. Open the Maps link and check before you contact a lead.
- The app only listens on your computer (`127.0.0.1`); nobody else can reach
  it. It closes itself a few seconds after you close its window (and after
  15 minutes with nothing open, if that somehow fails). If port 8765 is busy
  it uses the next free one up to 8775.
- You can do the same from a terminal:
  `python -m autosite search "Chicago restaurants without websites"` and
  `python -m autosite export --status qualified --out exports/leads.xlsx`.

### If something goes wrong

- **The window doesn't open**: in PowerShell in your AutoSite folder run
  `.venv\Scripts\python -m autosite app`. Any error shows there. (When started from the shortcut, messages go to
  `%LOCALAPPDATA%\AutoSite\app.log`.)
- **"Overpass is busy" or a timeout**: OpenStreetMap's free server is
  shared. Wait a minute and search again.
- **Searches fail with a certificate message** ("couldn't verify OpenStreetMap's
  security certificate"): Python on this PC has an out-of-date list of trusted
  certificates. In PowerShell in your AutoSite folder run
  `.venv\Scripts\python -m pip install -e ".[dev]"` (this pulls in `certifi`)
  or `.venv\Scripts\python -m pip install --upgrade certifi`, then search again.
- **The shortcut or Ctrl+Alt+L stopped working** (for example after moving
  the project folder): in that folder run
  `.venv\Scripts\python -m autosite shortcut` again.
- **A red "AutoSite has stopped" bar**: the background program ended. Open the
  app again from the desktop shortcut.

## Install

Python 3.12 or newer. No third-party packages are needed to run it.

```
python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -e ".[dev]"          # pytest, for the tests
cp .env.example .env             # then paste your API key into .env
python -m autosite init
```

## Google Places setup (one time, about 15 minutes)

The Places free tier is 1,000 "Text Search Enterprise" requests a month.
Above that it costs about $35 per 1,000, so set a hard cap first.

1. Create a project at https://console.cloud.google.com and attach a billing
   account (Google requires a card even for free usage).
2. Enable **Places API (New)** (not the legacy "Places API").
3. **APIs & Services > Credentials > Create credentials > API key.** Edit the
   key: under API restrictions choose "Restrict key" and pick only Places API
   (New).
4. **Hard cap:** Google Maps Platform > Quotas, select Places API (New), and
   set the per-day limit for Text Search requests to **32**. 32 a day can
   never pass 1,000 in a month, so it can't bill. (Daily quotas reset at
   midnight Pacific.) Budget alerts only email you; they don't stop usage.
5. Optional: Billing > Budgets & alerts, a $1 budget with email alerts.
6. Paste the key into `.env` as `GOOGLE_PLACES_API_KEY`.

The tool also keeps its own count (`PLACES_DAILY_LIMIT`, `PLACES_MONTHLY_LIMIT`
in `.env`, default 32 a day and 900 a month).

## Run

```
python -m autosite find --niche "auto repair" --city "Milwaukee, WI" -v
python -m autosite find --source osm ...     # force a source: osm or google
python -m autosite find --niche "restaurants,cafes" --county "Milwaukee County, WI" --county "Waukesha County, WI"
python -m autosite find --niche plumbers --region "Milwaukee metro"   # a region saved in the app
python -m autosite stats
python -m autosite export --status qualified --out exports/qualified.csv
python -m autosite export --status qualified --out exports/qualified.xlsx   # Excel
python -m autosite search "Chicago restaurants without websites"
python -m autosite app                         # the desktop app
```

With Google, `find` tiles the Milwaukee area into a grid and searches each tile, splitting
dense tiles (Google returns at most 60 results per search). It stops at the
request cap and the next run picks up where it left off, so with a 32-a-day
cap a full first sweep may take two or three days. At the end it classifies
every new lead:

- `qualified`: no website, or only a Facebook, Yelp or similar page
- `has_website`: a real site (a future "bad website" finder can score these)
- `disqualified`: a chain or dealership

Other commands: `qualify --recheck` re-runs the website check,
`prune --days 30` clears Places data older than 30 days. Google's terms limit
storing Places data; only `place_id` is clearly allowed long-term, so plan to
prune and re-fetch, or re-verify contact details yourself before you use them.

## Test

```
pytest
```

Tests use a fake Places API and never spend requests.

## Data and fair use

- Map data (c) [OpenStreetMap contributors](https://www.openstreetmap.org/copyright),
  available under the ODbL. Credit OpenStreetMap if you show or share leads
  that came from it.
- County boundaries come from the US Census Bureau (public domain) through
  [us-atlas](https://github.com/topojson/us-atlas) (ISC license, see
  `autosite/web/static/us-atlas-LICENSE.txt`).
- The free OpenStreetMap servers (Overpass and Nominatim) are shared and run
  by volunteers. County searches run one query at a time with a pause in
  between, capped at 60 queries a search. Use the tool lightly: a few searches at a time, not bulk
  scraping. Heavy use can get you blocked. See the
  [Nominatim usage policy](https://operations.osmfoundation.org/policies/nominatim/).
- If you use Google Places, follow Google's terms, which limit storing and
  reselling Places data.
- You're responsible for how you contact the businesses you find. In the US,
  cold email must follow CAN-SPAM, and marketing texts need prior consent.

## License

MIT. See [LICENSE](LICENSE).
