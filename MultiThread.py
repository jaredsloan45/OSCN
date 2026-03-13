import json
import requests, time, random, re
from bs4 import BeautifulSoup
from pathlib import Path
from urllib.parse import urlparse, parse_qs
from tqdm import tqdm
from lxml import html
import gzip
from concurrent.futures import ThreadPoolExecutor, as_completed
import pandas as pd
import threading, queue
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry


# --- Helpers ---
_thread_local = threading.local()


def configure_session(session):
    """Configure session with retry strategy and connection pooling."""
    retries = Retry(total=3, backoff_factor=0.2, status_forcelist=[500, 502, 503, 504])
    adapter = HTTPAdapter(pool_connections=20, pool_maxsize=20, max_retries=retries)
    session.mount("https://", adapter)
    session.mount("http://", adapter)

def get_session(headers):
    """Get or create thread-local session with given headers."""
    if not hasattr(_thread_local, "session"):
        s = requests.Session()
        s.headers.update(headers)
        configure_session(s)
        _thread_local.session = s
    return _thread_local.session



def load_dict(dictfile) -> dict:
    """Reads in stored text files of form "county,year,value" as dicts (county, year): value"""
    dict = {}
    if not dictfile.exists():
        return dict
    with open(dictfile, 'r', encoding="utf-8") as f:
        for line in f:
            parts = line.strip().split(",")
            if len(parts) != 3:
                continue
            county, year, value = parts
            dict[(county, year)] = value
    return dict

def load_cache(fname) -> set:
    """Load set of already-downloaded cases from log file."""
    downloads = set()
    if not fname.exists():
        return downloads
    with open(fname, 'r', encoding="utf-8") as f:
        for line in f:
            parts = line.strip().split(",")
            if len(parts) != 3:
                continue
            county, year, value = parts
            downloads.add((county.strip(), year.strip(), value.strip()))
    return downloads




def parse_case_links(tree):
    """Extract case parameters and numbers from HTML tree."""
    rows = tree.xpath("//table[contains(@class, 'multipleRecords')]//tr[contains(@class, 'tablerow')]")
    params_list = []
    for row in rows:
        link = row.xpath(".//a[1]")
        if not link:
            continue
        link = link[0]
        href = link.get('href')
        if not href:
            continue
        parsed_link = urlparse(href)
        params = {k : v[0] for k, v  in parse_qs(parsed_link.query).items()}
        full_case_num = link.text
        params_list.append([params, full_case_num])
    return params_list







