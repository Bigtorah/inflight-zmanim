# In-flight zmanim

When are Netz, Sof Zman Krias Shema, Chatzos and Shkia **while you're in the air?**

Give this tool a flight number and a date. It makes a printable PDF, in the same style as the MyZmanim in-flight sheet. The PDF has one box ("tile") for each 10 minutes of possible takeoff time. At takeoff you circle the tile that matches, and it shows every zman during the flight.

## How it works

1. **Real flight paths.** It downloads the actual routes of the last 5 flights between the same two airports. The routes come from [adsb.lol](https://adsb.lol), which publishes every plane's track each day, free.
2. **The ground under the plane.** For every minute of each flight it works out where the plane is and the zmanim on the ground directly below. It then records the moment each zman arrives.
3. **Ranges.** Every combination of route and takeoff time gives a slightly different answer. Each zman shows the earliest and latest it could be.
4. **Safety margin.** Each range gets 12 extra minutes, but only on its strict side:
   - **Later** for zmanim you may only act after: Alos, Misheyakir, Mincha Gedolah, Tzeis.
   - **Earlier** for deadlines: Sof Zman Krias Shema (Magen Avraham and Gra), Sof Zman Tefillah.
   - **Both ends** for zmanim used both ways: Netz, Chatzos, Plag, Shkia, Chatzos HaLailah.

## Zmanim included

| Zman | Hebrew | Opinion |
|---|---|---|
| Dawn | עלות השחר | 16.1° |
| Earliest Talis and Tefillin | זמן ציצית ותפילין | 11.5° |
| Sunrise | הנץ החמה | at sea level |
| Latest Shema | סוף זמן קריאת שמע | Magen Avraham (72 minutes) |
| Latest Shema | סוף זמן קריאת שמע | Gra |
| Latest Shachris | סוף זמן תפילה | Gra |
| Midday | חצות היום | |
| Earliest Mincha | מנחה גדולה | Gra, 6.5 shaos zmaniyos |
| Plag HaMincha | פלג המנחה | Gra |
| Sunset | שקיעת החמה | at sea level |
| Nightfall | צאת הכוכבים | 42 minutes after Shkia |
| Midnight | חצות הלילה | |

## Making a sheet (no installing needed)

You need a GitHub account with access to this repository.

1. Click the **Actions** tab at the top of this page.
2. On the left, click **Make a zmanim sheet**.
3. Click the **Run workflow** button on the right.
4. Type the **flight number** (for example `LY118`) and the **date** (for example `2026-12-26`). Leave the other boxes blank unless the tool asks for them.
5. Click the green **Run workflow** button.

It takes roughly 10 minutes. It reads the last week of flight tracks, all days at the same time. When the run shows a green check, there are two places to find the PDF:

- in the **sheets** folder of this repository, or
- at the bottom of the run's page, under **Artifacts**.

### If it can't find your flight

If the tool doesn't know which airports your flight number flies between, run it again and fill in the optional boxes:

- **from_airport** and **to_airport**, for example `MIA` and `TLV`.
- **takeoff_start** and **takeoff_end**: the range of takeoff times to cover, in 24-hour local time, for example `22:30` and `01:30`.

## Sheets by email, from the Mevakshei Emes website

The page [mevaksheiemes.org/inflight](https://mevaksheiemes.org/inflight/) lets anyone ask for a sheet by email. The website starts this same workflow and fills in the **request_id** box. This repository is public, so the visitor's email address is never sent here: the website keeps it privately and sends only a random ID. When the run ends, its last job ("Tell the website") calls the website with that ID and the result, and the website sends the email. That call is signed with the Actions secret `ZMANIM_WEBHOOK_SECRET`.

When you run the workflow by hand, leave **request_id** and **notify** blank.

## Running it on your own computer

```
pip install -r requirements.txt
python make_sheet.py --flight LY118 --date 2026-12-26
```

Google Chrome (or Chromium) needs to be installed to make the PDF.

## How accurate is it?

We checked it against a MyZmanim sheet for JFK → Tel Aviv flights on February 1, 2026, using 8 real flights from that week (sheets now use the last 5). The **middle of each range matched MyZmanim's within about 1½ minutes on average**, and within 5½ minutes for every zman. MyZmanim's ranges were about 11 to 13 minutes wider on each side. The 12-minute margin covers that, on the side that matters.

## Things to know

- **These are estimates.** If your flight takes a very different route from recent flights, don't rely on them.
- **Mid-ocean gaps:** no radio receivers cover the middle of the ocean, so part of every path has no reports. There, a straight line between the known points is assumed, the same as MyZmanim does. Page 2 of the sheet shows how much of each flight was reported.
- **GPS spoofing:** near Israel, GPS is often jammed or spoofed, and planes appear to jump to Jordan or Lebanon. The tool throws out those impossible positions.
- Ask your Rav about any shaila. Flights through the Arctic or across the date line raise questions this tool doesn't decide.

## Credits

- Flight tracks: [adsb.lol](https://adsb.lol), Open Database License (ODbL).
- Airports: [OurAirports](https://ourairports.com), public domain.
- Sun calculations: [PyEphem](https://rhodesmill.org/pyephem/).
