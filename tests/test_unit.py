import json
import os
import sys
import unittest

sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from src.utils import (  # noqa: E402
    canonical_starttime,
    extract_date,
    minify_tournament_data,
    normalize_date,
)

SAMPLE_DECK = json.load(open("tests/assets/sample_deck.json"))

SAMPLE_TOURNAMENT = {
    "event_id": "12345",
    "description": "Pauper League",
    "starttime": "2026-06-05",
    "site_name": "pauper-league-2026-06-0510636",
    "player_count": {},
    "decklists": [SAMPLE_DECK],
}


class TestMinifyTournamentData(unittest.TestCase):
    def test_preserves_top_level_fields(self):
        result = minify_tournament_data(SAMPLE_TOURNAMENT)
        self.assertEqual(result["description"], "Pauper League")
        self.assertEqual(result["starttime"], "2026-06-05")
        self.assertEqual(result["site_name"], "pauper-league-2026-06-0510636")

    def test_preserves_player(self):
        result = minify_tournament_data(SAMPLE_TOURNAMENT)
        self.assertEqual(len(result["decklists"]), 1)
        self.assertEqual(result["decklists"][0]["player"], "__forge__")

    def test_preserves_card_name_and_type(self):
        result = minify_tournament_data(SAMPLE_TOURNAMENT)
        deck = result["decklists"][0]
        card = deck["main_deck"][0]
        self.assertIn("card_name", card["card_attributes"])
        self.assertIn("card_type", card["card_attributes"])
        self.assertTrue(len(card["card_attributes"]["card_name"]) > 0)

    def test_strips_extra_card_metadata(self):
        result = minify_tournament_data(SAMPLE_TOURNAMENT)
        card = result["decklists"][0]["main_deck"][0]
        attrs = card["card_attributes"]
        self.assertNotIn("rarity", attrs)
        self.assertNotIn("color", attrs)
        self.assertNotIn("cardset", attrs)
        self.assertNotIn("digitalobjectcatalogid", attrs)

    def test_preserves_qty(self):
        result = minify_tournament_data(SAMPLE_TOURNAMENT)
        card = result["decklists"][0]["main_deck"][0]
        self.assertIn("qty", card)

    def test_preserves_wins_when_present(self):
        deck_with_wins = {**SAMPLE_DECK, "wins": {"wins": 5, "losses": 0}}
        data = {**SAMPLE_TOURNAMENT, "decklists": [deck_with_wins]}
        result = minify_tournament_data(data)
        self.assertEqual(result["decklists"][0]["wins"], {"wins": 5, "losses": 0})

    def test_omits_wins_when_absent(self):
        deck_no_wins = {k: v for k, v in SAMPLE_DECK.items() if k != "wins"}
        data = {**SAMPLE_TOURNAMENT, "decklists": [deck_no_wins]}
        result = minify_tournament_data(data)
        self.assertNotIn("wins", result["decklists"][0])


class TestExtractDate(unittest.TestCase):
    def test_extracts_date_from_url(self):
        url = "https://www.mtgo.com/decklist/pauper-league-2026-06-0510636"
        self.assertEqual(extract_date(url), "2026-06-05")

    def test_returns_fallback_for_no_date(self):
        self.assertEqual(extract_date("no-date-here"), "0000-00-00")


class TestCanonicalStarttime(unittest.TestCase):
    def test_league_uses_site_name_date(self):
        self.assertEqual(
            canonical_starttime("pauper-league-2025-11-2310636", "2026-06-17"),
            "2025-11-23",
        )

    def test_challenge_keeps_starttime(self):
        self.assertEqual(
            canonical_starttime(
                "pauper-challenge-32-2026-06-1412844338",
                "2026-06-14 17:00:00.0",
            ),
            "2026-06-14 17:00:00.0",
        )

    def test_minify_applies_canonical_league_date(self):
        data = {
            **SAMPLE_TOURNAMENT,
            "site_name": "pauper-league-2025-11-2310636",
            "starttime": "2026-06-17",
        }
        result = minify_tournament_data(data)
        self.assertEqual(result["starttime"], "2025-11-23")


class TestRefreshPolicy(unittest.TestCase):
    def test_newest_mtgo_event_age_ignores_pauperwave_and_bad_dates(self):
        import tempfile
        from datetime import date
        from pathlib import Path

        from src.refresh_policy import days_since_newest_mtgo_event, is_active_league

        with tempfile.TemporaryDirectory() as tmp:
            raw = Path(tmp)
            self.assertIsNone(days_since_newest_mtgo_event(raw))
            for stem in (
                "pauper-challenge-32-2026-06-1412844338",
                "pauper-league-2026-02-3110196",
                "pauperwave-2026-06-20-local",
            ):
                (raw / f"{stem}.json").write_text("{}")
            age = days_since_newest_mtgo_event(raw, today=date(2026, 6, 19))
            self.assertEqual(age, 5)
        self.assertFalse(is_active_league("pauper-league-2026-02-3110196"))

    def test_active_league_within_week(self):
        from datetime import date

        from src.refresh_policy import is_active_league

        self.assertTrue(
            is_active_league(
                "pauper-league-2026-06-1710636",
                today=date(2026, 6, 19),
            )
        )
        self.assertFalse(
            is_active_league(
                "pauper-league-2026-06-1010636",
                today=date(2026, 6, 19),
            )
        )

    def test_should_crawl_empty_recent_challenge(self):
        from datetime import date

        from src.refresh_policy import should_crawl_mtgo

        self.assertTrue(
            should_crawl_mtgo(
                "pauper-challenge-32-2026-06-1812844831",
                exists=True,
                stored_deck_count=0,
                today=date(2026, 6, 19),
            )
        )
        self.assertFalse(
            should_crawl_mtgo(
                "pauper-challenge-32-2026-05-1012842105",
                exists=True,
                stored_deck_count=0,
                today=date(2026, 6, 19),
            )
        )

    def test_should_crawl_active_league_with_decks(self):
        from datetime import date

        from src.refresh_policy import should_crawl_mtgo

        self.assertTrue(
            should_crawl_mtgo(
                "pauper-league-2026-06-1710636",
                exists=True,
                stored_deck_count=24,
                today=date(2026, 6, 19),
            )
        )
        self.assertFalse(
            should_crawl_mtgo(
                "pauper-challenge-32-2026-06-1412844338",
                exists=True,
                stored_deck_count=32,
                today=date(2026, 6, 19),
            )
        )

    def test_should_crawl_recent_event_without_results(self):
        import tempfile
        from datetime import date
        from pathlib import Path

        from src.refresh_policy import lacks_match_results, should_crawl_mtgo

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "event.json"
            path.write_text(json.dumps({"decklists": [{"player": "a"}]}))
            self.assertTrue(lacks_match_results(path))
            path.write_text(json.dumps({"decklists": [{"player": "a", "wins": {"wins": "3"}}]}))
            self.assertFalse(lacks_match_results(path))

        for site, expected in (
            ("pauper-challenge-32-2026-06-1812844831", True),
            ("pauper-challenge-32-2026-05-1012842105", False),
        ):
            crawl = should_crawl_mtgo(
                site,
                exists=True,
                stored_deck_count=32,
                missing_results=True,
                today=date(2026, 6, 19),
            )
            self.assertEqual(crawl, expected, site)

    def test_save_tournament_if_nonempty(self):
        import tempfile
        from pathlib import Path

        from src.refresh_policy import save_tournament_if_nonempty

        with tempfile.TemporaryDirectory() as tmp:
            raw = Path(tmp)
            site = "pauper-challenge-empty"
            empty = {
                "site_name": site,
                "description": "Empty",
                "decklists": [],
            }
            changed, count = save_tournament_if_nonempty(raw, site, empty)
            self.assertFalse(changed)
            self.assertEqual(count, 0)
            self.assertFalse((raw / f"{site}.json").exists())

            (raw / f"{site}.json").write_text('{"decklists": []}')
            changed, count = save_tournament_if_nonempty(raw, site, empty)
            self.assertTrue(changed)
            self.assertEqual(count, 0)
            self.assertFalse((raw / f"{site}.json").exists())

            full = {**empty, "decklists": [{"player": "alice", "main_deck": []}]}
            changed, count = save_tournament_if_nonempty(raw, site, full)
            self.assertTrue(changed)
            self.assertEqual(count, 1)
            self.assertTrue((raw / f"{site}.json").exists())

            # mtgo.com's stub page must not wipe a tournament that has decks.
            changed, count = save_tournament_if_nonempty(raw, site, empty)
            self.assertFalse(changed)
            self.assertEqual(count, 0)
            self.assertEqual(json.loads((raw / f"{site}.json").read_text()), full)


