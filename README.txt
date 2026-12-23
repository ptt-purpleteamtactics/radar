RADAR v1.6.1
Real-time Atlas of Dates, Agendas & Regions

Open index.html in a modern browser. There is no installation step.
The event list and filters work without a network connection. Connect
to the internet for the map, instructor photos and fresh schedules.

RADAR is an independent community project. It is not affiliated with,
endorsed by, or sponsored by the SANS Institute. Confirm venue, dates,
course availability and instructor assignments on the official event
page before booking travel.

Events in progress
------------------
A green ring around a pin and an In progress badge on its card mark an
event from its first through its last scheduled day. This covers the full
event, including breaks between sessions. RADAR uses the event's time zone
when recognized and your device's calendar otherwise. The status refreshes
while the page is open. Motion follows your reduced-motion preference.

The Show events in progress switch sits above the event list, just left
of In view / All. In narrower panes it reads In progress. Switch it off to
hide those events from the map and list across all three views. Reset all
restores it. Select All to include online events. Blackout and date filters
still indicate unavailable dates.

Follow the map
--------------
In view lists events with pins in the visible map area. Pan, zoom or use
a region shortcut to refresh the list. Overlapping venues each keep their
own entry, and instructor stop numbers follow the whole route.

Select All above the list to include every match for your filters, even
online-only events and venues beyond the map. Select In view to follow
the map again. If the map library is unavailable, the full filtered list
stays accessible. Save copy includes the entire schedule in either mode.

In Instructor View, choose the instructor first and use Locations below
to narrow the schedule. The SANS.org link in the top bar opens a new tab.

Search by event name
--------------------
Use Event name below Locations. Type part of a title, such as SANSFIRE,
or combine words in any order, such as Paris March. The list and map
update as you type. Choose a suggestion by date and location to focus on
one event. Use the arrow keys and Enter to choose with the keyboard.
Press Enter without choosing a suggestion to fit all matching pins.

Event name stays active across Global Map, Instructor View and Class Gaps.
Use the X in the field to clear only the name. Select All above the list
to include online events and matches beyond the current map.

Search by location
------------------
Type a city, state, province or country. Press Enter to add it, choose a
suggestion or paste a comma-separated list. Suggestions count venues by
event across the full schedule, before other filters. Entering MD and
Maryland selects the same state. US, UK and UAE work as country names.

Match appears when you enter a second distinct place.
Any includes events in at least one selected place. Try Paris, Maryland
to see both destinations. All requires the same event to match every
place. Try Baltimore, Maryland, United States. Use separate selections
for separate places. City names can be shared across countries.

Locations carry over to Instructor View and Class Gaps. Use Clear next
to Locations to remove them. A location requires a physical venue.
Choose Show in-person only as well to exclude online classes offered
at a mixed-format event. Regions outside the US are searchable when
identified by the schedule or recognized by RADAR.

Find a friend
-------------
1. On Global Map, add each instructor by name. You can also paste
   full names separated by commas.
2. Select Match All to find shared events. Use Any for either schedule.
3. Select Show in-person only to exclude virtual classes. Compare
   teaching dates in the event details. An event can span several weeks.

A course and a named instructor can match different sessions at the
same event. To find open assignments for a particular class, select
that class and TBD (Needs Instructor). Class Gaps lists events with
unpublished lineups separately from known gaps.

Course cards
------------
Open an event to see the focus tags by course code. Search the event for
a tag such as DFIR, an acronym such as GSEC or an instructor name.
Select a credential to open its official page in a new tab. SEC537 lists
two exam options. SSAP is a SANS credential. A missing credential means
none was listed. It does not rule out other training or exam options.

Focus tags follow the SANS catalog, with its OSINT pathway added for
SEC497 and SEC587. The publisher can customize the displayed tags.
An AI tag can indicate an AI-focused course or one that teaches AI skills.
Hover over it for the distinction when available.

Explore and save
----------------
Hover over a cluster of pins to spread them out. Choose a pin or press
Escape to close the group. Drag the sidebar edge or the divider above
the list to resize the panes. Double-click either divider to reset it.

Save copy creates a dated HTML snapshot without your current map view,
filter choices or personal blackout dates. Each download is independent.
The optional Python updater refreshes the event data only.

Check for updates
-----------------
RADAR looks for a newer app version and changes to the event listings
when you open it, every 15 minutes while visible and when you return
after a minute or more. To check manually, use Check now under Get app
on the website or Update in a downloaded copy.

A teal refresh control beside SANS.org indicates a new release, newer
event data, or both. A daily run with the same listings stays quiet.
On the website, Refresh RADAR loads the latest page and resets the view.
In a downloaded copy or after a JSON import, Open latest opens the site
in a new tab. Use Save copy there to keep a new snapshot. Background
checks never replace your data or write files.

Refresh event data locally (optional)
--------------------------------------
Extract index.html and update_radar.py together into a writable folder.
The updater uses Python 3.8 or newer and its standard library. From the
extracted folder, run the command for your system.

Windows PowerShell
  py -3 .\update_radar.py --open

macOS or Linux
  python3 update_radar.py --open

If Windows has Python without the py launcher, use python instead of
py -3. A refresh can take several minutes. Run only one at a time.
The script writes the selected HTML and sans_events_data.json. It
keeps previous files as .bak backups. Use --check in place of --open
to check the selected HTML locally without writing or downloading.

The updater looks beside the script. It prefers index.html and accepts
a single recognized RADAR copy if index.html is absent. It never edits
every dated copy at once. To choose another file, add --html and the
quoted filename. For example, on macOS or Linux

  python3 update_radar.py --html "radar_v1.6.1_2026-12-23.html" --check

The Update panel also offers local helper mode and JSON import. A
helper session updates the file shown in its terminal. An imported
JSON file changes the page in memory until you use Save copy.

Check a downloaded ZIP
----------------------
On the published site, open Get app and View SHA-256 checksums. Compare
the RADAR.zip value with the result from the folder where you saved it.

Windows PowerShell
  Get-FileHash -Algorithm SHA256 .\RADAR.zip

macOS
  shasum -a 256 RADAR.zip

Linux
  sha256sum RADAR.zip

If the values differ, download both files from the same publication
again before opening the ZIP. A matching checksum checks file integrity.
The publisher may also enable GitHub artifact attestations so you can
verify the origin of RADAR.zip with a current GitHub CLI.

Privacy and external services
-----------------------------
Search terms, selected names, filters and blackout dates are handled in
your browser. RADAR does not request device location or include analytics.
The published site loads from GitHub Pages. Both the hosted and downloaded
versions can request the following resources when connected.

  ptt-purpleteamtactics.github.io  RADAR app and event update checks
  unpkg.com                       Leaflet 1.9.4 map code and styles
  fonts.googleapis.com            Fira Sans stylesheet
  fonts.gstatic.com               Fira Sans fonts
  server.arcgisonline.com         Esri map tiles
  images.contentstack.io          Instructor photos
  sans.org and www.sans.org       Instructor photos and linked pages

The check requests the first 4 KB of /radar/index.html with a timestamp.
It sends no search terms, event data, map coordinates, cookies or referrer.
Providers can see your IP address and which resources you request. Tile
and photo requests can indicate an area or person being viewed. External
links, including SANS and GIAC, take you to the destination's own site.
The optional local helper uses 127.0.0.1. Keep its session token private.
The Python updater, including automated website refreshes, contacts SANS
for listings and may send a public event location to OpenStreetMap's
Nominatim service when coordinates are unknown.
