"""One function per kind of source. Each returns a list of Events or raises.

To support a new kind of site, write a function taking (name, settings, window) in
the file here it fits best, and add it to SOURCE_TYPES.
"""
from . import calendar_feed, comedy, community, film, formats, google, libraries, music, sports, theaters

SOURCE_TYPES = {
    "mlb": sports.mlb,
    "nhl": sports.nhl,
    "goofs": comedy.goofs,
    "wilbur": comedy.wilbur,
    "jsonld": formats.jsonld,
    "ticketmaster": formats.ticketmaster,
    "ticketure": film.ticketure,
    "central_square": theaters.central_square,
    "libcal": libraries.libcal,
    "assabet": libraries.assabet,
    "aeronaut": community.aeronaut,
    "global_arts_live": music.global_arts_live,
    "handel_haydn": music.handel_haydn,
    "tribe": formats.tribe,
    "passim": music.passim,
    "sinclair": music.sinclair,
    "american_rep": theaters.american_rep,
    "lyric_stage": theaters.lyric_stage,
    "boch_center": theaters.boch_center,
    "somerville_city": community.somerville_city,
    "ica": community.ica,
    "harvard_film_archive": film.harvard_film_archive,
    "coolidge": film.coolidge,
    "google_showtimes": google.google_showtimes,
    "google_events": google.google_events,
    "wp_theatre": film.wp_theatre,
    "crystal_ballroom": music.crystal_ballroom,
    "eventbrite": formats.eventbrite,
    "huntington": theaters.huntington,
    "squarespace_events": formats.squarespace_events,
    "ticketweb_wordpress": formats.ticketweb_wordpress,
    "tunehatch": music.tunehatch,
    "weekly": formats.weekly,
    "trivianearme": community.trivianearme,
    "big_night_live": music.big_night_live,
    "fenway_concerts": music.fenway_concerts,
    "broadway_in_boston": theaters.broadway_in_boston,
    "boston_ballet": theaters.boston_ballet,
    "bostix": theaters.bostix,
    "ical": calendar_feed.ical,
}
