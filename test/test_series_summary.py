"""The series' text: read in the layout of 2026, and never put in front of an album's own."""

from bdnex.importer.bedetheque import parser

SERIES = "https://www.bedetheque.com/serie-1-BD-Demo.html"


def album(**fields):
    page = {"Titre": "Un", "Tome": "1", "Série": "Demo", "album_url": "https://www.bedetheque.com/BD-Demo-Tome-1-Un-1.html", **fields}
    return parser.build_album_info(page, SERIES, "The series.")


def test_series_text_of_the_2026_layout():
    assert parser.parse_series_page('<p class="bdt-sh-resume">A  piano &amp; a tuner.</p>') == "A  piano & a tuner."
    assert parser.parse_series_page('<p class="bdt-sh-resume"></p>') is None


def test_older_layout_still_read():
    assert parser.parse_series_page('<input id="full-commentaire" value="Old."/>') == "Old."


def test_album_text_wins_and_series_text_stands_in():
    assert album(description="The album.").summary == "The album."
    assert album().summary == "The series."
    assert album(description="The album.").series.summary == "The series."
