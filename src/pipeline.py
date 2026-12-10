"""End-to-end crawl pipeline for Merchant Scroll.

Discovers new Pauper tournaments on MTGO, crawls those not already
stored locally, refreshes active leagues and recent empty placeholders,
enriches with color data, updates the index, and writes the info.json
timestamp.
"""

import html
import json
import os
import shutil
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlencode

import requests

from .classifier import (
    classify_and_normalize_labels,
    enrich_archetypes,
    load_archetype_dictionary,
    rebuild_archetype_dictionary,
)
from .crawler import crawl_decks, crawl_tournaments
from .deck_stats import rebuild_deck_profiles
from .meta_stats import rebuild_metagame_timeline
from .pauperwave_crawler import (
    discover_pauperwave_files,
    fetch_markdown,
    parse_tournament_file,
)
from .player_stats import rebuild_player_profiles
from .refresh_policy import (
    lacks_match_results,
    prune_empty_raw_files,
    save_tournament_if_nonempty,
    should_crawl_mtgo,
    should_import_pauperwave,
    stored_deck_counts,
)
from .saver import encode_json, write_json
from .scryfall import (
    build_color_lookup,
    build_first_art_lookup,
    download_default_cards,
    download_oracle_cards,
)
from .utils import canonical_starttime, extract_date, load_unique_tournaments

RAW_DIR = Path("assets/pauper/raw")
INDEX_PATH = Path("assets/pauper/index.json")
INFO_PATH = Path("assets/pauper/info.json")
CARD_ART_PATH = Path("assets/pauper/card-art.json")
CARD_ART_UNRESOLVED = "_unresolved"
SHARE_DIR = Path("d")
SITE_URL = "https://www.mttmzz.it/merchantscroll"
COLOR_NAMES = {"W": "White", "U": "Blue", "B": "Black", "R": "Red", "G": "Green"}


def discover_pauper_urls() -> list[str]:
    """Return tournament URLs filtered to Pauper only, sorted newest first."""
    urls = crawl_tournaments()
    pauper = [u for u in urls if "/pauper-" in u.lower()]
    return sorted(pauper, key=extract_date, reverse=True)


def site_name_from_url(url: str) -> str:
    return url.rstrip("/").split("/")[-1]


def crawl_new_tournaments(
    color_lookup: dict[str, list[str]],
) -> tuple[list[str], bool]:
    """Crawl new Pauper tournaments and refresh leagues or empty placeholders.

    Returns ``(saved_site_names, data_changed)``.
    """
    print("Discovering tournaments from mtgo.com...")
    urls = discover_pauper_urls()
    print(f"Found {len(urls)} Pauper tournament(s) on MTGO.")

    counts = stored_deck_counts(RAW_DIR)
    existing = set(counts)
    today = datetime.now().date()
    to_crawl: list[tuple[str, str]] = []
    seen: set[str] = set()
    for url in urls:
        site_name = site_name_from_url(url)
        if site_name in seen:
            continue
        seen.add(site_name)
        if should_crawl_mtgo(
            site_name,
            exists=site_name in existing,
            stored_deck_count=counts.get(site_name),
            missing_results=site_name in existing
            and lacks_match_results(RAW_DIR / f"{site_name}.json"),
            today=today,
        ):
            to_crawl.append((url, site_name))

    if not to_crawl:
        print("No new tournaments to crawl.")
        return [], False

    new_count = sum(1 for _, sn in to_crawl if sn not in existing)
    refresh_count = len(to_crawl) - new_count
    print(
        f"{len(to_crawl)} tournament(s) to crawl" f" ({new_count} new, {refresh_count} refresh).\n"
    )
    RAW_DIR.mkdir(parents=True, exist_ok=True)

    saved: list[str] = []
    changed = False
    for url, site_name in to_crawl:
        print(f"  Crawling {site_name}...")
        try:
            data = crawl_decks(url, color_lookup=color_lookup)
        except requests.exceptions.RequestException as e:
            print(f"  Skipped ({e}).")
            continue
        if data is None:
            print("  Skipped (crawl failed).")
            continue

        archetype_map = load_archetype_dictionary()
        if archetype_map:
            enrich_archetypes(data, archetype_map)

        wrote, deck_count = save_tournament_if_nonempty(RAW_DIR, site_name, data)
        if wrote:
            changed = True
        if deck_count > 0:
            saved.append(site_name)

        # Bursting the tournament pages makes mtgo.com answer with a stub that
        # carries no decklist JSON, so pace them.
        time.sleep(1)

    print(f"\nCrawled {len(saved)} tournament(s) with decklists.")
    return saved, changed