class TestClassifyAndNormalize(unittest.TestCase):
    def test_classify_unlabeled_mtgo_deck(self):
        import tempfile
        from pathlib import Path

        from src.classifier import classify_and_normalize_labels

        archetype_map = {
            "Mono Blue Terror": ["Tolarian Terror", "Counterspell", "Thought Scour"],
        }
        tournament = {
            "site_name": "pauper-league-test",
            "decklists": [
                {
                    "player": "alice",
                    "main_deck": [
                        {
                            "qty": "4",
                            "card_attributes": {
                                "card_name": "Tolarian Terror",
                                "card_type": "ISCREA",
                            },
                        },
                        {
                            "qty": "4",
                            "card_attributes": {
                                "card_name": "Counterspell",
                                "card_type": "INSTNT",
                            },
                        },
                        {
                            "qty": "4",
                            "card_attributes": {
                                "card_name": "Thought Scour",
                                "card_type": "SORCRY",
                            },
                        },
                    ],
                    "sideboard_deck": [],
                }
            ],
        }

        with tempfile.TemporaryDirectory() as tmp:
            raw = Path(tmp)
            (raw / "pauper-league-test.json").write_text(__import__("json").dumps(tournament))
            classified, normalized = classify_and_normalize_labels(archetype_map, raw_dir=raw)
            self.assertEqual(classified, 1)
            self.assertEqual(normalized, 0)
            saved = __import__("json").loads((raw / "pauper-league-test.json").read_text())
            self.assertEqual(saved["decklists"][0]["archetype"], "Mono Blue Terror")

            # A stale label follows the current dictionary; an unplaceable deck keeps its own.
            stale = dict(tournament["decklists"][0], archetype="Dimir Terror")
            odd = {"player": "bob", "archetype": "Rogue", "main_deck": [], "sideboard_deck": []}
            tournament["decklists"] = [stale, odd]
            (raw / "pauper-league-test.json").write_text(__import__("json").dumps(tournament))
            classified, _ = classify_and_normalize_labels(archetype_map, raw_dir=raw)
            saved = __import__("json").loads((raw / "pauper-league-test.json").read_text())
            self.assertEqual(classified, 1)
            self.assertEqual(
                [d["archetype"] for d in saved["decklists"]], ["Mono Blue Terror", "Rogue"]
            )


def _deck(*card_names):
    return {
        "main_deck": [
            {"qty": "4", "card_attributes": {"card_name": name, "card_type": "ISCREA"}}
            for name in card_names
        ],
        "sideboard_deck": [],
    }


class TestCardNameNormalization(unittest.TestCase):
    def test_front_face_matches_full_dfc_signature(self):
        from src.classifier import classify_deck

        # Pauperwave and the dataset spell out both faces, MTGO only the front.
        archetype_map = {
            "Izzet Delver": [
                "Delver of Secrets // Insectile Aberration",
                "Counterspell",
                "Lightning Bolt",
            ]
        }
        deck = _deck("Delver of Secrets", "Counterspell", "Lightning Bolt")
        self.assertEqual(classify_deck(deck, archetype_map), "Izzet Delver")

    def test_basics_are_not_signal_but_nonbasic_lands_are(self):
        from src.classifier import _main_deck_card_names

        names = _main_deck_card_names(
            _deck("Island", "Snow-Covered Mountain", "Urza's Tower", "Ponder")
        )
        self.assertEqual(names, {"Urza's Tower", "Ponder"})


class TestMatchArchetype(unittest.TestCase):
    def test_tie_goes_to_the_earlier_dictionary_entry(self):
        from src.classifier import match_archetype

        # Both score 1.0; the popular archetype is listed first and must win.
        archetype_map = {
            "Grixis Affinity": ["Myr Enforcer", "Thoughtcast", "Galvanic Blast"],
            "Dimir Affinity": ["Myr Enforcer", "Thoughtcast", "Galvanic Blast"],
        }
        cards = {"Myr Enforcer", "Thoughtcast", "Galvanic Blast"}
        name, score = match_archetype(cards, archetype_map)
        self.assertEqual(name, "Grixis Affinity")
        self.assertEqual(score, 1.0)

        reordered = dict(reversed(list(archetype_map.items())))
        self.assertEqual(match_archetype(cards, reordered)[0], "Dimir Affinity")

    def test_no_signature_beats_the_threshold(self):
        from src.classifier import classify_deck

        archetype_map = {"Elves": ["Llanowar Elves", "Timberwatch Elf", "Priest of Titania"]}
        self.assertIsNone(classify_deck(_deck("Ponder", "Brainstorm"), archetype_map))


class TestBuildSignatureMap(unittest.TestCase):
    def test_prefers_distinctive_cards_over_shared_staples(self):
        from src.classifier import build_signature_map

        # Lightning Bolt is in every deck of both archetypes, so it carries no
        # signal even though it is the most frequent card.
        arch_decks = {
            "Burn": [
                {"Lightning Bolt", "Fireblast", "Chain Lightning"},
                {"Lightning Bolt", "Fireblast", "Chain Lightning"},
            ],
            "Delver": [
                {"Lightning Bolt", "Delver of Secrets", "Counterspell"},
                {"Lightning Bolt", "Delver of Secrets", "Counterspell"},
            ],
        }
        result = build_signature_map(arch_decks, top_n=2, min_sigs=2)
        self.assertNotIn("Lightning Bolt", result["Burn"])
        self.assertEqual(set(result["Burn"]), {"Fireblast", "Chain Lightning"})

    def test_orders_archetypes_by_deck_count(self):
        from src.classifier import build_signature_map

        arch_decks = {
            "Fringe": [{"Ornithopter", "Frogmite", "Somber Hoverguard"}] * 2,
            "Popular": [{"Ponder", "Brainstorm", "Counterspell"}] * 9,
        }
        self.assertEqual(list(build_signature_map(arch_decks)), ["Popular", "Fringe"])


class TestMergeArchetypeDictionaries(unittest.TestCase):
    def test_baseline_wins_and_mined_entries_come_first(self):
        from src.classifier import merge_archetype_dictionaries

        baseline = {"Elves": ["Timberwatch Elf", "Priest of Titania", "Birchlore Rangers"]}
        derived = {
            "Elves": ["Llanowar Elves", "Fyndhorn Elves", "Elvish Mystic"],
            "Local Brew": ["Squadron Hawk", "Kor Skyfisher", "Battle Screech"],
        }
        merged = merge_archetype_dictionaries(baseline, derived)

        self.assertEqual(merged["Elves"], baseline["Elves"])
        self.assertEqual(list(merged), ["Local Brew", "Elves"])

    def test_rebuild_merges_baseline_with_pauperwave_data(self):
        import tempfile
        from pathlib import Path

        from src.classifier import rebuild_archetype_dictionary

        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            raw = tmp_path / "raw"
            raw.mkdir()
            baseline_path = tmp_path / "paupergeddon.json"
            baseline_path.write_text(
                json.dumps({"Elves": ["Timberwatch Elf", "Priest of Titania", "Quirion Ranger"]})
            )

            local = _deck("Squadron Hawk", "Kor Skyfisher", "Battle Screech", "Prismatic Strands")
            local["archetype"] = "Local Brew"
            (raw / "pauperwave-event.json").write_text(
                json.dumps({"site_name": "pauperwave-event", "decklists": [local, dict(local)]})
            )

            out_path = tmp_path / "pauperwave.json"
            merged = rebuild_archetype_dictionary(
                raw, baseline_path=baseline_path, output_path=out_path
            )

            self.assertEqual(list(merged), ["Local Brew", "Elves"])
            self.assertEqual(merged["Elves"][0], "Timberwatch Elf")
            self.assertEqual(json.loads(out_path.read_text()), merged)


