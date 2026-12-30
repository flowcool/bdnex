"""Word-based matching: query tokenising, folder hints, the volume cap and candidate scoring."""

import pytest

from bdnex.importer.bedetheque import Bedetheque, sitemap
from bdnex.importer.matching import (NO_VOLUME_CAP, SERIES_QUERY_CAP, find_matches, VOLUME_MISMATCH_CAP, queries_for, query_from_filename, rerank,
                                     series_queries, volumes_for)
from bdnex.importer.source import Candidate
from bdnex.library import Library


@pytest.mark.parametrize("text, words, volumes", [
    ("Bleach T68", ["bleach"], [68]),
    ("Bleach 68", ["bleach"], [68]),
    ("Astérix Tome 12", ["asterix"], [12]),
    ("Fog 02 Bonin Fr", ["fog", "bonin"], [2]),                    # "Fr" is noise
    ("L'Enfant de l'Orage v01 ALB 003", ["enfant", "orage"], [1]),  # v01 is a volume, ALB is noise
    ("Léonard 18 Génie en sous sol", ["leonard", "genie", "sous", "sol"], [18]),
    ("Un Père OS @9 art BD", ["pere"], []),                         # OS (one-shot) and a scan group's tag are not title words
    ("Rébétissa - OS - [Prudhomme] 2025@9-art-BD", ["rebetissa", "prudhomme", "2025"], []),
    ("Mutafukaz Mutafukaz Meta", ["mutafukaz", "meta"], []),         # repeated words once
    ("La Vie Prive\\201e des Hommes", ["vie", "privee", "hommes"], []),  # escape left by a bad decode
])
def test_query_tokens(text, words, volumes):
    got_words, got_volumes = sitemap.query_tokens(text)
    assert got_words == words
    assert got_volumes == volumes


def test_explicit_volume_marker_beats_bare_numbers():
    assert sitemap.query_tokens("Titre 2021 T03")[1] == [3]


def test_folder_name_is_a_second_query_when_it_adds_words():
    assert queries_for("/c/Achille Talon/Tome 20 - Viva Papa.pdf") == [
        "20 Viva Papa", "Achille Talon 20 Viva Papa"]
    assert series_queries("/c/Achille Talon/Tome 20 - Viva Papa.pdf") == ["Achille Talon 20"]


def test_folder_name_is_skipped_when_the_file_already_has_it():
    assert queries_for("/c/Nains/Nains - T01 - Redwin.cbz") == ["Nains 1 Redwin"]
    assert series_queries("/c/Nains/Nains - T01 - Redwin.cbz") == ["Nains 1"]


def test_series_and_volume_queries_ignore_authors_and_years():
    assert "Loup Noir 5" in series_queries("/c/Loup Noir/Loup Noir - Intégrale 05 - 1973.cbr")
    assert series_queries("/c/Drain/Drain 02_Takeda_Fr.pdf") == ["Drain 2"]


def test_no_series_query_without_a_volume():
    assert series_queries("/c/Nains/Redwin.cbz") == []


def test_wrong_volume_is_never_a_strong_match():
    right = Candidate("1", "u1", "guerres civiles 3", volume=3)
    wrong = Candidate("2", "u2", "guerres civiles 1", volume=1)
    ranked = rerank("Guerres civiles T03", [(wrong, 100.0), (right, 96.0)])
    assert ranked[0].candidate is right
    assert ranked[1].score <= VOLUME_MISMATCH_CAP


@pytest.fixture
def source(tmp_path):
    src = Bedetheque(Library(tmp_path / "lib.sqlite"))
    names = [("1", "bleach 68 the ordinary peace", 68), ("2", "peach 6", 6),
             ("3", "rahan integrale soleil 1998 16 perle d eau", 16),
             ("4", "rahan collection altaya 40 premiere", 40), ("5", "druuna hs2 x", None)]
    src._index = [Candidate(i, f"https://x/{i}", n, v) for i, n, v in names]
    return src


def test_candidates_find_the_album_containing_all_the_words(source):
    cand, score = source.candidates("Bleach 68")[0]
    assert cand.source_id == "1" and score >= 70  # medium: the title is missing


