"""
Data Loader — Robust data aggregation across all dates.

Scans local cache + S3 for call analytics, downloads/processes as needed,
and returns a unified pandas DataFrame for the analytics dashboard.
"""

import os
import json
import zipfile
import pandas as pd
import boto3

from call_analyzer import (
    load_daily_analytics,
    save_daily_analytics,
    download_daily_analytics_from_s3,
    upload_daily_analytics_to_s3,
    analyze_day,
    _build_record,
    load_analysis,
)


# ──────────────────────────────────────────────
# Local Scanning
# ──────────────────────────────────────────────
def scan_local_dates(cache_dir):
    """Scan local cache folder for all available dates."""
    dates = []
    if not os.path.exists(cache_dir):
        return dates
    for entry in sorted(os.listdir(cache_dir)):
        full_path = os.path.join(cache_dir, entry)
        if os.path.isdir(full_path) and len(entry) == 10 and entry[4] == '-':
            mp3_count = len([f for f in os.listdir(full_path) if f.endswith('.mp3')])
            transcript_count = len([f for f in os.listdir(full_path) if f.endswith('_transcript.txt')])
            analysis_count = len([f for f in os.listdir(full_path) if f.endswith('_analysis.json') and f != 'call_analytics.json'])
            has_daily = os.path.exists(os.path.join(full_path, 'call_analytics.json'))
            dates.append({
                "date": entry,
                "path": full_path,
                "mp3_count": mp3_count,
                "transcript_count": transcript_count,
                "analysis_count": analysis_count,
                "has_daily_analytics": has_daily,
            })
    return dates


def get_mp3_files(batch_folder):
    """Get sorted list of mp3 files in a folder."""
    if not os.path.exists(batch_folder):
        return []
    return sorted([f for f in os.listdir(batch_folder) if f.endswith('.mp3')])


def load_metadata(batch_folder):
    """Load metadata.csv from a batch folder."""
    csv_path = os.path.join(batch_folder, "metadata.csv")
    if not os.path.exists(csv_path):
        return {}
    try:
        df = pd.read_csv(csv_path)
        meta = {}
        for _, row in df.iterrows():
            fname = str(row.get('Filename', ''))
            if fname and fname != 'nan':
                meta[fname] = {
                    'from': str(row.get('From', 'Unknown')),
                    'to': str(row.get('To', 'Unknown')),
                    'date': str(row.get('DateCreated', '')),
                    'duration': int(row.get('Duration', 0)),
                    'status': str(row.get('Status', '')),
                }
        return meta
    except Exception:
        return {}


# ──────────────────────────────────────────────
# S3 Scanning
# ──────────────────────────────────────────────
def scan_s3_dates(s3_client, bucket, prefix, year=None, month=None):
    """
    Scan S3 for available date zips.
    If year/month provided, scans that specific partition.
    Otherwise scans common partitions.
    """
    dates = set()
    try:
        if year and month:
            partitions = [f"{prefix}year={year}/month={month}/"]
        else:
            # Scan for available partitions
            partitions = []
            paginator = s3_client.get_paginator('list_objects_v2')
            for page in paginator.paginate(Bucket=bucket, Prefix=prefix, Delimiter='/'):
                for cp in page.get('CommonPrefixes', []):
                    p = cp['Prefix']
                    if 'year=' in p:
                        # This is a year partition, scan month sub-partitions
                        for mpage in paginator.paginate(Bucket=bucket, Prefix=p, Delimiter='/'):
                            for mcp in mpage.get('CommonPrefixes', []):
                                partitions.append(mcp['Prefix'])

        for part in partitions:
            paginator = s3_client.get_paginator('list_objects_v2')
            for page in paginator.paginate(Bucket=bucket, Prefix=part):
                for obj in page.get('Contents', []):
                    key = obj['Key']
                    if key.endswith('.zip'):
                        date_str = key.split('/')[-1].replace('.zip', '')
                        if len(date_str) == 10 and date_str[4] == '-':
                            dates.add(date_str)
    except Exception:
        pass
    return sorted(dates)