class TestFrontendClassifierParity(unittest.TestCase):
    """index.html reimplements classify_deck; the two must not drift apart."""

    def test_javascript_matches_python(self):
        import shutil
        import subprocess
        import tempfile
        from pathlib import Path

        if shutil.which("node") is None:
            self.skipTest("node is not installed")

        from src.classifier import _main_deck_card_names, match_archetype

        archetype_map = {
            "Grixis Affinity": [
                "Myr Enforcer",
                "Thoughtcast",
                "Galvanic Blast",
                "Seat of the Synod",
            ],
            "Izzet Delver": [
                "Delver of Secrets // Insectile Aberration",
                "Counterspell",
                "Lightning Bolt",
                "Ponder",
            ],
            "Dimir Affinity": ["Myr Enforcer", "Thoughtcast", "Galvanic Blast", "Ponder"],
        }
        decks = [
            _deck("Myr Enforcer", "Thoughtcast", "Galvanic Blast", "Ponder"),
            _deck("Delver of Secrets", "Counterspell", "Lightning Bolt", "Ponder"),
            _deck("Island", "Snow-Covered Island", "Ponder"),
            _deck("Myr Enforcer", "Thoughtcast", "Galvanic Blast", "Seat of the Synod"),
        ]
        expected = []
        for deck in decks:
            name, score = match_archetype(_main_deck_card_names(deck), archetype_map)
            expected.append(name if score >= 0.5 else "")

        html = Path("index.html").read_text()
        start = html.index("const BASIC_LANDS = new Set(")
        end = html.index("/* ── Card preview ── */")
        script = f"""
const archetypeMap = {json.dumps(archetype_map)};
{html[start:end]}
const decks = {json.dumps(decks)};
console.log(JSON.stringify(decks.map(classifyDeck)));
"""
        with tempfile.NamedTemporaryFile("w", suffix=".js", delete=False) as fh:
            fh.write(script)
            script_path = fh.name
        try:
            out = subprocess.run(["node", script_path], capture_output=True, text=True, check=True)
        finally:
            os.unlink(script_path)

        self.assertEqual(json.loads(out.stdout), expected)


class TestVisualTypeOrder(unittest.TestCase):
    """Visual tiles must follow the same Creatures / Spells / Lands order as text."""

    def test_javascript_groups_like_text_mode(self):
        import shutil
        import subprocess
        import tempfile
        from pathlib import Path

        if shutil.which("node") is None:
            self.skipTest("node is not installed")

        html = Path("index.html").read_text()
        start = html.index("function categorizeCards(cards) {")
        end = html.index("/* ── DOM builders ── */")
        cards = [
            {"qty": "4", "card_attributes": {"card_name": "Lightning Bolt", "card_type": "INSTNT"}},
            {"qty": "10", "card_attributes": {"card_name": "Mountain", "card_type": "LAND"}},
            {"qty": "4", "card_attributes": {"card_name": "Goblin Token", "card_type": "ISCREA"}},
            {
                "qty": "2",
                "card_attributes": {"card_name": "Clockwork Percussionist", "card_type": "ISCREA"},
            },
            {"qty": "4", "card_attributes": {"card_name": "Lava Dart", "card_type": "INSTNT"}},
        ]
        script = f"""
{html[start:end]}
const cards = {json.dumps(cards)};
console.log(JSON.stringify(cardsInTypeOrder(cards).map(([name]) => name)));
"""
        with tempfile.NamedTemporaryFile("w", suffix=".js", delete=False) as fh:
            fh.write(script)
            script_path = fh.name
        try:
            out = subprocess.run(["node", script_path], capture_output=True, text=True, check=True)
        finally:
            os.unlink(script_path)

        self.assertEqual(
            json.loads(out.stdout),
            [
                "Goblin Token",
                "Clockwork Percussionist",
                "Lava Dart",
                "Lightning Bolt",
                "Mountain",
            ],
        )


class TestRequiredColors(unittest.TestCase):
    def test_phyrexian_mana_is_not_a_color_requirement(self):
        from src.scryfall import required_colors

        # {R/P} costs 2 life instead, so a blue deck can play Gut Shot.
        self.assertEqual(required_colors({"name": "Gut Shot", "mana_cost": "{R/P}"}), [])
        self.assertEqual(
            required_colors({"name": "Apostle's Blessing", "mana_cost": "{1}{W/P}"}), []
        )

    def test_monocolored_hybrid_is_not_a_color_requirement(self):
        from src.scryfall import required_colors

        self.assertEqual(required_colors({"name": "Flame Javelin", "mana_cost": "{2/R}{2/R}"}), [])

    def test_color_in_an_ability_is_ignored(self):
        from src.scryfall import required_colors

        # Nihil Spellbomb costs {1}; its {B} lives in an optional draw trigger.
        self.assertEqual(required_colors({"name": "Nihil Spellbomb", "mana_cost": "{1}"}), [])

    def test_colorless_card_with_colored_cost_still_requires_it(self):
        from src.scryfall import required_colors

        # Writhing Chrysalis prints as colorless but costs {2}{R}{G}.
        card = {"name": "Writhing Chrysalis", "mana_cost": "{2}{R}{G}", "colors": []}
        self.assertEqual(required_colors(card), ["G", "R"])

    def test_both_faces_count(self):
        from src.scryfall import required_colors

        card = {
            "name": "Fire // Ice",
            "card_faces": [{"mana_cost": "{1}{R}"}, {"mana_cost": "{1}{U}"}],
        }
        self.assertEqual(required_colors(card), ["R", "U"])

    def test_cards_never_cast_contribute_nothing(self):
        from src.scryfall import required_colors

        card = {"name": "Sneaky Snacker", "mana_cost": "{U}{B}"}
        self.assertEqual(required_colors(card), [])


class TestNameVariants(unittest.TestCase):
    def test_split_card_spellings(self):
        from src.scryfall import _name_variants

        self.assertEqual(
            _name_variants("Fire // Ice"),
            {"Fire // Ice", "Fire/Ice", "Fire", "Ice"},
        )

    def test_mojibake_spelling_is_registered(self):
        from src.scryfall import _name_variants

        # MTGO serves this name as UTF-8 bytes reread as Latin-1.
        self.assertIn("Troll of Khazad-dÃ»m", _name_variants("Troll of Khazad-dûm"))

    def test_plain_name_has_no_extra_variants(self):
        from src.scryfall import _name_variants

        self.assertEqual(_name_variants("Counterspell"), {"Counterspell"})


class TestIsPlayable(unittest.TestCase):
    def test_art_series_and_playtest_cards_are_skipped(self):
        from src.scryfall import _is_playable

        art = {
            "name": "Delver of Secrets // Delver of Secrets",
            "legalities": {"pauper": "not_legal"},
        }
        real = {"name": "Counterspell", "legalities": {"pauper": "legal", "modern": "not_legal"}}
        self.assertFalse(_is_playable(art))
        self.assertTrue(_is_playable(real))