class BufferedWriter:
    """Asynchronously buffers and writes HTML files with periodic flushing."""
    def __init__(self, base_dir, log_file, batch_file, crawler, flush_interval=180, max_buffer_size=500):
        self.base_dir = Path(base_dir)
        self.log_file = Path(log_file)
        self.batch_file = Path(batch_file)
        self.crawler = crawler
        self.flush_interval = flush_interval
        self.max_buffer_size = max_buffer_size

        self.queue = queue.Queue()
        self.buffer = []      # [(county, year, case_number, html_text)]
        self._stop_event = threading.Event()
        self.thread = threading.Thread(target=self._loop, daemon=True)
        self.thread.start()

    # -------------------- public API --------------------

    def add(self, county, year, case_number, html_text):
        """Add scraped HTML for later writing (thread-safe)."""
        self.queue.put(("__add__", county, year, case_number, html_text))

    def log_batch(self, county, year, num_cases):
        """Write batch-completion entry to file immediately."""
        self.queue.put(("__log_batch__", county, year, num_cases))

    def flush(self):
        """Force immediate flush."""
        self.queue.put(("__flush__",))

    def stop(self):
        """Stop writer thread, ensuring all data is flushed."""
        self.queue.join()
        self._stop_event.set()
        self.queue.put(None)
        self.thread.join()

    # -------------------- internal loop --------------------

    def _loop(self):
        """Internal loop for buffering queue processing."""
        self.error= None
        last_flush = time.time()

        try:
            while not self._stop_event.is_set():
                try:
                    item = self.queue.get(timeout=1)
                except queue.Empty:
                    item = None

                if item is None:
                    # flush periodically even if no new items
                    if time.time() - last_flush > self.flush_interval and self.buffer:
                        self._do_flush()
                        last_flush = time.time()
                    continue

                action = item[0]

                if action == "__add__":
                    _, county, year, case_number, html_text = item
                    self.buffer.append((county, year, case_number, html_text))
                    if len(self.buffer) >= self.max_buffer_size:
                        self._do_flush()
                        last_flush = time.time()
                    self.queue.task_done()

                elif action == "__log_batch__":
                    _, county, year, num_cases = item
                    with open(self.batch_file, "a", encoding="utf-8") as bf:
                        bf.write(f"{county},{year},{num_cases}\n")
                    self.queue.task_done()


                elif action == "__flush__":
                    self._do_flush()
                    last_flush = time.time()
                    self.queue.task_done()

            # Final flush on shutdown
            self._do_flush()
        except Exception as e:
            self.error = e
            self._stop_event.set()
            while not self.queue.empty():
                try:
                    self.queue.get_nowait()
                except queue.Empty:
                    break

    # -------------------- file writes --------------------

    def _do_flush(self):
        """Write buffered HTML files + logs."""
        if not self.buffer:
            return

        by_folder = {}
        for county, year, case_number, html_text in self.buffer:
            by_folder.setdefault((county, year), []).append((case_number, html_text))

        finished_batches = []

        for (county, year), cases in by_folder.items():
            folder = self.base_dir / county / str(year) / self.crawler.case_type
            folder.mkdir(parents=True, exist_ok=True)
            end_of_batch = False

            seen_in_batch = {}
            for case_number, html_text in cases:
                base_name = f"{county}_{case_number}"
                suffix = seen_in_batch.get(case_number, 0)
                seen_in_batch[case_number] = suffix + 1
                if suffix > 0:
                    filepath = folder / f"{base_name}_{suffix}.html.gz"
                else:
                    filepath = folder / f"{base_name}.html.gz"

                with gzip.open(filepath, "wt", encoding="utf-8") as f:
                    f.write(html_text)
                # write case log
                with open(self.log_file, "a", encoding="utf-8") as lf:
                    lf.write(f"{county},{year},{case_number}\n")
                docket_num = re.search(r'-(\d+)[A-Z]?$', case_number)
                if docket_num:
                    if int(docket_num.group(1)) == int(self.crawler.seq_nums.get((county, year), 0)):
                        end_of_batch = True
            with self.crawler.fail_lock:
                failed = (county,year) in self.crawler.has_failures

            self.crawler.county_totals[(county, year)] += len(cases)
            print(f"{county, year}: {len(cases)}")
            if end_of_batch and not failed:
                finished_batches.append(f"{county},{year},{self.crawler.county_totals.get((county, year))}\n")

        if len(finished_batches)>0:
            with open(self.batch_file, "a", encoding="utf-8") as bf:
                bf.writelines(finished_batches)

        print(f"[Writer] Flushed {len(self.buffer)} cases.")
        self.buffer.clear()


