import requests, time, random
from pathlib import Path

# Checking totals against batch log file
def check_downloads(batch_log_path, base_dir, output_path, case_type):
    """Checks the number of downloaded files against the expected number in the batch log."""
    with open(batch_log_path, "r") as f:
        for line in f:
            if line[0] == "(":
                line = line.strip()[1:-1]
            parts = line.strip().split(",")
            if len(parts) != 3:
                continue
            county, year, num_cases = parts
            county = county.strip()
            year = year.strip()
            num_cases = int(num_cases.strip())
            directory = base_dir / county / year / case_type
            count = len([d for d in directory.iterdir() if d.is_file()])
            if count != num_cases:
                print(f"mismatched numbers for {county}, {year}")
                with open(output_path, 'a') as i:
                    i.write(f"{county},{year},{num_cases},{count}\n")
            else:
                print(f"{county},{year} complete")