class TestFirstPrintArt(unittest.TestCase):
    def test_earliest_paper_expansion_wins(self):
        from src.scryfall import first_print_rank

        ice = {
            "set_type": "expansion",
            "games": ["paper"],
            "released_at": "1995-06-03",
            "set": "ice",
            "collector_number": "61",
        }
        mmq = {
            "set_type": "expansion",
            "games": ["paper"],
            "released_at": "1999-10-04",
            "set": "mmq",
            "collector_number": "61",
        }
        promo = {
            "set_type": "promo",
            "games": ["paper"],
            "promo": True,
            "released_at": "1994-01-01",
            "set": "fnm",
            "collector_number": "1",
        }
        digital = {
            "set_type": "masters",
            "games": ["mtgo"],
            "digital": True,
            "released_at": "1994-01-01",
            "set": "me2",
            "collector_number": "1",
        }
        gold = {
            "set_type": "memorabilia",
            "games": ["paper"],
            "released_at": "1994-01-01",
            "set": "wc00",
            "collector_number": "1",
        }
        self.assertLess(first_print_rank(ice), first_print_rank(mmq))
        mmq["name"] = "Brainstorm"
        ice["name"] = "Brainstorm"
        self.assertLess(first_print_rank(mmq), first_print_rank(ice))
        self.assertLess(first_print_rank({**ice, "name": "Counterspell"}), first_print_rank(promo))
        self.assertLess(first_print_rank(ice), first_print_rank(digital))
        self.assertLess(first_print_rank(ice), first_print_rank(gold))

    def test_lookup_keeps_the_earliest_paper_uris(self):
        import gzip
        import tempfile
        from pathlib import Path

        from src.scryfall import build_first_art_lookup

        legal = {"pauper": "legal"}
        cards = [
            {
                "name": "Brainstorm",
                "oracle_id": "brain",
                "legalities": legal,
                "set_type": "expansion",
                "games": ["paper"],
                "released_at": "1999-10-04",
                "set": "mmq",
                "collector_number": "61",
                "image_uris": {"small": "mmq-s", "normal": "mmq-n"},
            },
            {
                "name": "Brainstorm",
                "oracle_id": "brain",
                "legalities": legal,
                "set_type": "expansion",
                "games": ["paper"],
                "released_at": "1995-06-03",
                "set": "ice",
                "collector_number": "61",
                "image_uris": {"small": "ice-s", "normal": "ice-n"},
            },
            {
                "name": "Fire // Ice",
                "oracle_id": "fireice",
                "legalities": legal,
                "set_type": "expansion",
                "games": ["paper"],
                "released_at": "2001-10-01",
                "set": "apc",
                "collector_number": "128",
                "card_faces": [
                    {"image_uris": {"small": "fi-s", "normal": "fi-n"}},
                    {"image_uris": {"small": "iceface-s", "normal": "iceface-n"}},
                ],
            },
        ]
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "default-cards.jsonl.gz"
            with gzip.open(path, "wt", encoding="utf-8") as fh:
                for card in cards:
                    fh.write(json.dumps(card) + "\n")
            lookup = build_first_art_lookup(path)

        # Brainstorm is pinned to Mercadian Masques even though Ice Age is earlier.
        self.assertEqual(lookup["Brainstorm"], {"s": "mmq-s", "n": "mmq-n"})
        self.assertEqual(lookup["Fire // Ice"], {"s": "fi-s", "n": "fi-n"})
        self.assertEqual(lookup["Fire/Ice"], {"s": "fi-s", "n": "fi-n"})

    def test_rebuild_skips_download_when_every_name_is_already_known(self):
        import tempfile
        from pathlib import Path
        from unittest.mock import patch

        from src import pipeline

        with tempfile.TemporaryDirectory() as tmp:
            raw = Path(tmp) / "raw"
            raw.mkdir()
            (raw / "event.json").write_text(
                json.dumps(
                    {
                        "decklists": [
                            {
                                "main_deck": [
                                    {
                                        "qty": "4",
                                        "card_attributes": {"card_name": "Brainstorm"},
                                    }
                                ],
                                "sideboard_deck": [],
                            }
                        ]
                    }
                )
            )
            art = Path(tmp) / "card-art.json"
            art.write_text(json.dumps({"Brainstorm": {"s": "ice-s", "n": "ice-n"}}))

            with (
                patch.object(pipeline, "CARD_ART_PATH", art),
                patch.object(
                    pipeline,
                    "download_default_cards",
                    side_effect=AssertionError("should not download"),
                ),
            ):
                count = pipeline.rebuild_card_art(raw_dir=raw)

        self.assertEqual(count, 1)

    def test_rebuild_skips_download_for_names_scryfall_never_had(self):
        import tempfile
        from pathlib import Path
        from unittest.mock import patch

        from src import pipeline

        with tempfile.TemporaryDirectory() as tmp:
            raw = Path(tmp) / "raw"
            raw.mkdir()
            (raw / "event.json").write_text(
                json.dumps(
                    {
                        "decklists": [
                            {
                                "main_deck": [
                                    {
                                        "qty": "4",
                                        "card_attributes": {"card_name": "Brainstorm"},
                                    },
                                    {
                                        "qty": "1",
                                        "card_attributes": {
                                            "card_name": "Chizak, Apex Arachnosaur"
                                        },
                                    },
                                ],
                                "sideboard_deck": [],
                            }
                        ]
                    }
                )
            )
            art = Path(tmp) / "card-art.json"
            art.write_text(
                json.dumps(
                    {
                        "Brainstorm": {"s": "mmq-s", "n": "mmq-n"},
                        "_unresolved": ["Chizak, Apex Arachnosaur"],
                    }
                )
            )

            with (
                patch.object(pipeline, "CARD_ART_PATH", art),
                patch.object(
                    pipeline,
                    "download_default_cards",
                    side_effect=AssertionError("should not download"),
                ),
            ):
                count = pipeline.rebuild_card_art(raw_dir=raw)

        self.assertEqual(count, 1)


class TestEnrichDeckColors(unittest.TestCase):
    def _tournament(self, main, sideboard=()):
        def entry(name, card_type="ISCREA", colors=None):
            attrs = {"card_name": name, "card_type": card_type}
            if colors is not None:
                attrs["colors"] = colors
            return {"qty": "4", "card_attributes": attrs}

        return {
            "decklists": [
                {
                    "main_deck": [entry(*c) if isinstance(c, tuple) else entry(c) for c in main],
                    "sideboard_deck": [entry(c) for c in sideboard],
                }
            ]
        }

    def test_sideboard_does_not_recolor_the_deck(self):
        from src.utils import enrich_deck_colors

        lookup = {"Tolarian Terror": ["U"], "Counterspell": ["U"], "Lightning Bolt": ["R"]}
        data = self._tournament(["Tolarian Terror", "Counterspell"], ["Lightning Bolt"])
        enrich_deck_colors(data, lookup)
        self.assertEqual(data["decklists"][0]["colors"], ["U"])

    def test_lands_are_excluded(self):
        from src.utils import enrich_deck_colors

        lookup = {"Ponder": ["U"], "Bojuka Bog": ["B"]}
        data = self._tournament([("Ponder",), ("Bojuka Bog", "LAND  ")])
        enrich_deck_colors(data, lookup)
        self.assertEqual(data["decklists"][0]["colors"], ["U"])

    def test_colorless_deck_gets_c(self):
        from src.utils import enrich_deck_colors

        data = self._tournament(["Gut Shot"])
        enrich_deck_colors(data, {"Gut Shot": []})
        self.assertEqual(data["decklists"][0]["colors"], ["C"])

    def test_unknown_card_falls_back_to_mtgo_colors(self):
        from src.utils import enrich_deck_colors

        # A card too new for the cached Scryfall data still shows its color.
        data = self._tournament([("Darval, Whose Web Protects", "ISCREA", ["COLOR_WHITE"])])
        enrich_deck_colors(data, {})
        self.assertEqual(data["decklists"][0]["colors"], ["W"])

    def test_known_colorless_card_does_not_fall_back(self):
        from src.utils import enrich_deck_colors

        # Gut Shot is in the lookup as [], so MTGO calling it red must not win.
        data = self._tournament([("Gut Shot", "INSTNT", ["COLOR_RED"])])
        enrich_deck_colors(data, {"Gut Shot": []})
        self.assertEqual(data["decklists"][0]["colors"], ["C"])


class TestNormalizeDate(unittest.TestCase):
    def test_iso_date(self):
        self.assertEqual(normalize_date("2026-06-05"), "2026-06-05")

    def test_datetime_with_time(self):
        self.assertEqual(normalize_date("2026-06-05 19:00:00"), "2026-06-05")

    def test_datetime_with_microseconds(self):
        self.assertEqual(normalize_date("2026-06-05 19:00:00.000"), "2026-06-05")