def test_extra_words_in_the_album_name_cost_little(source):
    cand, score = source.candidates("Rahan 16 La perle d'eau")[0]
    assert cand.source_id == "3" and score >= 80


def test_misspelt_word_still_finds_candidates(source):
    assert source.candidates("Druna HS2")[0][0].source_id == "5"


def test_unknown_words_fall_back_to_a_full_scan(source):
    assert source.candidates("zzzz qqqq")  # never raises, still returns the nearest names


def test_volume_in_the_title_decides_among_albums_with_no_tome_in_the_address(tmp_path):
    # `BD-Chateau-des-Animaux-05-La-Gazette-du-Chateau-n5`: no `-Tome-N`, so no volume; the number in the title is all there is
    src = Bedetheque(Library(tmp_path / "lib.sqlite"))
    src._index = [Candidate(str(i), f"https://x/{i}", f"chateau animaux {i:02d} gazette chateau n{i}", None) for i in range(1, 14)]
    ranked = src.candidates("Château Des Animaux Le 05 La Gazette Du Château N°5 2020", limit=3)
    assert ranked[0][0].source_id == "5"
    assert ranked[0][1] < 80  # the reported score is not raised by the tie-break: only the order is


def test_series_and_volume_find_the_right_tome_among_many(tmp_path):
    src = Bedetheque(Library(tmp_path / "lib.sqlite"))
    src._index = [Candidate(str(i), f"https://x/{i}", f"loup noir taupinambour {i}", i) for i in range(1, 14)]
    ranked = rerank("Loup Noir Intégrale 5 1973", src.candidates("Loup Noir 5", limit=5))
    assert ranked[0].candidate.volume == 5 and ranked[0].score >= 70


def test_n_of_m_is_one_volume():
    assert query_from_filename("Le Clan des Chimeres 1 of 6_Suro_Fr.pdf") == "Le Clan des Chimeres 1 Suro Fr"


@pytest.mark.parametrize("tag", ["@9-art-BD", "@9_art_BD", "@N_art_BD_FR", "@BD_fr", "@9", "@", "@_9_art", "@9_art (2)", " @n-art-db-fr"])
def test_the_tag_of_a_scanner_is_neither_a_volume_nor_a_word_of_the_title(tag):
    assert query_from_filename(f"Nains (Les) - Redwin de la Forge{tag}.cbr") == "Nains Redwin de la Forge" and volumes_for(f"Nains - Redwin de la Forge{tag}.cbr") == []
    assert volumes_for(f"Nains (Les) - 01 - 2015{tag}.cbr") == [1] and volumes_for(f"Nains_Tome_2{tag}.cbr") == [2]


def test_a_title_with_an_at_sign_stays_whole():
    assert "ctivists 1 Cellule" in query_from_filename("@ctivists - T01 - Cellule.cbz")
    assert volumes_for("Nains@9mm - 03.cbz") == [3] and "mail" in query_from_filename("Un amour @mail.cbz")


def test_album_without_volume_is_not_strong_for_a_file_with_one():
    named_like_the_series = Candidate("1", "u1", "ombres", volume=None)
    ranked = rerank("Ombres 02 Rollin", [(named_like_the_series, 100.0)])
    assert ranked[0].score <= NO_VOLUME_CAP


def test_series_only_matches_never_reach_strong():
    wrong = Candidate("1", "u1", "fete ombres 2", 2)

    class Stub:
        def candidates(self, query, limit=5):
            # the file name finds nothing close; only the "series volume" query finds this album
            return [(wrong, 95.0)] if query == "Ombres 2" else [(Candidate("9", "u9", "autre", 1), 20.0)]

    matches = find_matches(Stub(), "/c/Ombres/Ombres 02_Rollin_Fr.pdf")
    assert matches[0].candidate is wrong and matches[0].score < 90  # 95 + volume bonus, still capped


def test_a_series_score_is_capped_even_if_the_title_query_also_listed_the_album():
    wrong = Candidate("1", "u1", "fete ombres 2", 2)

    class Stub:
        def candidates(self, query, limit=5):
            return [(wrong, 95.0 if query == "Ombres 2" else 40.0)]

    assert find_matches(Stub(), "/c/Ombres/Ombres 02_Rollin_Fr.pdf")[0].score < 90