def crawl_pauperwave_tournaments(
    color_lookup: dict[str, list[str]],
    token: str | None = None,
) -> tuple[list[str], bool]:
    """Crawl new Pauperwave IRL tournaments and retry empty placeholders.

    Returns ``(saved_site_names, data_changed)``.
    """
    print("Discovering tournaments from Pauperwave...")
    try:
        files = discover_pauperwave_files(token=token)
    except Exception as e:
        print(f"  Failed to list Pauperwave files: {e}")
        return [], False

    print(f"Found {len(files)} Pauperwave tournament file(s).")

    counts = stored_deck_counts(RAW_DIR)
    to_import: list[tuple[dict, str]] = []
    for file_info in files:
        slug = file_info["name"].replace(".md", "")
        site_name = f"pauperwave-{slug}"
        if should_import_pauperwave(
            site_name,
            exists=site_name in counts,
            stored_deck_count=counts.get(site_name),
        ):
            to_import.append((file_info, site_name))

    if not to_import:
        print("No Pauperwave tournaments to import.")
        return [], False

    new_count = sum(1 for _, sn in to_import if sn not in counts)
    refresh_count = len(to_import) - new_count
    print(
        f"{len(to_import)} Pauperwave tournament(s) to import"
        f" ({new_count} new, {refresh_count} refresh).\n"
    )
    RAW_DIR.mkdir(parents=True, exist_ok=True)

    saved: list[str] = []
    changed = False
    for file_info, site_name in to_import:
        print(f"  Importing {file_info['name']}...")
        try:
            md = fetch_markdown(file_info["download_url"])
            data = parse_tournament_file(md, file_info["name"], color_lookup=color_lookup)
        except Exception as e:
            print(f"  Skipped (error: {e}).")
            continue

        if data is None:
            print("  Skipped (no decklists or unpublished).")
            continue

        wrote, deck_count = save_tournament_if_nonempty(RAW_DIR, site_name, data)
        if wrote:
            changed = True
        if deck_count > 0:
            saved.append(site_name)

    print(f"\nImported {len(saved)} Pauperwave tournament(s) with decklists.")
    return saved, changed


def fix_league_starttimes() -> int:
    """Correct drifted league starttimes in stored raw files.

    MTGO updates a league page's *starttime* when new decks are published,
    but the league week is fixed in the URL slug.  Returns files updated.
    """
    if not RAW_DIR.exists():
        return 0

    fixed = 0
    for path in RAW_DIR.glob("pauper-league-*.json"):
        try:
            data = json.loads(path.read_text())
        except (json.JSONDecodeError, OSError):
            continue
        site_name = data.get("site_name", path.stem)
        canonical = canonical_starttime(site_name, data.get("starttime", ""))
        if canonical != data.get("starttime"):
            data["starttime"] = canonical
            write_json(path, data)
            fixed += 1
    if fixed:
        print(f"Fixed starttime on {fixed} league file(s).")
    return fixed


def rebuild_index() -> bool:
    """Regenerate index.json from raw tournament files, sorted by date desc.

    Returns whether the index content changed.
    """
    if not RAW_DIR.exists():
        print("No raw directory found, skipping index generation.")
        return False

    fix_league_starttimes()
    prune_empty_raw_files(RAW_DIR)

    index = []
    for path, data in load_unique_tournaments(RAW_DIR):
        deck_count = len(data["decklists"])
        site_name = data.get("site_name", path.stem)
        index.append(
            {
                "site_name": path.stem,
                "starttime": canonical_starttime(site_name, data.get("starttime", "")),
                "deck_count": deck_count,
            }
        )

    # Every league in a week shares a starttime, so site_name breaks the tie.
    index.sort(key=lambda x: (x["starttime"], x["site_name"]), reverse=True)
    INDEX_PATH.parent.mkdir(parents=True, exist_ok=True)
    new_text = encode_json(index)
    previous = INDEX_PATH.read_text() if INDEX_PATH.exists() else ""
    INDEX_PATH.write_text(new_text)
    print(f"Index updated: {len(index)} tournaments.")
    return new_text != previous


def write_info():
    """Write info.json with the current UTC timestamp."""
    now = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    INFO_PATH.write_text(json.dumps({"last_update": now}, indent=2))
    print(f"info.json updated: {now}")