class Crawler:
    """Orchestrates multi-threaded case docket downloading."""
    def __init__(
            self, 
            case_type: str, 
            years_range: tuple, 
            base_dir: Path, 
            courts: list, 
            base_url: str, 
            headers: dict, 
            seq_num_file: Path, 
            log_file: Path, 
            complete_batches_file: Path, 
            incomplete_counties_file: Path, 
            pause_every=500, 
            long_delay=1.0, 
            num_threads=15):
        self.case_type = case_type
        self.years_range = years_range
        self.base_dir = base_dir
        self.courts = courts
        self.base_url = base_url
        self.headers = headers
        self.pause_every = pause_every
        self.long_delay = long_delay
        self.success_count = 0
        self.num_threads = num_threads

        self.seq_num_file = seq_num_file
        self.log_file = log_file
        self.complete_batches_file = complete_batches_file
        self.incomplete_counties_file = incomplete_counties_file


        self.seq_nums = load_dict(self.seq_num_file)
        self.downloaded = load_cache(self.log_file)
        self.complete_batches = load_dict(self.complete_batches_file)   
        self.county_totals = {}
        self.failed_cases = []
        self.has_failures = set()
        self.fail_lock = threading.Lock()

        self.writer = BufferedWriter(
            self.base_dir, 
            self.log_file, 
            self.complete_batches_file,
            self,  # writer holds reference back to crawler
            flush_interval=120, 
            max_buffer_size=750
        )
        self.success_count = 0

    def log_case(self, county: str, year: str, case_number: str):
        """Append a completed case to the log file."""
        with open(self.log_file, "a", encoding="utf-8") as f:
            f.write(f"{county},{year},{case_number}\n")

    def fetch_docket(self, params, case_number):
        """Fetch a single docket from the server."""
        session = get_session(self.headers)
        try:
            response = session.get(self.base_url, params=params)
        except Exception as e:
            print(f"Failed to fetch case {case_number}: {e}")
            with self.fail_lock:
                self.failed_cases.append(params)
            return None
        if response.status_code not in [200, 201]:
            print(f"Bad status code {response.status_code} for {params}")
            with self.fail_lock:
                self.failed_cases.append(params)
            return None
        return response
    
    def process_case(self, county, year, case_number):
        """Process a single case and fetch its docket."""
        num_processed = 0
        params = {
            'db': county,
            'number': case_number
        }
        result = self.fetch_docket(params, case_number)
        if result is None:
            with self.fail_lock:
                self.has_failures.add((county, year))
            return None, 0
        tree = html.fromstring(result.text)
        error_message = tree.xpath('//p[@class="errorMessage"]')

        if error_message:  # if case doesn't exist, log and skip
            self.log_case(county, year, case_number)
            return False, 0

        table = tree.xpath('//table[@class="multipleRecords"]')

        if len(table) == 0:
            self.writer.add(county, year, case_number, result.text)
            num_processed += 1

        else:
            params_list = parse_case_links(tree)
            for params, num in params_list:
                result = self.fetch_docket(params, case_number)
                self.writer.add(county, year, num, result.text)
                num_processed += 1
        return True, num_processed
    
    def crawl(self):
        """Main crawl execution: cluster cases and download dockets with threading."""
        print(f"Loaded {len(self.downloaded)} completed cases and {len(self.complete_batches)} batches from log.")

        cluster = []
        clusters = []
        for court, year in self.seq_nums.keys():
            key = (court, str(year))
            self.county_totals[key] = 0
            if key in self.complete_batches:
                continue
            cases = [(court, str(year), f"{self.case_type}-{year}-{i}") for i in range(1, int(self.seq_nums[key]) + 1)]
            for case in cases:
                cluster.append(case)
                if len(cluster) >= 500:
                    clusters.append(cluster)
                    cluster = []
        if cluster:
            clusters.append(cluster)
        print('clusters made')
        # Reinitialize docket count from last run
        for court, year, docket in self.downloaded:
            key = (court, year)
            if key in self.complete_batches:
                continue
            self.county_totals[key] += 1
        print('docket count set', self.county_totals)
        try:
            for cluster_id, cluster_cases in enumerate(clusters, start=1):
                cluster_set = set(cluster_cases)
                num_failed = 0
                num_downloaded = 0

                unfinished_cases = cluster_set - self.downloaded
                already_completed = cluster_set & self.downloaded
                num_downloaded += len(already_completed)
                print(len(unfinished_cases))
                if len(unfinished_cases) == 0:
                    print("Cluster empty, skipping...")
                    continue
                with ThreadPoolExecutor(max_workers=self.num_threads) as executor:
                    futures = [executor.submit(self.process_case, court, year, num) for court, year, num in unfinished_cases]
                    for f in tqdm(as_completed(futures), total=len(unfinished_cases), desc=f"cluster {cluster_id}"):
                        try:
                            ok, num = f.result()
                            if ok:
                                self.success_count += 1
                                num_downloaded += num
                        except Exception:
                            print("Failed to process case")

                self.writer.flush()
                if self.writer.error:
                    print(f"writer thread failed with error {self.writer.error}")
                    self.writer.stop()
                    raise SystemExit
                if self.success_count >= self.pause_every:
                    print("Pausing ...")
                    time.sleep(self.long_delay)
                    self.success_count = 0


        except KeyboardInterrupt:
            print("\n KeyboardInterrupt received — waiting for current batch to finish...")
            self.writer.flush()
            self.writer.stop()
            print(" All pending work flushed. Exiting now.")
            return

        except Exception as e:
            print(e)
            self.writer.flush()
            self.writer.stop()
            raise
        else:
            self.writer.stop()