URL_245127 = "https://www.bedetheque.com/BD-Nains-Tome-1-Redwin-de-la-Forge-245127.html"


def tagged_cbz(tmp_path, web=URL_245127):
    import zipfile
    path = tmp_path / "completely unrelated name.cbz"
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("ComicInfo.xml", f"<ComicInfo><Series>Nains</Series><Number>1</Number><Web>{web}</Web></ComicInfo>")
        archive.writestr("1.jpg", b"x")
    return str(path)


def source_with(*candidates):
    from bdnex.importer.bedetheque import Bedetheque
    from bdnex.library import Library
    source = Bedetheque(Library(":memory:"), fetch=lambda url: b"", sleep=lambda s: None)
    source._index = list(candidates)
    return source


def source_with_slugs(*slugs):
    urls = [f"https://www.bedetheque.com/BD-{slug}-{i}.html" for i, slug in enumerate(slugs, 1)]
    return source_with(*(Candidate(str(i), url, sitemap.normalise_slug(url), sitemap.volume_from_url(url))
                         for i, url in enumerate(urls, 1)))


@pytest.mark.parametrize("filename,right,other,first", [
    ("Tough Vol 16.cbz", ("Tough-Tome-16-Retrouvailles-inesperees",),
     tuple(f"Tough-INT{n:02}" for n in range(1, 7)), True),
    ("Crazy Zoo T01.cbz", ("Crazy-Zoo-Tome-1-La-fuite-des-animaux",),
     tuple(f"Crazy-Zoo-Tome-{n}" for n in range(2, 6)), True),
    ("Akira Tome 07.cbz", ("Akira-Tome-7-Le-retour-de-la-cite", "Akira-Tome-7-Sur-les-ruines-de-la-ville"),
     tuple(f"Akira-Tome-{n}" for n in range(10, 52)), False),
])
def test_series_and_volume_without_an_album_title(filename, right, other, first):
    matches = find_matches(source_with_slugs(*right, *other), filename, limit=5)
    if first:
        assert matches[0].candidate.source_id == "1"
        assert matches[0].score == SERIES_QUERY_CAP
    else:
        assert any(m.candidate.volume == 7 for m in matches)


def test_series_only_evidence_keeps_title_numbers_and_asks_even_without_a_margin():
    source = source_with_slugs("Cycle-2-Tome-1-La-grande-traversee-de-la-foret", "Cycle-2-Tome-2",
                               "Cycle-3-Tome-1-Dans-la-poussiere-et-les-cendres")
    source.min_margin = 0
    best, *other = find_matches(source, "Cycle 2 T01.cbz")
    assert best.candidate.source_id == "1" and best.score == SERIES_QUERY_CAP and best.doubt
    assert all(m.score < SERIES_QUERY_CAP for m in other)


def test_a_tight_cut_keeps_the_best_title_and_the_best_edition_of_the_wanted_volume():
    series = "Aventure-des-trois-capitaines"
    source = source_with_slugs(f"{series}-Tome-1-Le-grand-voyage-dans-les-sables", f"{series}-Tome-1-Voyage-dans-les-sables",
                               f"{series}-Tome-1-Voyage", *(f"{name}-Tome-1-{series}" for name in "XYZ"))
    title_match, series_match = find_matches(source, "Aventure des trois capitaines T01.cbz", limit=2)
    assert title_match.candidate.source_id in {"4", "5", "6"} and title_match.score >= 90
    assert series_match.candidate.source_id == "3" and series_match.score == SERIES_QUERY_CAP


def test_a_volume_found_only_by_its_series_stays_capped_even_with_a_short_title():
    series = "Aventure-des-trois-capitaines"
    source = source_with_slugs(f"{series}-Tome-1-Aventure", *(f"{name}-Tome-1-{series}" for name in "XYZ"))
    title_match, series_match = find_matches(source, "Aventure des trois capitaines T01.cbz", limit=2)
    assert title_match.score == 100
    assert series_match.candidate.source_id == "1"
    assert series_match.base_score > SERIES_QUERY_CAP
    assert series_match.score == series_match.ceiling == SERIES_QUERY_CAP


