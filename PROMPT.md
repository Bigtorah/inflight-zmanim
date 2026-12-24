# Prompt for doing this with an AI assistant

If you'd rather have an AI assistant (such as Claude) make the sheet for you, paste this in and fill in the parts in [brackets].

```
Make me an in-flight zmanim PDF, laid out like the MyZmanim in-flight sheet.

FLIGHT
- Airline and flight number: [e.g. El Al LY 118]
- From [departure airport] to [arrival airport]
- Departing [day and date, e.g. Motzei Shabbos, Saturday night, December 26, 2026]

FLIGHT SCHEDULE
Look up the flight's schedule and its last 7 days of takeoff times on Flightradar24 (flightradar24.com/data/flights/[flight number]).

FLIGHT PATHS: where to get them
1. Source: adsb.lol's free daily archives on GitHub, at github.com/adsblol/globe_history_[year]/releases. Each day is a release named v[YYYY.MM.DD]-planes-readsb-prod-0. Its files end in .tar.aa, .tar.ab and so on; download them in order and join them into one archive.
2. Days to use: the last 5 to 8 days on which this route flew. Times in the archive are UTC, so an evening flight from the US is filed under the next day.
3. Which files to keep: inside the archive, each plane has a file at traces/[xx]/trace_full_[plane code].json. Keep only the planes whose callsign matches the airlines on this route (for example ELY for El Al, DAL for Delta, UAL for United, AIZ for Arkia, ISR for Israir), and whose path starts at my departure airport and ends at my arrival airport.
4. Takeoff and landing: takeoff is when the plane leaves the ground at the departure airport; landing is when it touches down at the arrival airport.
5. Gaps and bad positions: fill any gap in a path (usually over the ocean) with a straight great-circle line between the known points. Throw out impossible positions caused by GPS spoofing (common near Israel), such as sudden jumps of hundreds of km.
6. Use 5 to 8 real flights. If my airline doesn't have enough, add other airlines flying the same route.
7. List the flights you used, with their dates, takeoff times and time in the air.

ZMANIM
Calculate each one for the GROUND directly under the plane at that moment, not what is seen from the plane. Shaos zmaniyos are by the Gra (sunrise to sunset), except the Magen Avraham's (72 minutes before sunrise to 72 minutes after sunset).
- Dawn (Alos), 16.1°
- Earliest Talis and Tefillin (Misheyakir), 11.5°
- Netz (sunrise at sea level)
- Sof Zman Krias Shema, Magen Avraham
- Sof Zman Krias Shema, Gra
- Sof Zman Tefillah, Gra
- Chatzos
- Mincha Gedolah (6.5 shaos zmaniyos)
- Plag HaMincha
- Shkia (sunset at sea level)
- Tzeis, 42 minutes after Shkia
- Chatzos HaLailah
Only show the zmanim that fall during the flight.

TILES
- One tile for each 10-minute window of actual takeoff (wheels off the ground), covering [start time] to [end time].
- For each zman, show a range: the earliest and latest it could be across all the flight paths and both ends of the 10-minute window. Also show the landing time range.
- All times in the departure city's local time. Note how many hours to add for the arrival city's time.

SAFETY MARGIN
Add 12 minutes to each range, in the strict direction only:
- Push LATER the zmanim you may only act after: Alos, Misheyakir, Mincha Gedolah, Tzeis.
- Push EARLIER the deadlines: both Sof Zman Krias Shema, Sof Zman Tefillah.
- Widen BOTH ends of the zmanim used both ways: Netz, Chatzos, Plag, Shkia, Chatzos HaLailah.

PDF LAYOUT
- Page 1: a header like MyZmanim's (route, date, distance, which time zone), then the tiles in a grid, 5 across.
- Page 2:
  - how to use the sheet
  - a typical flight showing where the plane is at each zman
  - the list of zmanim with their Hebrew names
  - the flights the paths came from
  - a note that these are estimates and any shaila goes to your Rav
- Give me the PDF to download.
```
