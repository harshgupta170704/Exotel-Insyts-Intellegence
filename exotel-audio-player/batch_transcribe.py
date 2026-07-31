"""
Batch Transcriber — Transcribes all MP3s for a given date using ElevenLabs,
then runs AI classification on each transcript.

Usage:
    python batch_transcribe.py 2026-06-03
    python batch_transcribe.py 2026-06-03 --skip-analysis
    python batch_transcribe.py 2026-06-03 --force
"""

import os
import sys
import json
import time
import argparse
import requests
import pandas as pd
import boto3

# Fix Windows console encoding for emoji output
if sys.platform == "win32":
    sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    sys.stderr.reconfigure(encoding='utf-8', errors='replace')


# Add project root to path
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from call_analyzer import analyze_call, save_analysis, load_analysis, save_daily_analytics, upload_daily_analytics_to_s3, _build_record

# ──────────────────────────────────────────────
# Config — loaded from .streamlit/secrets.toml
# ──────────────────────────────────────────────
def load_secrets():
    """Load secrets from .streamlit/secrets.toml"""
    secrets_path = os.path.join(os.path.dirname(__file__), ".streamlit", "secrets.toml")
    secrets = {}
    if not os.path.exists(secrets_path):
        print(f"ERROR: secrets.toml not found at {secrets_path}")
        sys.exit(1)

    with open(secrets_path, "r") as f:
        current_section = None
        for line in f:
            line = line.strip()
            if not line or line.startswith('#'):
                continue
            if line.startswith('[') and line.endswith(']'):
                current_section = line[1:-1]
                secrets[current_section] = {}
                continue

            if '=' in line:
                key, val = line.split('=', 1)
                key = key.strip()
                val = val.strip().strip('"').strip("'")
                if current_section:
                    secrets[current_section][key] = val
                else:
                    secrets[key] = val

    return secrets


def get_s3_client(secrets):
    aws = secrets.get("aws", {})
    return boto3.client(
        's3',
        aws_access_key_id=aws.get("access_key_id"),
        aws_secret_access_key=aws.get("secret_access_key"),
        region_name=aws.get("region")
    )


# ──────────────────────────────────────────────
# Transcription
# ──────────────────────────────────────────────
def transcribe_audio(file_path, api_key):
    """Transcribe a single audio file using ElevenLabs Scribe v2."""
    url = "https://api.elevenlabs.io/v1/speech-to-text"
    headers = {"xi-api-key": api_key}
    data = {"model_id": "scribe_v2"}
    try:
        with open(file_path, "rb") as f:
            files = {"file": f}
            response = requests.post(url, headers=headers, data=data, files=files, timeout=120)
        if response.status_code == 200:
            return response.json().get("text", ""), None
        elif response.status_code == 429:
            return None, "RATE_LIMITED"
        elif response.status_code == 401 and "quota_exceeded" in response.text:
            return None, "QUOTA_EXCEEDED"
        else:
            return None, f"Error {response.status_code}: {response.text}"
    except Exception as e:
        return None, f"Request failed: {e}"