def test_an_edition_already_ranked_second_keeps_its_place_in_a_tight_cut():
    series = "Aventure-des-trois-capitaines"
    source = source_with_slugs(f"{series}-Tome-1-Aventure", f"{series}-Tome-1-Le-grand-voyage-dans-les-sables", f"X-Tome-1-{series}")
    title_match, series_match = find_matches(source, "Aventure des trois capitaines T01.cbz", limit=2)
    assert title_match.candidate.source_id == "3" and series_match.candidate.source_id == "1"
    assert series_match.score > SERIES_QUERY_CAP


def test_a_reserved_volume_keeps_its_best_title_score_when_several_queries_found_it():
    right = Candidate("1", "u1", "dune 1 voyage", 1)

    class Source:
        def candidates(self, query, limit=2):
            if query == "Dune 1":
                return [(right, 70.0), (Candidate("2", "u2", "dune", 1), 100.0)]
            return [(Candidate(f"{query}-{n}", "u3", "dune", 1), 100.0) for n in range(2)]

        def series_volume_candidates(self, name, volume, limit):
            return [(right, 70.0)]

    matches = find_matches(Source(), "Folder/Dune T01 (Author).cbz", limit=2)
    assert matches[1].candidate is right and matches[1].base_score == 70.0
    assert matches[1].score == SERIES_QUERY_CAP


@pytest.mark.parametrize("limit,expected", [(0, 0), (1, 0), (2, 1), (3, 2)])
def test_the_cut_reserves_only_the_room_left_after_the_first_choice(limit, expected):
    series = "Aventure-des-trois-capitaines"
    source = source_with_slugs(*(f"{series}-Tome-1-Voyage-{name}" for name in
                                ("court", "plus-long", "long-vers-le-soleil", "tres-long-sur-les-oceans", "autour-des-sept-mondes-et-des-etoiles")),
                               *(f"{name}-Tome-1-{series}" for name in "XYZ"))
    matches = find_matches(source, "Aventure des trois capitaines T01.cbz", limit=limit)
    assert len(matches) == limit
    if limit:
        assert matches[0].candidate.source_id in {"6", "7", "8"}
        assert sum(int(m.candidate.source_id) <= 5 for m in matches) == expected


@pytest.mark.parametrize("suffix", ["(spécial)", "(HS2)", "(intégrale)"])
def test_a_special_does_not_reserve_an_ordinary_volume(suffix):
    source = source_with_slugs("Dune-Tome-1-Le-grand-voyage-dans-les-sables",
                               *(f"Dune-Tome-{n}" for n in range(2, 6)))
    assert all(m.candidate.volume != 1 for m in find_matches(source, f"Dune T01 {suffix}.cbz", limit=2))


def test_a_bare_number_can_belong_to_the_title():
    source = source_with_slugs("La-Legende-des-20-siecles-Tome-1-Le-commencement")
    (match,) = find_matches(source, "La Légende des 20 siècles.cbz")
    assert match.title_number and match.ceiling > VOLUME_MISMATCH_CAP


def test_a_file_that_names_its_album_matches_it_first(tmp_path):
    from bdnex.importer.matching import find_matches
    from bdnex.importer.source import Candidate
    source = source_with(Candidate("245127", URL_245127, "nains tome 1 redwin de la forge", 1))
    path = tagged_cbz(tmp_path)
    matches = find_matches(source, path)
    assert matches[0].candidate.url == URL_245127 and matches[0].score == 100.0
    source.use_embedded = False
    assert all(m.score < 100.0 for m in find_matches(source, path))


def test_an_address_that_is_not_in_the_album_list_is_not_trusted(tmp_path):
    from bdnex.importer.matching import find_matches
    from bdnex.importer.source import Candidate
    other = Candidate("999", "https://www.bedetheque.com/BD-Autre-Tome-1-Rien-999.html", "autre tome 1 rien", 1)
    source = source_with(other)  # the list does not have album 245127 (stale tag, wrong id, list older than the album)
    matches = find_matches(source, tagged_cbz(tmp_path))
    assert all(m.score < 100.0 for m in matches) and URL_245127 not in [m.candidate.url for m in matches]


