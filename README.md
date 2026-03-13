# OSCN Case Scraper

A multi-threaded web scraper for downloading court dockets from the Oklahoma Supreme Court Network (OSCN).

## Overview

This project scrapes case docket information from [OSCN](https://www.oscn.net) by:
1. Fetching the list of courts and caching it
2. Finding the maximum case sequence number for each court/year combination
3. Multi-threaded downloading of dockets for all cases
4. Validation of downloaded files against expected counts

Supports multiple case types (CF, CM, etc.) and year ranges with resumable downloads.

## Requirements

- Python 3.7+
- ~3-5 GB of disk space per case type (depending on years and court coverage)

## Installation

### 1. Clone the Repository
```powershell
git clone https://github.com/yourusername/oscn-scraper.git
cd oscn-scraper
```

### 2. Create Virtual Environment
```powershell
python -m venv venv
./venv/Scripts/Activate.ps1
```

### 3. Install Dependencies
```powershell
pip install -r requirements.txt
```

### 4. Configure Environment
Create a `.env` file in the project root with your user agent:
```
USER_AGENT_KEY="your-user-agent-string"
```

## Usage

### Basic Usage
Scrape all CF (Felony) dockets from 2015-2025:
```powershell
python scrape_cases.py --case-type CF
```

### Full Pipeline (Sequences + Download + Validate)
```powershell
python scrape_cases.py --case-type CF --year-start 2015 --year-end 2025
```

### Fetch Sequence Numbers Only
```powershell
python scrape_cases.py --case-type CF --sequences-only
```

### Download Dockets (After sequences are available)
```powershell
python scrape_cases.py --case-type CF
```

### Validate Existing Downloads
```powershell
python scrape_cases.py --case-type CF --validate-only
```

### Available Arguments

| Argument | Type | Default | Description |
|----------|------|---------|-------------|
| `--case-type` | str | ✓ Required | Case type (CF, CM, etc.) |
| `--dcct' | int | None | Numerical code for case types - Required for cases other than CF or CM |
| `--output-dir` | str | html | Directory to save HTML files |
| `--year-start` | int | 2015 | Starting year for scraping |
| `--year-end` | int | 2025 | Ending year for scraping |
| `--threads` | int | 15 | Number of concurrent download threads |
| `--reload-courts` | flag | False | Force refresh court list from OSCN |
| `--force-reload` | flag | False | Force re-fetch all sequence numbers |
| `--pause-every` | int | 250 | Successful cases before pausing |
| `--long-delay` | float | 1.0 | Delay (seconds) between pause intervals |
| `--sequences-only` | flag | False | Only fetch sequences, don't download |
| `--validate-only` | flag | False | Only validate existing downloads |

## Output Structure

```
output/
├── adair/
│   ├── 2015/
│   │   ├── adair_CF-2015-1.html.gz
│   │   ├── adair_CF-2015-2.html.gz
│   │   └── ...
│   ├── 2016/
│   └── ...
├── atoka/
│   └── ...
└── ...

(Also generated):
├── max_seq_CF.txt                # Cached sequence numbers
├── downloaded_dockets_CF.txt     # Downloaded case log
├── complete_batches_CF.txt       # Completed county/year batches
└── incomplete_counties_CF.txt    # Validation mismatches
```

## How It Works

### Stage 1: Fetch Sequence Numbers (`MaxSeq.py`)
- Contacts OSCN for each county/year combination
- Retrieves the highest case sequence number
- Caches results to avoid re-fetching

### Stage 2: Download Dockets (`MultiThread.py`)
- Generates list of all case numbers based on sequence ranges
- Groups cases into clusters (500 per cluster)
- Multi-threaded downloads with connection pooling and retry logic
- Buffers HTML files and writes in batches for efficiency
- Automatically pauses between clusters to avoid rate limiting

### Stage 3: Validate Downloads (`CheckDownloads.py`)
- Verifies file counts match expected amounts
- Logs any mismatches to `incomplete_counties_*.txt`

## Performance

- **Typical speeds**: 10-15 dockets/second with 15 threads
- **Connection pooling**: Reuses HTTP connections
- **Automatic retries**: 3 retries on server errors (500, 502, 503, 504)
- **Graceful interruption**: CTRL+C flushes pending writes before exit

## Resumable Downloads

If the scraper is interrupted:
1. Already-downloaded cases are logged in `downloaded_dockets_*.txt`
2. Completed court/year batches are recorded in `complete_batches_*.txt`
3. Re-running the same command resumes from where it left off

## Troubleshooting

### "Could not find <select id='dblist'> on page"
- OSCN website structure may have changed
- Try with `--reload-courts` to fetch fresh court list

### High memory usage
- Reduce `--threads` (try 5-10 instead of 15)
- Reduce `--pause-every` for more frequent breaks


### Rate limiting / Server errors
- Increase `--long-delay` (try 2.0-5.0)
- Decrease `--threads`
- Check OSCN status at https://www.oscn.net

## Project Structure

```
.
├── scrape_cases.py              # Main entry point
├── MaxSeq.py                    # Sequence number fetching
├── MultiThread.py               # Multi-threaded downloader
├── CheckDownloads.py            # Validation script
├── requirements.txt             # Python dependencies
├── README.md                    # This file
├── .gitignore
├── .env                         # User agent (not committed)
└── output/                      # Downloaded files (not committed)
```

## Notes

- HTML files are gzip-compressed (`.html.gz`) to save disk space
- Case numbers from OSCN follow format: `CF-YYYY-NNNNN[A-Z]`
- OSCN occasionally returns duplicate case numbers; these are saved with a suffix
- The scraper respects rate limiting by pausing between clusters

## License

MIT License - See LICENSE file for details

## Contributing

Issues and pull requests welcome! Please describe any bugs or feature requests.

## Disclaimer

This tool is for research and educational purposes. Users are responsible for compliance with OSCN's terms of service and applicable laws.