def collect_card_names(raw_dir: Path = RAW_DIR) -> set[str]:
    """Every card name currently stored in a tournament file."""
    names: set[str] = set()
    if not raw_dir.exists():
        return names
    for path in raw_dir.glob("*.json"):
        try:
            data = json.loads(path.read_text())
        except (json.JSONDecodeError, OSError):
            continue
        for deck in data.get("decklists", []):
            for section in ("main_deck", "sideboard_deck"):
                for card in deck.get(section, []):
                    name = card.get("card_attributes", {}).get("card_name", "")
                    if name:
                        names.add(name)
    return names


def rebuild_card_art(raw_dir: Path = RAW_DIR) -> int:
    """Write first-printing image URLs for every card name in ``raw_dir``.

    Skips the 80 MB default-cards download when every current name is already
    in the file or was already found to have no Scryfall printing (playtest
    names, typos). A genuinely new name forces a rebuild. Names that left the
    corpus are dropped so the file cannot grow forever.
    """
    names = collect_card_names(raw_dir)
    existing: dict = {}
    unresolved: set[str] = set()
    if CARD_ART_PATH.exists():
        try:
            data = json.loads(CARD_ART_PATH.read_text())
            unresolved = set(data.pop(CARD_ART_UNRESOLVED, []) or [])
            existing = data
        except json.JSONDecodeError:
            existing, unresolved = {}, set()

    if existing and names <= (set(existing) | unresolved):
        payload = _card_art_payload(names, existing)
        encoded = encode_json(payload)
        previous = CARD_ART_PATH.read_text() if CARD_ART_PATH.exists() else ""
        if encoded != previous:
            CARD_ART_PATH.write_text(encoded)
        print(f"Card art unchanged: {_art_count(payload)} cards.")
        return _art_count(payload)

    download_default_cards()
    lookup = build_first_art_lookup()
    payload = _card_art_payload(names, lookup)
    write_json(CARD_ART_PATH, payload)
    print(f"Card art updated: {_art_count(payload)} cards.")
    return _art_count(payload)


def _card_art_payload(names: set[str], lookup: dict) -> dict:
    """Keep resolved URLs plus the names Scryfall has never heard of."""
    payload = {name: lookup[name] for name in sorted(names) if name in lookup}
    missing = sorted(name for name in names if name not in lookup)
    if missing:
        payload[CARD_ART_UNRESOLVED] = missing
    return payload


def _art_count(payload: dict) -> int:
    return sum(1 for key in payload if key != CARD_ART_UNRESOLVED)


def deck_share_text(tournament: dict, deck: dict) -> tuple[str, str]:
    """Return the ``(title, description)`` a link preview shows for one deck."""
    player = deck.get("player") or "Unknown player"
    title = f"{deck.get('archetype') or 'Pauper deck'} by {player}"

    colors = [COLOR_NAMES[c] for c in "WUBRG" if c in (deck.get("colors") or [])]
    results = []
    if (wins := deck.get("wins")) and "wins" in wins:
        results.append(f"{wins['wins']}-{wins.get('losses', 0)}")
    if rank := deck.get("final_rank"):
        suffix = "th" if 10 <= rank % 100 <= 20 else {1: "st", 2: "nd", 3: "rd"}.get(rank % 10, "th")
        results.append(f"{rank}{suffix} place")
    event = ", ".join(
        p for p in (tournament.get("description"), (tournament.get("starttime") or "")[:10]) if p
    )
    parts = ["/".join(colors) or "Colorless", " · ".join(results), event]
    return title, " · ".join(p for p in parts if p)