# ──────────────────────────────────────────────
# Download & Extract
# ──────────────────────────────────────────────
def ensure_date_local(s3_client, bucket, prefix, date_str, cache_dir):
    """Ensure a date's recordings are downloaded and extracted locally."""
    batch_folder = os.path.join(cache_dir, date_str)
    zip_path = os.path.join(cache_dir, f"{date_str}.zip")

    # Already extracted?
    if os.path.exists(batch_folder):
        mp3s = [f for f in os.listdir(batch_folder) if f.endswith('.mp3')]
        if mp3s:
            return batch_folder

    # Download zip from S3
    try:
        parts = date_str.split('-')
        year, month = parts[0], parts[1]
        s3_key = f"{prefix}year={year}/month={month}/{date_str}.zip"

        if not os.path.exists(zip_path):
            s3_client.download_file(bucket, s3_key, zip_path)

        os.makedirs(batch_folder, exist_ok=True)
        with zipfile.ZipFile(zip_path, 'r') as zf:
            zf.extractall(batch_folder)
        return batch_folder
    except Exception as e:
        return None


# ──────────────────────────────────────────────
# Aggregation
# ──────────────────────────────────────────────
def load_analytics_for_date(batch_folder, date_str, s3_client=None, bucket=None, base_prefix=None):
    """
    Load analytics for a single date.
    Priority: local call_analytics.json → S3 → rebuild from individual _analysis.json files.
    """
    # 1. Check local aggregate
    daily = load_daily_analytics(batch_folder)
    if daily:
        return daily

    # 2. Check S3
    if s3_client and bucket and base_prefix:
        parts = date_str.split('-')
        year, month = parts[0], parts[1]
        daily = download_daily_analytics_from_s3(s3_client, bucket, base_prefix, date_str, year, month)
        if daily:
            save_daily_analytics(batch_folder, daily)
            return daily

    # 3. Rebuild from individual analysis files
    mp3_files = get_mp3_files(batch_folder)
    metadata = load_metadata(batch_folder)
    records = []
    for mp3 in mp3_files:
        analysis = load_analysis(batch_folder, mp3)
        if analysis:
            meta = metadata.get(mp3, {})
            record = _build_record(mp3, analysis, meta)
            record["date_str"] = date_str
            records.append(record)

    if records:
        save_daily_analytics(batch_folder, records)
        return records

    return []


def load_all_analytics(cache_dir, date_filter=None, s3_client=None, bucket=None, base_prefix=None):
    """
    Load analytics across all dates (or filtered dates) into a DataFrame.

    Args:
        cache_dir: Local cache directory
        date_filter: Optional list of date strings to filter
        s3_client, bucket, base_prefix: S3 config for fetching remote data

    Returns:
        pandas DataFrame with all call analytics
    """
    all_records = []
    
    # Get local dates
    local_dates = scan_local_dates(cache_dir)
    local_date_strs = {d["date"]: d for d in local_dates}
    
    # Get S3 dates
    s3_date_strs = []
    if s3_client and bucket and base_prefix:
        s3_date_strs = scan_s3_dates(s3_client, bucket, base_prefix)
        
    all_date_strs = sorted(list(set(list(local_date_strs.keys()) + s3_date_strs)))

    for date_str in all_date_strs:
        # Apply date filter if provided
        if date_filter and date_str not in date_filter:
            continue

        if date_str in local_date_strs:
            date_info = local_date_strs[date_str]
            # Skip dates with no analyses and no transcripts
            if date_info["analysis_count"] == 0 and date_info["transcript_count"] == 0 and not date_info["has_daily_analytics"]:
                continue
            batch_folder = date_info["path"]
        else:
            # It's only on S3. Download and extract it locally.
            batch_folder = ensure_date_local(s3_client, bucket, base_prefix, date_str, cache_dir)
            if not batch_folder:
                continue

        records = load_analytics_for_date(
            batch_folder, date_str,
            s3_client=s3_client, bucket=bucket, base_prefix=base_prefix
        )

        for r in records:
            r["date_str"] = date_str
            all_records.append(r)

    if not all_records:
        return pd.DataFrame()

    df = pd.DataFrame(all_records)

    # Ensure consistent column types
    bool_cols = ["resolution_given"]
    nullable_bool_cols = ["customer_satisfied", "resolution_satisfactory"]
    for col in bool_cols:
        if col in df.columns:
            df[col] = df[col].fillna(False).astype(bool)
    for col in nullable_bool_cols:
        if col in df.columns:
            df[col] = df[col].where(df[col].notna(), None)

    if "duration" in df.columns:
        df["duration"] = pd.to_numeric(df["duration"], errors="coerce").fillna(0).astype(int)

    return df