class TestDeckStats(unittest.TestCase):
    def test_archetype_slug(self):
        from src.deck_stats import archetype_slug

        self.assertEqual(archetype_slug("U Terror"), "u-terror")
        self.assertEqual(archetype_slug("  Altar Tron  "), "altar-tron")

    def test_rebuild_deck_profiles(self):
        import tempfile
        from pathlib import Path

        from src.deck_stats import rebuild_deck_profiles

        with tempfile.TemporaryDirectory() as tmp:
            raw = Path(tmp) / "raw"
            out = Path(tmp) / "decks"
            raw.mkdir()

            league = {
                "description": "Pauper League",
                "starttime": "2026-06-05",
                "site_name": "pauper-league-2026-06-0510636",
                "decklists": [
                    {
                        "player": "alice",
                        "archetype": "Mono Blue Terror",
                        "colors": ["U", "R"],
                        "wins": {"wins": "5", "losses": "0"},
                    },
                    {
                        "player": "bob",
                        "archetype": "Mono Blue Terror",
                        "colors": ["U", "R"],
                        "wins": {"wins": "5", "losses": "0"},
                    },
                ],
            }
            challenge = {
                "description": "Pauper Challenge",
                "starttime": "2026-06-14 17:00:00.0",
                "site_name": "pauper-challenge-32-2026-06-1412844338",
                "decklists": [
                    {
                        "player": "alice",
                        "archetype": "Mono Blue Terror",
                        "colors": ["U", "R"],
                        "wins": {"wins": 3, "losses": 2},
                    }
                ],
            }
            (raw / "league.json").write_text(__import__("json").dumps(league))
            (raw / "challenge.json").write_text(__import__("json").dumps(challenge))

            count = rebuild_deck_profiles(raw_dir=raw, profiles_dir=out)
            self.assertEqual(count, 1)

            profile = __import__("json").loads((out / "mono-blue-terror.json").read_text())
            stats = profile["stats"]
            self.assertEqual(stats["total_entries"], 3)
            self.assertEqual(stats["league_entries"], 2)
            self.assertEqual(stats["league_trophies"], 2)
            self.assertEqual(stats["challenge_appearances"], 1)
            self.assertEqual(stats["challenge_wins"], 3)
            self.assertEqual(stats["challenge_losses"], 2)
            self.assertEqual(profile["top_pilots"][0]["player"], "alice")
            self.assertEqual(profile["top_pilots"][0]["count"], 2)

    def test_alias_file_maps_straight_to_canonical_names(self):
        from src.classifier import ALIAS_PATH

        aliases = json.loads(ALIAS_PATH.read_text())
        # canonical_archetype resolves one hop, so a chained alias stays a variant.
        self.assertEqual({k: v for k, v in aliases.items() if v in aliases}, {})

    def test_archetype_alias_merge(self):
        import tempfile
        from pathlib import Path

        from src.deck_stats import rebuild_deck_profiles

        with tempfile.TemporaryDirectory() as tmp:
            raw = Path(tmp) / "raw"
            out = Path(tmp) / "decks"
            raw.mkdir()
            data = {
                "site_name": "pauper-league-2026-06-0510636",
                "description": "Pauper League",
                "starttime": "2026-06-05",
                "decklists": [
                    {
                        "player": "a",
                        "archetype": "White Weenie",
                        "colors": ["W"],
                        "wins": {"wins": "5", "losses": "0"},
                    },
                    {
                        "player": "b",
                        "archetype": "White Weennie",
                        "colors": ["W"],
                        "wins": {"wins": "5", "losses": "0"},
                    },
                ],
            }
            (raw / "league.json").write_text(__import__("json").dumps(data))
            self.assertEqual(rebuild_deck_profiles(raw_dir=raw, profiles_dir=out), 1)
            profile = __import__("json").loads((out / "white-weenie.json").read_text())
            self.assertEqual(profile["stats"]["total_entries"], 2)
            self.assertFalse((out / "white-weennie.json").exists())

    def test_republished_events_count_once(self):
        import json
        import tempfile
        from pathlib import Path

        from src.deck_stats import rebuild_deck_profiles
        from src.player_stats import rebuild_player_profiles

        def deck(player, course=None, wins="5", losses="0"):
            record = {"wins": wins, "losses": losses}
            if course:
                record["loginplayeventcourseid"] = course
            return {"player": player, "archetype": "Elves", "colors": ["G"], "wins": record}

        challenge = {
            "starttime": "2026-06-04 19:00:00.0",
            "player_count": {"tournamentid": "12843773"},
            "decklists": [deck("alice", wins="6", losses="2")],
        }
        files = {
            "pauper-challenge-32-2026-06-0112843773": challenge,
            "pauper-challenge-32-2026-06-0412843773": challenge,
            "pauper-league-2019-02-089081": {"decklists": [deck("alice", "1"), deck("bob", "2")]},
            "pauper-league-2025-05-259081": {"decklists": [deck("alice", "1")]},
        }
        with tempfile.TemporaryDirectory() as tmp:
            raw = Path(tmp) / "raw"
            raw.mkdir()
            for name, data in files.items():
                (raw / f"{name}.json").write_text(json.dumps({**data, "site_name": name}))
            rebuild_deck_profiles(raw_dir=raw, profiles_dir=Path(tmp) / "decks")
            rebuild_player_profiles(raw_dir=raw, profiles_dir=Path(tmp) / "players")

            stats = json.loads((Path(tmp) / "decks" / "elves.json").read_text())["stats"]
            self.assertEqual(stats["league_trophies"], 2)
            self.assertEqual((stats["challenge_wins"], stats["challenge_losses"]), (6, 2))
            alice = json.loads((Path(tmp) / "players" / "alice.json").read_text())
            self.assertEqual(alice["stats"]["league_trophies"], 1)
            self.assertEqual(alice["stats"]["challenge_wins"], 6)
            league = [e for e in alice["recent_entries"] if e["type"] == "league"]
            self.assertEqual([e["date"] for e in league], ["2025-05-25"])

            from src.meta_stats import rebuild_metagame_timeline

            timeline = Path(tmp) / "timeline.json"
            rebuild_metagame_timeline(raw_dir=raw, out_path=timeline)
            events = {e["s"]: e["c"] for e in json.loads(timeline.read_text())["events"]}
            self.assertEqual(
                events,
                {
                    "pauper-challenge-32-2026-06-0412843773": [[0, 1]],
                    "pauper-league-2019-02-089081": [[0, 1]],
                    "pauper-league-2025-05-259081": [[0, 1]],
                },
            )

    def test_irl_name_resolves_to_linked_profile(self):
        import json
        import tempfile
        from pathlib import Path
        from unittest import mock

        from src import player_stats

        with tempfile.TemporaryDirectory() as tmp:
            raw, out = Path(tmp) / "raw", Path(tmp) / "players"
            raw.mkdir()
            identities = Path(tmp) / "identities.json"
            identities.write_text(json.dumps({"Mtgo_User": {"irl_name": "Mario Rossi"}}))
            (raw / "pauperwave-2026-05-01-x.json").write_text(
                json.dumps(
                    {
                        "site_name": "pauperwave-2026-05-01-x",
                        "decklists": [{"player": "Mario Rossi", "final_rank": 1}],
                    }
                )
            )
            (out).mkdir()
            (out / "gone.json").write_text("{}")
            with mock.patch.object(player_stats, "IDENTITIES_PATH", identities):
                player_stats.rebuild_player_profiles(raw_dir=raw, profiles_dir=out)
            self.assertEqual(
                sorted(p.name for p in out.iterdir()), ["mario rossi.json", "mtgo_user.json"]
            )
            profile = json.loads((out / "mario rossi.json").read_text())
            self.assertEqual((profile["username"], profile["stats"]["irl_top8"]), ("mtgo_user", 1))
            # One search row when the display and IRL names coincide, kept outside players/.
            names = json.loads((Path(tmp) / "player-names.json").read_text())
            self.assertEqual(names, [["Mario Rossi", 1]])