def test_the_candidate_is_the_albums_own_entry_whatever_the_address_style(tmp_path):
    from bdnex.importer.matching import find_matches
    from bdnex.importer.source import Candidate
    entry = Candidate("245127", URL_245127, "nains tome 1 redwin de la forge", 1)
    source = source_with(entry)
    mobile = "http://m.bedetheque.com/BD-Nains-Tome-1-Redwin-de-la-Forge-245127.html?x=1"
    matches = find_matches(source, tagged_cbz(tmp_path, mobile))
    assert matches[0].candidate is entry and matches[0].score == 100.0


def test_a_pdf_that_names_its_album_matches_it_first(tmp_path, make_pdf):
    import pymupdf
    from bdnex.importer.bedetheque import Bedetheque
    from bdnex.importer.matching import find_matches
    from bdnex.library import Library
    from bdnex.library.scan import inspect_file, read_embedded
    from bdnex.importer.source import Candidate
    url = "https://www.bedetheque.com/BD-Nains-Tome-1-Redwin-de-la-Forge-245127.html"
    source = Bedetheque(Library(":memory:"), fetch=lambda url: b"", sleep=lambda s: None)
    source._index = [Candidate("245127", url, "nains tome 1 redwin de la forge", 1)]
    path = make_pdf("whatever.pdf")
    assert read_embedded(path) is None and inspect_file(path).has_metadata is False
    with pymupdf.open(path) as doc:  # what `bdnex write` does to a PDF with write.pdf: tag
        doc.embfile_add("ComicInfo.xml", f"<ComicInfo><Series>Nains</Series><Web>{url}</Web></ComicInfo>".encode())
        doc.saveIncr()
    assert read_embedded(path)["Web"] == url
    info = inspect_file(path)
    assert info.has_metadata is True and info.embedded["Series"] == "Nains" and info.format == "pdf"
    matches = find_matches(source, path)
    assert matches[0].candidate.url == url and matches[0].score == 100.0


# ------------------------------------------------------------------ the score says where its points come from
def test_a_match_says_what_moved_its_score():
    from bdnex.importer.matching import rerank
    from bdnex.importer.source import Candidate

    same, other = Candidate("1", "u1", "nains", 2), Candidate("2", "u2", "nains", 5)
    ranked = rerank("Nains 2", [(same, 80.0), (other, 80.0)])
    assert ranked[0].candidate is same and ranked[0].score == 85 and "found: +5" in ranked[0].parts[0]
    assert ranked[1].score == 65 and "-15" in ranked[1].parts[0]


def test_the_weights_of_the_configuration_replace_the_defaults():
    from bdnex.importer.matching import rerank
    from bdnex.importer.source import Candidate

    class Source:
        weights = {"volume_match": 1.0}

    (match,) = rerank("Nains 2", [(Candidate("1", "u1", "nains", 2), 80.0)], source=Source())
    assert match.score == 81


def test_the_title_score_is_explained_and_unchanged(tmp_path):
    from helpers import FakeWeb

    plugin = Bedetheque(Library(tmp_path / "e.sqlite"), fetch=FakeWeb(), sleep=lambda s: None)
    plugin.update_sitemaps()
    cand, score = plugin.candidates("Nains Redwin de la forge", limit=1)[0]
    explained, parts = plugin.explain("Nains Redwin de la forge", cand)
    assert explained == score and any("words of the name found" in p for p in parts)


def test_the_album_list_is_kept_small_a_slotted_candidate_and_the_words_as_arrays():
    """373,000 albums are held in memory: a `__dict__` for each candidate and a list of Python ints for each word were most of it."""
    import pickle
    from array import array

    from bdnex.importer.source import Candidate

    one = Candidate("1", "https://www.bedetheque.com/BD-Nains-Tome-1-1.html", "nains 1", 1)
    assert not hasattr(one, "__dict__") and one == Candidate("1", "https://www.bedetheque.com/BD-Nains-Tome-1-1.html", "nains 1", 1)
    assert pickle.loads(pickle.dumps(one)) == one and hash(one) == hash(Candidate("1", one.url, "nains 1", 1)) and one.kind == "series"
    with pytest.raises(Exception):
        one.name = "x"  # (still frozen)
    assert array("I").itemsize == 4


