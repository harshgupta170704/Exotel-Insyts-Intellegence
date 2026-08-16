import os
import subprocess
import time
import sys
from datetime import datetime, timedelta
import argparse

def main():
    parser = argparse.ArgumentParser(description="Automated historical data population")
    parser.add_argument("--start-date", required=True, help="Start date (YYYY-MM-DD)")
    parser.add_argument("--end-date", required=True, help="End date (YYYY-MM-DD)")
    parser.add_argument("--force", action="store_true", help="Force redownload and rewrite of data")
    args = parser.parse_args()

    try:
        start = datetime.strptime(args.start_date, "%Y-%m-%d")
        end = datetime.strptime(args.end_date, "%Y-%m-%d")
    except ValueError:
        print("Error: Dates must be in YYYY-MM-DD format.")
        return

    if start > end:
        print("Error: start-date cannot be after end-date.")
        return

    print(f"Starting batch population from {args.start_date} to {args.end_date}...")
    
    curr = start
    while curr <= end:
        date_str = curr.strftime("%Y-%m-%d")
        print("\n" + "="*60)
        print(f"🚀 PROCESSING DATE: {date_str}")
        print("="*60)
        
        cmd = [sys.executable, "download_and_analyze.py", "--start-date", date_str, "--end-date", date_str]
        if args.force:
            cmd.append("--force")
        
        try:
            # Run the command and stream the output to the console
            subprocess.run(cmd, check=True)
            print(f"✅ Successfully finished processing {date_str}")
        except subprocess.CalledProcessError as e:
            print(f"❌ Error processing {date_str}. The script crashed or returned an error.")
            print("Moving on to the next date...")
            
        # Move to the next day
        curr += timedelta(days=1)
        
        # 2-second cooldown between days to prevent rate limiting
        time.sleep(2)

    print("\n🎉 Batch population complete!")

if __name__ == "__main__":
    main()