class TestCrawlDecksParsing(unittest.TestCase):
    def test_parses_json_without_mangling_names(self):
        from unittest import mock

        from src import crawler

        payload = {
            "description": "Pauper League",
            "starttime": "2026-06-05",
            "player_count": None,
            "decklists": [
                {
                    "player": "untrue",
                    "main_deck": [
                        {
                            "qty": "4",
                            "sideboard": "false",
                            "card_attributes": {"card_name": "Island", "card_type": "LAND"},
                        }
                    ],
                    "sideboard_deck": [],
                }
            ],
        }
        page = f"<script>window.MTGO.decklists.data = {json.dumps(payload)};</script>"
        url = "https://www.mtgo.com/decklist/pauper-league-2026-06-0510636"
        response = mock.Mock(status_code=200, text=page)
        with mock.patch.object(crawler.requests, "get", return_value=response):
            data = crawler.crawl_decks(url)
        self.assertEqual(data["decklists"][0]["player"], "untrue")

        response.text = "<script>window.MTGO.decklists.data = {'a': 1};</script>"
        with mock.patch.object(crawler.requests, "get", return_value=response):
            self.assertIsNone(crawler.crawl_decks(url))


class TestPauperwaveParser(unittest.TestCase):
    def test_placements_sorted_and_empty_file(self):
        from src.pauperwave_crawler import parse_tournament_file

        def block(player, placement=""):
            meta = f"player: {player}\n" + (f"placement: {placement}\n" if placement else "")
            return f"::magic-decklist\n---\n{meta}---\n4 Island\n::\n"

        md = "---\ntitle: x\n---\n" + block("A") + block("B", "top 8") + block("C", "winner")
        decks = parse_tournament_file(md, "2026-05-01-x.md")["decklists"]
        self.assertEqual([d["player"] for d in decks], ["C", "B", "A"])
        self.assertIsNone(parse_tournament_file("---\ntitle: x\n---\nsoon", "2026-05-01-x.md"))


class TestMetaStats(unittest.TestCase):
    """The metagame timeline must stay a faithful, compact census of raw data."""

    def _build(self, tmp):
        from pathlib import Path

        from src.meta_stats import rebuild_metagame_timeline

        raw = Path(tmp) / "raw"
        raw.mkdir()
        out = Path(tmp) / "timeline.json"

        league = {
            "description": "Pauper League",
            "starttime": "2026-06-19",
            "site_name": "pauper-league-2026-06-0510636",
            "decklists": [
                {"player": "alice", "archetype": "Mono Blue Terror"},
                {"player": "bob", "archetype": "Mono Blue Terror"},
                {"player": "carol", "archetype": "Elves"},
                {"player": "dave", "colors": ["U", "B", "R"]},
            ],
        }
        challenge = {
            "description": "Pauper Challenge",
            "starttime": "2026-06-14 17:00:00.0",
            "site_name": "pauper-challenge-32-2026-06-1412844338",
            "decklists": [{"player": "alice", "archetype": "White Weennie"}],
        }
        irl = {
            "description": "Paupergeddon Milano",
            "starttime": "2026-05-01",
            "site_name": "pauperwave-2026-05-01-paupergeddon-milano",
            "decklists": [{"player": "Enrico Rossi", "archetype": "Elves"}],
        }
        empty = {
            "description": "Pauper League",
            "starttime": "2026-06-20",
            "site_name": "pauper-league-2026-06-2010636",
            "decklists": [],
        }
        for name, data in (
            ("league", league),
            ("challenge", challenge),
            ("irl", irl),
            ("empty", empty),
        ):
            (raw / f"{name}.json").write_text(json.dumps(data))

        written = rebuild_metagame_timeline(raw_dir=raw, out_path=out)
        return written, json.loads(out.read_text())

    def test_name_table_is_deduplicated_and_indexed(self):
        import tempfile

        with tempfile.TemporaryDirectory() as tmp:
            _, payload = self._build(tmp)

        names = payload["archetypes"]
        self.assertEqual(len(names), len(set(names)))
        self.assertEqual(
            sorted(names),
            ["Elves", "Mono Blue Terror", "Unclassified", "White Weenie"],
        )
        self.assertEqual(len(payload["slugs"]), len(names))
        self.assertEqual(payload["slugs"][names.index("Mono Blue Terror")], "mono-blue-terror")

    def test_per_event_counts(self):
        import tempfile

        with tempfile.TemporaryDirectory() as tmp:
            written, payload = self._build(tmp)

        self.assertEqual(written, 3)
        names = payload["archetypes"]
        events = {event["s"]: event for event in payload["events"]}

        league = dict((names[idx], count) for idx, count in events["league"]["c"])
        self.assertEqual(league, {"Mono Blue Terror": 2, "Elves": 1, "Unclassified": 1})

    def test_counts_are_sorted_by_descending_count(self):
        import tempfile

        with tempfile.TemporaryDirectory() as tmp:
            _, payload = self._build(tmp)

        counts = [
            count
            for _, count in next(event for event in payload["events"] if event["s"] == "league")[
                "c"
            ]
        ]
        self.assertEqual(counts, sorted(counts, reverse=True))

    def test_event_type_tagging(self):
        import tempfile

        with tempfile.TemporaryDirectory() as tmp:
            _, payload = self._build(tmp)

        types = {event["s"]: event["t"] for event in payload["events"]}
        self.assertEqual(types["league"], "league")
        self.assertEqual(types["challenge"], "challenge")
        self.assertEqual(types["irl"], "irl")

    def test_league_date_comes_from_site_name(self):
        import tempfile

        with tempfile.TemporaryDirectory() as tmp:
            _, payload = self._build(tmp)

        dates = {event["s"]: event["d"] for event in payload["events"]}
        # starttime says 2026-06-19, but the league week in site_name wins.
        self.assertEqual(dates["league"], "2026-06-05")
        self.assertEqual(dates["challenge"], "2026-06-14")

    def test_events_sorted_newest_first(self):
        import tempfile

        with tempfile.TemporaryDirectory() as tmp:
            _, payload = self._build(tmp)

        dates = [event["d"] for event in payload["events"]]
        self.assertEqual(dates, sorted(dates, reverse=True))

    def test_unlabeled_deck_is_unclassified_not_a_color_string(self):
        import tempfile

        with tempfile.TemporaryDirectory() as tmp:
            _, payload = self._build(tmp)

        self.assertIn("Unclassified", payload["archetypes"])
        self.assertNotIn("UBR", payload["archetypes"])

    def test_aliases_are_canonicalized(self):
        import tempfile

        with tempfile.TemporaryDirectory() as tmp:
            _, payload = self._build(tmp)

        self.assertIn("White Weenie", payload["archetypes"])
        self.assertNotIn("White Weennie", payload["archetypes"])

    def test_empty_tournaments_are_skipped(self):
        import tempfile

        with tempfile.TemporaryDirectory() as tmp:
            _, payload = self._build(tmp)

        self.assertNotIn("empty", {event["s"] for event in payload["events"]})

    def test_missing_raw_dir_is_not_fatal(self):
        import tempfile
        from pathlib import Path

        from src.meta_stats import rebuild_metagame_timeline

        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "timeline.json"
            self.assertEqual(
                rebuild_metagame_timeline(raw_dir=Path(tmp) / "absent", out_path=out), 0
            )
            self.assertFalse(out.exists())