def test_the_word_index_holds_its_positions_in_arrays_and_finds_the_same_albums(source):
    from array import array

    postings = source._word_index()
    assert postings and all(type(positions) is array for positions in postings.values())
    assert sorted(source._pool(["nains"])) == sorted(pos for pos, cand in enumerate(source._load_index()) if "nains" in cand.name.split())


@pytest.mark.parametrize("short, full, dropped", [
    ("cass", "casse", True), ("fantme", "fantome", True), ("gnral", "general", True), ("tte", "tete", True),
    ("casque", "casse", False),  # a letter that is not an accented one is not "dropped"
    ("cass", "cassis", False), ("abc", "abc", False), ("ab", "abcd", False),
])
def test_a_word_that_lost_its_accented_letters(short, full, dropped):
    from bdnex.importer.bedetheque.bedetheque import drops_accents

    assert drops_accents(short, full) is dropped


def test_an_album_whose_words_are_all_there_but_one_lost_its_accent_still_scores_high():
    from bdnex.importer.bedetheque.bedetheque import Bedetheque

    cand = Candidate("1", "https://www.bedetheque.com/BD-Blueberry-Tome-18-Nez-casse-640.html", "blueberry 18 nez casse", 18)
    exact, _ = Bedetheque._score_parts("lieutenant blueberry charlier giraud nez casse".split(), cand)
    lost, _ = Bedetheque._score_parts("lieutenant blueberry charlier giraud nez cass".split(), cand)
    assert lost >= 70 and lost < exact  # (it was 51: "cass" was not "casse")


@pytest.mark.parametrize("name, words", [
    ("La Digue (Corbeyran, Alfred).cbr", "Corbeyran Alfred"),
    ("La Guerre des Boutons (Soleilhac).cbr", "Soleilhac"),
    ("Dolores (Baltus, Schuiten, Peeters) (1991).cbr", "Baltus Schuiten Peeters"),  # a year in its own group is not a name
    ("Moi (Bruneau-Bonacorsi)(2020).cbr", "Bruneau Bonacorsi"),
    ("Le Voyage (OS).cbr", ""), ("Le Voyage (HD).cbz", ""), ("Le Voyage (fr).cbz", ""),  # what a group says about the file
    ("Le Voyage (2015).cbz", ""), ("Le Voyage (T3).cbz", ""), ("Le Voyage [Hugot].cbz", ""),  # a year, a volume, a bracket group
    ("Le Voyage (a b c d e).cbz", ""),  # too many words for names
    ("Le Voyage.cbz", ""),
])
def test_group_words_are_the_names_in_the_parentheses_of_a_file_name(name, words):
    from bdnex.importer.matching import group_words

    assert group_words("/x/" + name) == words


def test_the_names_of_the_parentheses_are_one_more_query_and_the_album_that_carries_them_wins():
    """`La Digue (Corbeyran, Alfred)`: the album list tells homonyms apart by their authors (`Digue-Corbeyran-Alfred-La-Digue`); the query without
    the parentheses scored them below `Digue-Fortemps` and `Digue-Mykoze`, which lack the authors."""
    from bdnex.importer.matching import find_matches, queries_for

    path = "/x/OneShot/La Digue (Corbeyran, Alfred).cbr"
    assert queries_for(path)[0] == "La Digue" and "La Digue Corbeyran Alfred" in queries_for(path)
    right = Candidate("1", "https://x/BD-Digue-Corbeyran-Alfred-La-Digue-21096.html", "Digue Corbeyran Alfred La Digue")
    wrong = Candidate("2", "https://x/BD-Digue-Fortemps-La-digue-149868.html", "Digue Fortemps La digue")

    class Source:
        def candidates(self, query, limit=5):  # (what the title score gives: the names count only when they are in the query)
            return [(wrong, 74.0), (right, 59.0)] if "Corbeyran" not in query else [(right, 88.0), (wrong, 40.0)]

    first = find_matches(Source(), path)[0]
    assert first.candidate is right and first.score > 90  # 88 + the bonus of an address that has every name of the file
    assert find_matches(Source(), "/x/OneShot/La Digue.cbr")[0].candidate is wrong  # nothing in parentheses: as before