# ──────────────────────────────────────────────
# Main
# ──────────────────────────────────────────────
def main():
    parser = argparse.ArgumentParser(description="Batch transcribe & analyze calls for a date")
    parser.add_argument("date", help="Date to process (YYYY-MM-DD)")
    parser.add_argument("--skip-analysis", action="store_true", help="Only transcribe, skip AI analysis")
    parser.add_argument("--force", action="store_true", help="Re-transcribe even if transcript exists")
    parser.add_argument("--upload-s3", action="store_true", default=True, help="Upload analytics to S3 (default: True)")
    args = parser.parse_args()

    date_str = args.date
    parts = date_str.split('-')
    if len(parts) != 3:
        print(f"ERROR: Invalid date format: {date_str}. Use YYYY-MM-DD")
        sys.exit(1)

    year, month = parts[0], parts[1]

    # Load config
    secrets = load_secrets()
    elevenlabs_key = secrets.get("elevenlabs_api_key")
    deepseek_key = secrets.get("deepseek_api_key")
    aws_config = secrets.get("aws", {})
    cache_dir = os.environ.get("RECORDING_CACHE_DIR", r"C:\Users\harsh\Downloads\Harsh-exotel")
    s3_prefix = aws_config.get("s3_prefix", "exotel-processed/")
    base_prefix = s3_prefix if s3_prefix.endswith('/') else f"{s3_prefix}/"

    if not elevenlabs_key:
        print("ERROR: elevenlabs_api_key not found in secrets.toml")
        sys.exit(1)

    batch_folder = os.path.join(cache_dir, date_str)
    if not os.path.exists(batch_folder):
        print(f"ERROR: Folder not found: {batch_folder}")
        print("Make sure the date is downloaded. Use app.py to download from S3 first.")
        sys.exit(1)

    # Get MP3 files
    mp3_files = sorted([f for f in os.listdir(batch_folder) if f.endswith('.mp3')])
    if not mp3_files:
        print(f"No MP3 files found in {batch_folder}")
        sys.exit(0)

    # Load metadata
    metadata = {}
    csv_path = os.path.join(batch_folder, "metadata.csv")
    if os.path.exists(csv_path):
        try:
            df = pd.read_csv(csv_path)
            for _, row in df.iterrows():
                fname = str(row.get('Filename', ''))
                if fname and fname != 'nan':
                    metadata[fname] = {
                        'from': str(row.get('From', 'Unknown')),
                        'to': str(row.get('To', 'Unknown')),
                        'date': str(row.get('DateCreated', '')),
                        'duration': int(row.get('Duration', 0)),
                        'status': str(row.get('Status', '')),
                    }
        except Exception as e:
            print(f"Warning: Could not load metadata.csv: {e}")

    print(f"\n{'='*60}")
    print(f"  Batch Transcriber — {date_str}")
    print(f"  {len(mp3_files)} recordings found")
    print(f"{'='*60}\n")

    # ── Phase 1: Transcription ──────────────────
    transcribed = 0
    skipped = 0
    errors = 0
    rate_limit_wait = 5  # seconds to wait on rate limit

    for i, mp3 in enumerate(mp3_files):
        transcript_path = os.path.join(batch_folder, f"{mp3}_transcript.txt")

        # Skip if already transcribed (unless forcing)
        if os.path.exists(transcript_path) and not args.force:
            with open(transcript_path, "r", encoding="utf-8") as f:
                existing = f.read().strip()
            if existing and not existing.startswith("Error") and not existing.startswith("Request failed"):
                skipped += 1
                continue

        file_path = os.path.join(batch_folder, mp3)
        print(f"  [{i+1}/{len(mp3_files)}] Transcribing: {mp3[:60]}...", end=" ", flush=True)

        # Retry logic for rate limiting
        max_retries = 3
        for attempt in range(max_retries):
            text, error = transcribe_audio(file_path, elevenlabs_key)

            if error == "RATE_LIMITED":
                wait_time = rate_limit_wait * (2 ** attempt)
                print(f"⏳ Rate limited, waiting {wait_time}s...", end=" ", flush=True)
                time.sleep(wait_time)
                continue
            
            break

        if text is not None:
            with open(transcript_path, "w", encoding="utf-8") as f:
                f.write(text)
            transcribed += 1
            print("✅")
        elif error == "QUOTA_EXCEEDED":
            errors += 1
            print("\n❌ ElevenLabs quota exceeded! You have 0 credits remaining.")
            print("Stopping transcription process to avoid further errors.")
            break
        else:
            errors += 1
            print(f"❌ {error}")

        # Small delay between calls to avoid rate limiting
        if i < len(mp3_files) - 1:
            time.sleep(0.5)

    print(f"\n  Transcription complete: {transcribed} new, {skipped} existing, {errors} errors")

    # ── Phase 2: AI Analysis ────────────────────
    if not args.skip_analysis and deepseek_key:
        print(f"\n{'='*60}")
        print(f"  Running AI Analysis...")
        print(f"{'='*60}\n")

        analytics_list = []
        analyzed = 0
        analysis_skipped = 0
        analysis_errors = 0
        no_transcript = 0

        for i, mp3 in enumerate(mp3_files):
            # Check existing analysis
            existing = load_analysis(batch_folder, mp3)
            if existing and not args.force:
                meta = metadata.get(mp3, {})
                record = _build_record(mp3, existing, meta)
                record["date_str"] = date_str
                analytics_list.append(record)
                analysis_skipped += 1
                continue

            # Load transcript
            transcript_path = os.path.join(batch_folder, f"{mp3}_transcript.txt")
            if not os.path.exists(transcript_path):
                no_transcript += 1
                continue

            with open(transcript_path, "r", encoding="utf-8") as f:
                transcript = f.read().strip()

            if not transcript or transcript.startswith("Error") or transcript.startswith("Request failed"):
                no_transcript += 1
                continue

            meta = metadata.get(mp3, {})
            caller_info = f"From: {meta.get('from', 'Unknown')} → To: {meta.get('to', 'Unknown')}"

            print(f"  [{i+1}/{len(mp3_files)}] Analyzing: {mp3[:60]}...", end=" ", flush=True)

            analysis, error = analyze_call(transcript, caller_info, deepseek_key)
            if analysis:
                save_analysis(batch_folder, mp3, analysis)
                record = _build_record(mp3, analysis, meta)
                record["date_str"] = date_str
                analytics_list.append(record)
                analyzed += 1
                print("✅")
            else:
                analysis_errors += 1
                print(f"❌ {error}")

            # Small delay
            if i < len(mp3_files) - 1:
                time.sleep(0.3)

        print(f"\n  Analysis complete: {analyzed} new, {analysis_skipped} existing, {analysis_errors} errors, {no_transcript} no transcript")

        # Save daily aggregate
        if analytics_list:
            save_daily_analytics(batch_folder, analytics_list)
            print(f"\n  ✅ Saved daily analytics ({len(analytics_list)} calls)")

            # Upload to S3
            if args.upload_s3:
                try:
                    s3_client = get_s3_client(secrets)
                    ok, err = upload_daily_analytics_to_s3(
                        s3_client, aws_config["bucket_name"], base_prefix,
                        date_str, year, month, analytics_list
                    )
                    if ok:
                        print(f"  ✅ Uploaded to S3")
                    else:
                        print(f"  ⚠️  S3 upload failed: {err}")
                except Exception as e:
                    print(f"  ⚠️  S3 upload failed: {e}")

    print(f"\n{'='*60}")
    print(f"  Done! 🎉")
    print(f"{'='*60}\n")


if __name__ == "__main__":
    main()