class TestDerivedArtifactDeterminism(unittest.TestCase):
    """Rebuilds must not depend on the order the filesystem hands back files.

    ``Path.glob`` yields directory order, which differs between machines and
    after a checkout. Any output that leaks that order rewrites hundreds of
    committed files on every crawl with no change in meaning.
    """

    # Same date on purpose: ties are where insertion order leaks into output.
    TOURNAMENTS = {
        "league-a": {
            "description": "Pauper League",
            "starttime": "2026-06-05",
            "site_name": "pauper-league-2026-06-0510636",
            "decklists": [
                {"player": "alice", "archetype": "Elves", "wins": {"wins": "5", "losses": "0"}},
                {"player": "bob", "archetype": "Affinity", "wins": {"wins": "5", "losses": "0"}},
            ],
        },
        "challenge-b": {
            "description": "Pauper Challenge",
            "starttime": "2026-06-05 17:00:00.0",
            "site_name": "pauper-challenge-32-2026-06-0512844338",
            "decklists": [
                {"player": "alice", "archetype": "Affinity", "wins": {"wins": "3", "losses": "2"}},
                {"player": "carol", "archetype": "Elves", "wins": {"wins": "6", "losses": "1"}},
            ],
        },
        "challenge-c": {
            "description": "Pauper Challenge",
            "starttime": "2026-06-05 21:00:00.0",
            "site_name": "pauper-challenge-32-2026-06-0512844339",
            "decklists": [
                {"player": "alice", "archetype": "Elves", "wins": {"wins": "4", "losses": "3"}},
                {"player": "bob", "archetype": "Elves", "wins": {"wins": "2", "losses": "4"}},
            ],
        },
        # A second league in the same week: leagues take their date from the
        # site_name, so this ties with league-a on starttime exactly.
        "league-d": {
            "description": "Pauper League",
            "starttime": "2026-06-05",
            "site_name": "pauper-league-2026-06-0510637",
            "decklists": [
                {"player": "carol", "archetype": "Affinity", "wins": {"wins": "5", "losses": "0"}},
            ],
        },
    }

    def _raw_dir(self, tmp):
        from pathlib import Path

        raw = Path(tmp) / "raw"
        raw.mkdir()
        for name, data in self.TOURNAMENTS.items():
            (raw / f"{name}.json").write_text(json.dumps(data))
        return raw

    @staticmethod
    def _reversed_glob():
        """Patch Path.glob to hand back files in the opposite order."""
        from pathlib import Path
        from unittest.mock import patch

        original = Path.glob

        def glob(self, pattern, *args, **kwargs):
            return iter(sorted(original(self, pattern, *args, **kwargs), reverse=True))

        return patch.object(Path, "glob", glob)

    def _twice(self, build):
        """Run *build* under both file orders and return the two outputs."""
        import tempfile

        with tempfile.TemporaryDirectory() as tmp:
            forward = build(tmp)
        with tempfile.TemporaryDirectory() as tmp:
            with self._reversed_glob():
                reverse = build(tmp)
        return forward, reverse

    def test_deck_profiles_ignore_file_order(self):
        from pathlib import Path

        from src.deck_stats import rebuild_deck_profiles

        def build(tmp):
            out = Path(tmp) / "decks"
            rebuild_deck_profiles(raw_dir=self._raw_dir(tmp), profiles_dir=out)
            return {p.name: p.read_text() for p in sorted(out.glob("*.json"))}

        forward, reverse = self._twice(build)
        self.assertEqual(sorted(forward), sorted(reverse))
        for name in forward:
            self.assertEqual(forward[name], reverse[name], f"{name} depends on file order")

    def test_player_profiles_ignore_file_order(self):
        from pathlib import Path

        from src.player_stats import rebuild_player_profiles

        def build(tmp):
            out = Path(tmp) / "players"
            rebuild_player_profiles(raw_dir=self._raw_dir(tmp), profiles_dir=out)
            return {p.name: p.read_text() for p in sorted(out.glob("*.json"))}

        forward, reverse = self._twice(build)
        self.assertEqual(sorted(forward), sorted(reverse))
        for name in forward:
            self.assertEqual(forward[name], reverse[name], f"{name} depends on file order")

    def test_pools_file_lands_beside_the_profiles_it_describes(self):
        """The trophy boards are global, so their path must follow the caller.

        A fixed path here would mean any rebuild into a scratch directory, this
        suite included, silently overwrites the live pools.json.
        """
        import tempfile
        from pathlib import Path

        from src.deck_stats import rebuild_deck_profiles
        from src.player_stats import rebuild_player_profiles

        with tempfile.TemporaryDirectory() as tmp:
            raw = self._raw_dir(tmp)
            rebuild_player_profiles(raw_dir=raw, profiles_dir=Path(tmp) / "players")
            rebuild_deck_profiles(raw_dir=raw, profiles_dir=Path(tmp) / "decks")

            pools = json.loads((Path(tmp) / "pools.json").read_text())

        # Both rebuilds merged into one file rather than clobbering each other.
        self.assertEqual(set(pools), {"players", "decks"})
        # All three took one league trophy: the name orders the list, but
        # they share the rank.
        self.assertEqual(pools["players"]["yearly"], ["alice", "bob", "carol"])
        self.assertEqual(pools["players"]["alltime"], ["alice", "bob", "carol"])
        self.assertEqual(pools["players"]["yearly_ranks"], [1, 1, 1])

    def test_ranked_board_shares_ranks_on_ties(self):
        from collections import Counter

        from src.player_stats import ranked_board

        names, ranks = ranked_board(Counter({"d": 1, "a": 5, "c": 3, "b": 3, "e": 1}))
        self.assertEqual(names, ["a", "b", "c", "d", "e"])
        self.assertEqual(ranks, [1, 2, 2, 4, 4])

    def test_metagame_timeline_ignores_file_order(self):
        from pathlib import Path

        from src.meta_stats import rebuild_metagame_timeline

        def build(tmp):
            out = Path(tmp) / "timeline.json"
            rebuild_metagame_timeline(raw_dir=self._raw_dir(tmp), out_path=out)
            return out.read_text()

        forward, reverse = self._twice(build)
        self.assertEqual(forward, reverse)

    def test_tournament_index_ignores_file_order(self):
        from pathlib import Path
        from unittest.mock import patch

        from src import pipeline

        def build(tmp):
            raw = self._raw_dir(tmp)
            out = Path(tmp) / "index.json"
            with patch.object(pipeline, "RAW_DIR", raw), patch.object(pipeline, "INDEX_PATH", out):
                pipeline.rebuild_index()
            return out.read_text()

        forward, reverse = self._twice(build)
        self.assertEqual(forward, reverse)

    def test_truncation_keeps_challenges_over_league_trophies(self):
        """The 25-entry cut must not spend its last slots on league 5-0s.

        A player can trophy the same deck several times in one league week, so
        a date's league rows are both numerous and duplicable, while a
        challenge row carries a rank and a real match record. When a shared
        date straddles the cut, the challenge entries have to survive.
        """
        import tempfile
        from pathlib import Path

        from src.deck_stats import rebuild_deck_profiles

        date = "2026-07-23"
        league = {
            "description": "Pauper League",
            "starttime": date,
            "site_name": f"pauper-league-{date.replace('-', '-')}10855",
            # Same pilot twice, as MTGO really publishes it.
            "decklists": [
                {
                    "player": "duplicate_pilot",
                    "archetype": "Gruul Ponza",
                    "wins": {"wins": "5", "losses": "0"},
                }
                for _ in range(30)
            ],
        }
        challenge = {
            "description": "Pauper Challenge 32",
            "starttime": f"{date} 17:00:00.0",
            "site_name": f"pauper-challenge-32-{date}12848178",
            "decklists": [
                {
                    "player": "winner",
                    "archetype": "Gruul Ponza",
                    "wins": {"wins": "9", "losses": "0"},
                    "final_rank": 1,
                }
            ],
        }

        with tempfile.TemporaryDirectory() as tmp:
            raw = Path(tmp) / "raw"
            raw.mkdir()
            (raw / "league.json").write_text(json.dumps(league))
            (raw / "challenge.json").write_text(json.dumps(challenge))
            out = Path(tmp) / "decks"
            rebuild_deck_profiles(raw_dir=raw, profiles_dir=out)
            profile = json.loads((out / "gruul-ponza.json").read_text())

        entries = profile["recent_entries"]
        self.assertEqual(len(entries), 25)
        self.assertEqual(
            entries[0]["player"],
            "winner",
            "the ranked challenge finish must survive the cut",
        )
        self.assertEqual(entries[0]["final_rank"], 1)
        # Every entry is still counted, only the displayed list is trimmed.
        self.assertEqual(profile["stats"]["total_entries"], 31)

    def test_rebuild_is_idempotent(self):
        """A second rebuild over unchanged raw data must not rewrite anything."""
        import tempfile
        from pathlib import Path

        from src.deck_stats import rebuild_deck_profiles
        from src.player_stats import rebuild_player_profiles

        with tempfile.TemporaryDirectory() as tmp:
            raw = self._raw_dir(tmp)
            decks = Path(tmp) / "decks"
            players = Path(tmp) / "players"

            rebuild_deck_profiles(raw_dir=raw, profiles_dir=decks)
            rebuild_player_profiles(raw_dir=raw, profiles_dir=players)
            first = {
                p.relative_to(tmp).as_posix(): p.read_text()
                for p in sorted([*decks.glob("*.json"), *players.glob("*.json")])
            }

            rebuild_deck_profiles(raw_dir=raw, profiles_dir=decks)
            rebuild_player_profiles(raw_dir=raw, profiles_dir=players)
            second = {
                p.relative_to(tmp).as_posix(): p.read_text()
                for p in sorted([*decks.glob("*.json"), *players.glob("*.json")])
            }

        self.assertEqual(first, second)


