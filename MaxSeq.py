import requests
import json
from pathlib import Path
from bs4 import BeautifulSoup
from datetime import datetime, timedelta
import time, re
from lxml import html

COURT_URL = "https://oscn.net/dockets/Search.aspx"
RESULTS_URL = "https://oscn.net/dockets/Results.aspx"


def fetch_court_list(session, cache_file: Path, force_refresh: bool = False):
    """
    Fetch the list of courts from OSCN, with caching.
    Returns a list of {"value": <short_name>, "name": <display_name>}.
    """
    # --- Step 1: check cache ---
    if cache_file.exists() and not force_refresh:
        mtime = datetime.fromtimestamp(cache_file.stat().st_mtime)
        age_days = (datetime.now() - mtime).days

        if age_days < 7:
            print(f"Using cached court list (age {age_days} days)")
            with open(cache_file, "r", encoding="utf-8") as f:
                return json.load(f)
        else:
            print(f"Cache is {age_days} days old, refreshing...")

    # --- Step 2: fetch fresh HTML ---
    print("Fetching court list from OSCN...")
    response = session.get(COURT_URL)
    response.raise_for_status()

    # --- Step 3: parse HTML ---
    soup = BeautifulSoup(response.text, "html.parser")
    select = soup.find("select", {"id": "dblist"})

    if not select:
        raise RuntimeError("Could not find <select id='dblist'> on page!")

    courts = [
        {"value": opt["value"], "name": opt.text.strip()}
        for opt in select.find_all("option")
        if opt.get("value") and opt.get("value") not in ("all", "appellate")
    ]

    # --- Step 4: save to cache ---
    with open(cache_file, "w", encoding="utf-8") as f:
        json.dump(courts, f, ensure_ascii=False, indent=2)
    print(f"Saved {len(courts)} courts to cache ({cache_file})")

    return courts

def get_max_seq(cell, court: str, year: int, seq_num_file: Path):
    case_num = cell.xpath('string(.//a)').strip()
    try:
        max_seq = re.search(r"-(\d+)[A-Z]?$", case_num).group(1)
        row = f"{court},{year},{max_seq}"
        with open(seq_num_file, "a", encoding="utf-8") as f:
            f.write(row + "\n")
        return row
    except AttributeError:
        print(f"Could not find case num in {case_num} for {court}, {year}")
        return None

def load_cached_seq(seq_num_file: Path):
    """Load cached sequence numbers from file."""
    if not seq_num_file.exists():
        return {}

    cache = {}
    with open(seq_num_file, "r", encoding="utf-8") as f:
        for line in f:
            parts = line.strip().split(",")
            if len(parts) != 3:
                continue
            county, year, seq = parts
            cache[(county.strip(), year.strip())] = int(seq.strip())
    return cache


def scrape_seq_nums(session, courts: list, seq_num_file: Path, case_type: str, dcct: str = None, year_start: int = 2015, year_end: int = 2025, force_refresh: bool = False):
    if not force_refresh:
        cached_seq = load_cached_seq(seq_num_file)
    else:
        cached_seq = {}
        # Clear file if force refreshing
        seq_num_file.unlink(missing_ok=True)
    print(cached_seq)
    
    if case_type in ("CF", "CM"):
        dcct = "31" if case_type == "CF" else "32"

    for court in courts:
        for year in range(year_start, year_end + 1):
            key = (court['value'], str(year))
            if key in cached_seq:
                continue
            params = {
                'db' : court["value"],
                'dcct' : dcct,
                'FiledDateL' : f"12-25-{year}",
                'FiledDateH' : f"12-31-{year}",
                'sc' : 'CASENUMBER',
                'sd' : 'DESC'
            }

            response = session.get(RESULTS_URL, params=params)
            tree = html.fromstring(response.text)
            first_row_cell = tree.xpath(f'//table//tr/td[1][contains(normalize-space(.), "{year}")][1]')
            if len(first_row_cell) > 0:
                row = get_max_seq(first_row_cell[0], court['value'], year, seq_num_file)
            else:
                print(f"No results found for court {court['value']} and year {year}, adjusting date range")
                time.sleep(1)
                params['FiledDateL'] = f"09-01-{year}"
                response = session.get(RESULTS_URL, params=params)
                tree = html.fromstring(response.text)
                time_taken = tree.xpath('string(.//span[@class=timeTaken])')
                if re.match(r"500", time_taken):
                    row = f"{court['value']},{year},too many records\n"
                    continue
                first_row_cell = tree.xpath(f'//table//tr/td[1][contains(normalize-space(.), "{year}")][1]')
                if len(first_row_cell) > 0:
                    row = get_max_seq(first_row_cell[0], court['value'], year, seq_num_file)
                else:
                    row = f"{court['value']},{year},too few records\n"
            print(row)
        time.sleep(1)
