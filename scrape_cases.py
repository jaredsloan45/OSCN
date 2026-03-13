import argparse
import sys
import time
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor, as_completed
from tqdm import tqdm
import pandas as pd
from dotenv import load_dotenv
import os
import requests

# Import from existing modules
from MaxSeq import *
from MultiThread import BufferedWriter, Crawler
from CheckDownloads import check_downloads

# Load environment variables
load_dotenv()
user_agent = os.getenv("USER_AGENT_KEY")


# ===================== GLOBALS =====================
BASE_URL = "https://www.oscn.net/dockets/GetCaseInformation.aspx"
CACHE_FILE = Path("courts.json")
HEADERS = {"User-Agent": user_agent}

parser = argparse.ArgumentParser(description="Scrape court dockets from OSCN.")
parser.add_argument("--output-dir", type=str, default="html", help="Directory to save HTML files.")
parser.add_argument("--case-type", type=str, required=True, help="Type of case to scrape (e.g., 'CF', 'CM').")
parser.add_argument("--dcct", type=int, help='DCCT code for searches by case type (e.g. 31 for CF, 32 for CM). Must provide if case type is not "CF" or "CM"')
parser.add_argument("--year-start", type=int, default=2015, help="Starting year for scraping.")
parser.add_argument("--year-end", type=int, default=2025, help="Ending year for scraping.")
parser.add_argument("--threads", type=int, default=15, help="Number of threads to use for scraping.")
parser.add_argument("--reload-courts", action='store_true', help="Force refresh court list from OSCN.")
parser.add_argument("--force-reload", action='store_true', help="Force reload of sequence numbers from OSCN.")
parser.add_argument("--sequences-only", action='store_true', help="Only fetch sequence numbers without scraping.")
parser.add_argument("--validate-only", action='store_true', help="Only validate existing downloads without scraping.")
parser.add_argument("--pause-every", type=int, default=250, help="Number of successful cases before pausing.")
parser.add_argument("--long-delay", type=float, default=1.0, help="Delay (seconds) between pause intervals.")

args = parser.parse_args()
BASE_DIR = Path(args.output_dir)
SEQ_NUM_FILE = Path(f'max_seq_{args.case_type}.txt')
LOG_FILE = Path(f'downloaded_dockets_{args.case_type}.txt')
COMPLETE_BATCHES_FILE = Path(f'complete_batches_{args.case_type}.txt')
INCOMPLETE_COUNTIES = Path(f'incomplete_counties_{args.case_type}.txt')

if args.validate_only:
    print("Validating existing downloads...")
    check_downloads(COMPLETE_BATCHES_FILE, BASE_DIR, INCOMPLETE_COUNTIES, args.case_type)
    print(f"Validation complete. Exiting as --validate-only flag is set. See {INCOMPLETE_COUNTIES} for any mismatches.")
    sys.exit(0)

session = requests.Session()
session.headers.update(HEADERS)
if not user_agent:
    print("WARNING: USER_AGENT_KEY not set in .env file. Do not scrape site without permission.")
    sys.exit(1)

if args.case_type not in ("CF", "CM") and not args.dcct:
    print("ERROR: For case types other than 'CF' or 'CM', you must provide a DCCT code using --dcct.")
    sys.exit(1)

courts = fetch_court_list(session, CACHE_FILE, force_refresh=args.reload_courts)

scrape_seq_nums(session, courts, SEQ_NUM_FILE, args.case_type, args.dcct, year_start=args.year_start, year_end=args.year_end, force_refresh=args.force_reload)
if args.sequences_only:
    print("Sequence numbers updated. Exiting as --sequences-only flag is set.")
    sys.exit(0)

crawler = Crawler(
    case_type=args.case_type,
    years_range=(args.year_start, args.year_end),
    base_dir=BASE_DIR,
    courts=courts,
    base_url=BASE_URL,
    headers=HEADERS,
    seq_num_file=SEQ_NUM_FILE,
    log_file=LOG_FILE,
    complete_batches_file=COMPLETE_BATCHES_FILE,
    incomplete_counties_file=INCOMPLETE_COUNTIES,
    pause_every=args.pause_every,
    long_delay=args.long_delay,
    num_threads=args.threads
)
crawler.crawl()

print("Scraping complete. Validating downloads...")
check_downloads(COMPLETE_BATCHES_FILE, BASE_DIR, INCOMPLETE_COUNTIES, args.case_type)
print(f"Validation complete. See {INCOMPLETE_COUNTIES} for any mismatches.")