def rebuild_share_pages(raw_dir: Path = RAW_DIR, out_dir: Path = SHARE_DIR) -> int:
    """Write one static page per deck so shared links preview that deck.

    Link-preview crawlers read ``og:`` tags without running JavaScript, so the
    single ``index.html`` can only ever preview the site itself. Each page at
    ``d/<site_name>/<n>.html`` (``n`` = position in the raw file) carries the
    deck's own tags and sends browsers on to the deck in the main app.
    """
    shutil.rmtree(out_dir, ignore_errors=True)
    image = f"{SITE_URL}/assets/preview.jpg"
    count = 0
    for path in sorted(raw_dir.glob("*.json")):
        tournament = json.loads(path.read_text(encoding="utf-8"))
        site = tournament.get("site_name") or path.stem
        (out_dir / site).mkdir(parents=True, exist_ok=True)
        for i, deck in enumerate(tournament.get("decklists") or []):
            title, desc = (html.escape(s) for s in deck_share_text(tournament, deck))
            query = urlencode({"site": site, "player": deck.get("player") or "", "deck": i})
            # Relative, because Pages serves the site under a project subpath.
            target = f"../../?{query}"
            url = html.escape(f"{SITE_URL}/{out_dir.as_posix()}/{site}/{i}.html")
            (out_dir / site / f"{i}.html").write_text(
                f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>{title}</title>
<meta name="description" content="{desc}">
<meta property="og:type" content="website">
<meta property="og:site_name" content="Merchant Scroll">
<meta property="og:url" content="{url}">
<meta property="og:title" content="{title}">
<meta property="og:description" content="{desc}">
<meta property="og:image" content="{image}">
<meta name="twitter:card" content="summary_large_image">
<meta name="twitter:title" content="{title}">
<meta name="twitter:description" content="{desc}">
<meta name="twitter:image" content="{image}">
<script>location.replace({json.dumps(target)});</script>
</head>
<body><a href="{html.escape(target)}">{title}</a></body>
</html>
""",
                encoding="utf-8",
            )
            count += 1
    return count


def rebuild_derived_artifacts(
    *,
    refresh_dictionary: bool = True,
    write_timestamp: bool = True,
    raw_dir: Path = RAW_DIR,
) -> dict[str, int | bool]:
    """Rebuild indexes, profiles, and archetype labels from raw tournament files.

    Runs in a fixed order so naming is stable before profile aggregation:

    1. Rebuild archetype dictionary from labeled Pauperwave decks
    2. Relabel MTGO decks with the current dictionary and normalize aliases
    3. Rebuild the tournament index
    4. Rebuild player and deck (meta) profiles
    5. Rebuild the metagame timeline
    6. Rebuild first-printing card art for the visual deck view
    7. Rebuild the per-deck share pages that carry link-preview tags

    Returns a summary dict with ``classified``, ``normalized``, and
    ``index_changed`` keys.
    """
    if refresh_dictionary:
        rebuild_archetype_dictionary(raw_dir)

    archetype_map = load_archetype_dictionary()
    classified, normalized = classify_and_normalize_labels(archetype_map, raw_dir=raw_dir)
    if classified:
        print(f"Classified {classified} MTGO decklist(s).")
    if normalized:
        print(f"Archetype labels normalized: {normalized} decklists.")

    index_changed = rebuild_index()
    rebuild_player_profiles(raw_dir=raw_dir)
    rebuild_deck_profiles(raw_dir=raw_dir)
    rebuild_metagame_timeline(raw_dir=raw_dir)
    rebuild_card_art(raw_dir=raw_dir)
    rebuild_share_pages(raw_dir=raw_dir)

    if write_timestamp:
        write_info()

    return {
        "classified": classified,
        "normalized": normalized,
        "index_changed": index_changed,
    }


def run(refresh_scryfall: bool = False) -> tuple[list[str], list[str]]:
    """Full pipeline: download scryfall data, crawl new tournaments, rebuild index.

    Returns:
        ``(crawled_site_names, failed_sources)``. A failed source is reported
        rather than raised so the remaining sources still crawl and commit.
    """
    if refresh_scryfall:
        from .scryfall import DEFAULT_CACHE_PATH, DEFAULT_CARDS_CACHE_PATH

        for path in (DEFAULT_CACHE_PATH, DEFAULT_CARDS_CACHE_PATH, CARD_ART_PATH):
            if path.exists():
                path.unlink()
    download_oracle_cards()

    print("Building color lookup...")
    color_lookup = build_color_lookup()
    print(f"Loaded {len(color_lookup)} card entries.\n")

    rebuild_archetype_dictionary()

    token = os.environ.get("TOKEN") or os.environ.get("GITHUB_TOKEN")
    failed_sources: list[str] = []

    try:
        crawled, mtgo_changed = crawl_new_tournaments(color_lookup)
    except requests.exceptions.RequestException as e:
        print(f"MTGO source unavailable: {e}")
        crawled, mtgo_changed = [], False
        failed_sources.append("mtgo")

    pw_crawled, pw_changed = crawl_pauperwave_tournaments(color_lookup, token=token)

    all_crawled = crawled + pw_crawled
    data_changed = mtgo_changed or pw_changed

    if data_changed:
        rebuild_derived_artifacts(refresh_dictionary=True)
    else:
        pruned = prune_empty_raw_files(RAW_DIR)
        if pruned:
            rebuild_derived_artifacts(refresh_dictionary=False)
        else:
            print("Nothing new — index unchanged.")

    return all_crawled, failed_sources