def test_a_number_in_the_albums_own_title_is_not_a_volume_when_the_file_names_none():
    """`La Légende des 20 siècles` was read as volume 20, so tome 1 of the series of that name (which has `20` in its title) was capped as the wrong tome."""
    from bdnex.importer.matching import NO_VOLUME_CAP, VOLUME_MISMATCH_CAP, rerank

    tome = Candidate("1", "https://x/BD-Legende-des-20-siecles-Tome-1-La-Legende-des-20-siecles-327066.html", "legende 20 siecles 1 legende 20 siecles", volume=1)
    got = rerank("La Legende des 20 siecles", [(tome, 86.0)], wanted=[20], bare_numbers=True)[0]
    assert got.score == 86.0 and any("word of the album's title" in p for p in got.parts)  # no cap, no penalty
    assert rerank("La Legende des 20 siecles", [(tome, 86.0)], wanted=[20], bare_numbers=False)[0].score <= VOLUME_MISMATCH_CAP  # `T20` says a volume: as before
    other = Candidate("2", "https://x/BD-Legende-de-Maian-Tome-11-214903.html", "legende maian 11", volume=11)
    assert rerank("Legende", [(other, 86.0)], wanted=[20], bare_numbers=True)[0].score <= VOLUME_MISMATCH_CAP  # 20 is not in its title
    integral = Candidate("3", "https://x/BD-Gnomes-de-Troy-INT-1-a-4-545749.html", "gnomes troy 1 4", volume=None)
    assert rerank("Gnomes de Troy 01", [(integral, 100.0)], wanted=[1], bare_numbers=True)[0].score <= NO_VOLUME_CAP  # `1-a-4` is a range, not a title


@pytest.mark.parametrize("name, url, tail", [
    ("Le Politique descend du singe (Morchoisne).cbr", "BD-Ces-qui-nous-gouvernent-Ces-primates-qui-nous-gouvernent-Le-politique-descend-du-singe-182023.html", True),
    ("Le Politique descend du singe (Morchoisne).cbr", "BD-AUT-Morchoisne-L-homme-politique-descend-du-singe-64201.html", False),  # the same words, not the same title
    ("Le Voyage.cbr", "BD-Autre-serie-Le-Voyage-1.html", False),  # two words: a short title ends many addresses
    ("Le Grand Vide Cosmique 2.cbr", "BD-Serie-Le-Grand-Vide-Cosmique-2-9.html", False),  # a number in the name: not decided here
    ("Les Nouvelles Aventures de Zoe.cbr", "BD-Les-Nouvelles-Aventures-de-Zoe-12.html", False),  # nothing before the title: the words count already says it
])
def test_an_address_that_ends_with_the_files_whole_title(name, url, tail):
    from bdnex.importer.matching import title_tail

    assert title_tail("/x/" + name, Candidate("1", "https://www.bedetheque.com/" + url, "x")) is tail


def test_an_album_whose_address_ends_with_the_files_title_has_a_floor_under_a_long_series_name():
    """`Le Politique descend du singe`: 69 for the right album (its series name is long), 95 for another book of the same author."""
    from bdnex.importer.matching import TITLE_TAIL_FLOOR, find_matches

    path = "/x/OneShot/Le Politique descend du singe (Morchoisne).cbr"
    right = Candidate("2", "https://x/BD-Ces-qui-nous-gouvernent-Ces-primates-qui-nous-gouvernent-Le-politique-descend-du-singe-182023.html",
                      "ces qui nous gouvernent ces primates qui nous gouvernent politique descend singe")

    class Source:
        def candidates(self, query, limit=5):
            return [(right, 68.9)]

    first = find_matches(Source(), path)[0]
    assert first.candidate is right and first.score == TITLE_TAIL_FLOOR and any("ends with the file's whole title" in p for p in first.parts)
