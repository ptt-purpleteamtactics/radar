# RADAR release history

## v1.6.1 · December 23, 2026

- Moved the Show events in progress switch into the event list header, immediately left of In view / All. It stays visible while either pane scrolls.

## v1.6.0 · December 23, 2026

- Events in progress have emerald map pins above overlapping markers, matching cards and a text badge. The Global Map list puts them first.
- Show events in progress controls all three views. Events are shown by default.
- The event clock refreshes automatically and uses local event dates where available. Reduced motion keeps the visual cues static.

## v1.5.0 · December 23, 2026

- Added Event name below Locations in all three views. Partial names and words in any order filter the map and list as you type.
- Choose a dated suggestion to focus on one event or press Enter to fit matching pins. Clearing the name keeps your other filters.

## v1.4.0 · December 20, 2026

- RADAR checks for new app versions and updated event listings in the background. The top bar shows which changed, with a compact refresh icon on smaller screens.
- Use Check now in Get app or Update to see the last check and request a fresh one. Refreshing is always your choice. Saved copies open the published site in a separate tab.
- Site builds and the local updater now include a fingerprint of the schedule. A timestamp change by itself leaves the header quiet.

## v1.3.0 · December 20, 2026

- In view follows the visible map across Global Map, Instructor View and Class Gaps. All restores the full filtered list, including Live Online events.
- The instructor picker comes first in Instructor View, followed by Locations. Location selections continue across tabs.
- Added a SANS.org link after Last updated. It opens in a new tab.

## v1.2.1 · December 20, 2026

- Global Map now starts with Classes, Show in-person only, Locations, then Instructors.
- Locations shows Match All and Any as soon as you enter a second distinct place. The controls hide again when fewer than two remain.

## v1.2.0 · December 20, 2026

- Locations search filters venues by city, state or province, and country across Global Map, Instructor View and Class Gaps. Any combines destinations. All narrows results to a single matching venue.
- Suggestions, keyboard selection, paste, removable selections and common abbreviations work without an online lookup. Online-only events stay out of location results.
- The content security policy limits script execution to reviewed inline scripts and the versioned Leaflet file. Focus choices remain independent of executable code.
- The updater checks schedule structure, source hosts, summary counts and coverage before replacing files. The site builder verifies script hashes and publishes SHA-256 checksums.
- Get app and the bundled README describe external requests and how to check downloads.

## v1.1.0 · December 20, 2026

- Event cards and instructor schedules show compact SANS focus tags and linked credentials with acronyms.
- Event search includes focus labels and credential acronyms. The event total counts distinct certification options.
- Adds the RADAR favicon for tabs, bookmarks and local copies, plus an Apple touch icon.
- Site builds can include per-course selections from an optional focus-overrides.json. Daily updates keep the selected labels.

Sources for focus tags and credentials include the [SANS course catalog](https://www.sans.org/cyber-security-courses), [SANS focus areas and symbols](https://www.sans.org/cybersecurity-focus-areas), [OSINT pathway](https://www.sans.org/cybersecurity-focus-areas/osint), [GIAC directory](https://www.giac.org/certifications/) and [SSAP](https://www.sans.org/cyber-security-certifications/sans-security-awareness-professional-credential).

## v1.0.2 · December 20, 2026

- Combines the public RADAR identity from v1.0.1 with the filter, schedule and updater fixes from v18.1.
- Uses one editable HTML file. Website visitors can save the page or download a ZIP that contains the same app and data. Published copies can link back to the current online version.
- Keeps the independent project notice and version visible in the footer and dialog. Both sidebar dividers remain adjustable at tablet widths.
- Preserves group instructor matching, blackout checks, class-specific TBD results and separate counts for unpublished lineups.
- Adds index.html support to the v18.1 updater, keeps explicit selection and offline checks, and leaves other saved copies alone.
- Includes a GitHub Pages workflow for maintainers. Automatic schedule refresh is optional.

## v1.0.1 · December 20, 2026

Restored adjustable filter height and sidebar width with pointer and keyboard controls.

## v1.0.0 · December 20, 2026

Introduced the RADAR community identity and non-affiliation notice. Features include the global map, shared instructor lookup, an instructor itinerary, class gaps, online training, expandable overlapping pins and a standalone HTML export.