class TestSharePages(unittest.TestCase):
    """Each deck gets a static page whose preview names deck, colors and result."""

    def test_page_carries_deck_preview_and_redirect(self):
        import tempfile
        from pathlib import Path

        from src import pipeline

        tournament = {
            "description": "Pauper Challenge 32",
            "starttime": "2026-11-26 20:00:00.0",
            "site_name": "pauper-challenge-32-2026-11-261",
            "decklists": [
                {"player": "a", "archetype": "Bogles"},
                {
                    "player": "Tom & <Jerry>",
                    "archetype": "Jund Wildfire",
                    "colors": ["R", "G", "B"],
                    "wins": {"wins": "6", "losses": "2"},
                    "final_rank": 2,
                },
            ],
        }
        with tempfile.TemporaryDirectory() as tmp:
            raw, out = Path(tmp) / "raw", Path(tmp) / "d"
            raw.mkdir()
            (raw / "t.json").write_text(json.dumps(tournament))
            self.assertEqual(pipeline.rebuild_share_pages(raw_dir=raw, out_dir=out), 2)
            page = (out / tournament["site_name"] / "1.html").read_text()

        self.assertIn('content="Jund Wildfire by Tom &amp; &lt;Jerry&gt;"', page)
        self.assertIn(
            'content="Black/Red/Green · 6-2 · 2nd place · Pauper Challenge 32, 2026-11-26"', page
        )
        self.assertIn("deck=1", page)
        self.assertNotIn("<Jerry>", page)


PAUPERWAVE_LISTING = [
    {"name": "2026-07-11-paupergeddon.md"},
    {"name": "0000-template.md"},
    {"name": "readme.txt"},
]


class TestPauperwaveTokenFallback(unittest.TestCase):
    """A rejected token must not stop the listing of a public repo."""

    def _fake_get(self, status_for_auth):
        class FakeResponse:
            def __init__(self, status_code, payload):
                self.status_code = status_code
                self._payload = payload

            def json(self):
                return self._payload

            def raise_for_status(self):
                if self.status_code >= 400:
                    raise RuntimeError(f"{self.status_code} Client Error")

        calls = []

        def fake_get(url, headers=None, timeout=None):
            authed = "Authorization" in (headers or {})
            calls.append(headers.get("Authorization") if authed else None)
            if authed and status_for_auth >= 400:
                return FakeResponse(status_for_auth, {"message": "Bad credentials"})
            return FakeResponse(200, PAUPERWAVE_LISTING)

        return fake_get, calls

    def test_falls_back_to_anonymous_on_401(self):
        from unittest.mock import patch

        from src import pauperwave_crawler

        fake_get, calls = self._fake_get(401)
        with patch.object(pauperwave_crawler.requests, "get", fake_get):
            files = pauperwave_crawler.discover_pauperwave_files(token="expired")

        self.assertEqual(calls, ["token expired", None])
        self.assertEqual([f["name"] for f in files], ["2026-07-11-paupergeddon.md"])

    def test_token_whitespace_is_stripped(self):
        from unittest.mock import patch

        from src import pauperwave_crawler

        fake_get, calls = self._fake_get(200)
        with patch.object(pauperwave_crawler.requests, "get", fake_get):
            pauperwave_crawler.discover_pauperwave_files(token="  ghp_valid\n")

        self.assertEqual(calls, ["token ghp_valid"])


class TestMtgoDiscovery(unittest.TestCase):
    """A listing without decklist links is a failure, not an empty schedule."""

    LISTING_HTML = """
    <html><body>
      <a href="/decklist/pauper-league-2026-07-3010855">Pauper League</a>
      <a href="/decklist/modern-league-2026-07-3010860">Modern League</a>
      <a href="/decklist/pauper-league-2026-07-3010855">dup</a>
      <a href="/about">About</a>
    </body></html>
    """

    STUB_HTML = "<html><head><title>Access Denied</title></head><body></body></html>"

    def _patch_get(self, html, status=200):
        from unittest.mock import patch

        from src import crawler

        class FakeResponse:
            status_code = status
            text = html
            content = html.encode()

        return patch.object(crawler.requests, "get", lambda *a, **kw: FakeResponse())

    def test_extracts_unique_absolute_urls(self):
        from src.crawler import crawl_tournaments

        with self._patch_get(self.LISTING_HTML):
            urls = crawl_tournaments()

        self.assertEqual(
            urls,
            [
                "https://www.mtgo.com/decklist/modern-league-2026-07-3010860",
                "https://www.mtgo.com/decklist/pauper-league-2026-07-3010855",
            ],
        )

    def test_stub_page_raises_with_diagnostics(self):
        from src.crawler import EmptyListingError, crawl_tournaments

        with self._patch_get(self.STUB_HTML), self.assertRaises(EmptyListingError) as ctx:
            crawl_tournaments(attempts=1)

        message = str(ctx.exception)
        self.assertIn("Access Denied", message)
        self.assertIn("bytes", message)

    def test_retries_connect_timeout_then_succeeds(self):
        from unittest.mock import patch

        from src import crawler
        from src.crawler import crawl_tournaments

        class Ok:
            status_code = 200
            text = self.LISTING_HTML
            content = self.LISTING_HTML.encode()

        calls = {"n": 0}

        def fake_get(*_args, **_kwargs):
            calls["n"] += 1
            if calls["n"] == 1:
                raise crawler.requests.exceptions.ConnectTimeout("timed out")
            return Ok()

        with (
            patch.object(crawler.requests, "get", fake_get),
            patch.object(crawler.time, "sleep"),
        ):
            urls = crawl_tournaments(attempts=3)

        self.assertEqual(calls["n"], 2)
        self.assertEqual(len(urls), 2)

    def test_exhausted_timeouts_reraise(self):
        from unittest.mock import patch

        from src import crawler
        from src.crawler import crawl_tournaments

        def fake_get(*_args, **_kwargs):
            raise crawler.requests.exceptions.ConnectTimeout("timed out")

        with (
            patch.object(crawler.requests, "get", fake_get),
            patch.object(crawler.time, "sleep"),
            self.assertRaises(crawler.requests.exceptions.ConnectTimeout),
        ):
            crawl_tournaments(attempts=3)


class TestHubSync(unittest.TestCase):
    """Only files the run touched are committed to the Hugging Face dataset."""

    def test_diff_reports_new_changed_and_deleted_synced_files(self):
        import tempfile
        from pathlib import Path

        from src.hub import diff, fingerprint

        with tempfile.TemporaryDirectory() as tmp:
            data = Path(tmp)
            (data / "raw").mkdir()
            (data / "raw/kept.json").write_text("{}")
            (data / "raw/edited.json").write_text("{}")
            (data / "raw/pruned.json").write_text("{}")
            (data / "players").mkdir()
            (data / "players/derived.json").write_text("{}")
            before = fingerprint(data)
            self.assertNotIn("players/derived.json", before)

            (data / "raw/edited.json").write_text('{"decklists": []}')
            (data / "raw/pruned.json").unlink()
            (data / "raw/new.json").write_text("{}")
            (data / "info.json").write_text("{}")

            upserts, deletes = diff(before, fingerprint(data))
            self.assertEqual(upserts, ["info.json", "raw/edited.json", "raw/new.json"])
            self.assertEqual(deletes, ["raw/pruned.json"])
            self.assertEqual(diff(before, before), ([], []))


if __name__ == "__main__":
    unittest.main()
