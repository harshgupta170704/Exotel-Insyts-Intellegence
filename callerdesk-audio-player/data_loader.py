import os
import json
import zipfile
import pandas as pd

from call_analyzer import (
    load_daily_analytics,
    save_daily_analytics,
    download_daily_analytics_from_s3,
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
            audio_exts = ('.mp3', '.wav')
            audio_count = len([f for f in os.listdir(full_path) if f.endswith(audio_exts)])
            transcript_count = len([f for f in os.listdir(full_path) if f.endswith('_transcript.txt')])
            analysis_count = len([f for f in os.listdir(full_path)
                                  if f.endswith('_analysis.json') and f != 'call_analytics.json'])
            has_daily = os.path.exists(os.path.join(full_path, 'call_analytics.json'))
            
            # Check for either Exotel's CSV or CallerDesk's JSON metadata
            has_metadata = os.path.exists(os.path.join(full_path, 'metadata.json')) or \
                           os.path.exists(os.path.join(full_path, 'metadata.csv'))
            
            dates.append({
                "date": entry,
                "path": full_path,
                "audio_count": audio_count,
                "transcript_count": transcript_count,
                "analysis_count": analysis_count,
                "has_daily_analytics": has_daily,
                "has_metadata": has_metadata,
            })
    return dates

def get_audio_files(batch_folder):
    if not os.path.exists(batch_folder):
        return []
    audio_exts = ('.mp3', '.wav')
    return sorted([f for f in os.listdir(batch_folder) if f.endswith(audio_exts)])

def load_metadata_exotel(batch_folder):
    csv_path = os.path.join(batch_folder, "metadata.csv")
    if not os.path.exists(csv_path):
        return []
    try:
        df = pd.read_csv(csv_path)
        meta_list = []
        for _, row in df.iterrows():
            fname = str(row.get('Filename', ''))
            if fname and fname != 'nan':
                meta_list.append({
                    'Id': fname.replace('.mp3', '').replace('.wav', ''),
                    'From': str(row.get('From', 'Unknown')),
                    'To': str(row.get('To', 'Unknown')),
                    'CreatedAt': str(row.get('DateCreated', '')),
                    'Duration': int(row.get('Duration', 0)),
                    'Status': str(row.get('Status', '')),
                    'RecordingUrl': 'local' # dummy for exotel
                })
        return meta_list
    except Exception:
        return []

def load_metadata_callerdesk(batch_folder):
    json_path = os.path.join(batch_folder, "metadata.json")
    if not os.path.exists(json_path):
        return []
    try:
        with open(json_path, "r", encoding="utf-8") as f:
            data = json.load(f)
        if isinstance(data, list):
            return data
        return []
    except Exception:
        return []

def load_metadata(batch_folder):
    """Generic loader: checks for CallerDesk JSON first, falls back to Exotel CSV."""
    if os.path.exists(os.path.join(batch_folder, "metadata.json")):
        return load_metadata_callerdesk(batch_folder)
    return load_metadata_exotel(batch_folder)

def build_meta_lookup(metadata_list, audio_files):
    lookup = {}
    for call in metadata_list:
        call_id = str(call.get("Id", ""))
        for af in audio_files:
            if call_id and call_id in af:
                lookup[af] = call
                break
    return lookup

# ──────────────────────────────────────────────
# S3 Scanning
# ──────────────────────────────────────────────
def scan_s3_dates_with_prefix(s3_client, bucket, prefix):
    dates = set()
    try:
        if prefix and not prefix.endswith('/'):
            prefix += '/'
        archives_prefix = f"{prefix}archives/" if not prefix.endswith('archives/') else prefix
        if not prefix:
            # if prefix is blank, meaning root, just look for archives/
            archives_prefix = "archives/"
            
        partitions = []
        paginator = s3_client.get_paginator('list_objects_v2')
        for page in paginator.paginate(Bucket=bucket, Prefix=archives_prefix, Delimiter='/'):
            for cp in page.get('CommonPrefixes', []):
                p = cp['Prefix']
                if 'year=' in p:
                    for mpage in paginator.paginate(Bucket=bucket, Prefix=p, Delimiter='/'):
                        for mcp in mpage.get('CommonPrefixes', []):
                            partitions.append(mcp['Prefix'])

        for part in partitions:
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

def scan_s3_dates(s3_client, bucket, exotel_prefix, callerdesk_prefix):
    ex_dates = scan_s3_dates_with_prefix(s3_client, bucket, exotel_prefix)
    cd_dates = scan_s3_dates_with_prefix(s3_client, bucket, callerdesk_prefix)
    valid_ex = [d for d in ex_dates if d <= "2026-07-01"]
    valid_cd = [d for d in cd_dates if d > "2026-07-01"]
    return sorted(list(set(valid_ex + valid_cd)))

# ──────────────────────────────────────────────
# Download & Extract
# ──────────────────────────────────────────────
def ensure_date_local(s3_client, bucket, exotel_prefix, callerdesk_prefix, date_str, cache_dir):
    batch_folder = os.path.join(cache_dir, date_str)
    zip_path = os.path.join(cache_dir, f"{date_str}.zip")
    
    # Check if we already have it
    if os.path.exists(batch_folder):
        if os.path.exists(os.path.join(batch_folder, "metadata.json")) or os.path.exists(os.path.join(batch_folder, "metadata.csv")):
            return batch_folder

    prefix = exotel_prefix if date_str <= "2026-07-01" else callerdesk_prefix
    if prefix and not prefix.endswith('/'):
        prefix += '/'
    archives_prefix = f"{prefix}archives/" if not prefix.endswith('archives/') else prefix
    if not prefix: archives_prefix = "archives/"
        
    try:
        parts = date_str.split('-')
        s3_key = f"{archives_prefix}year={parts[0]}/month={parts[1]}/{date_str}.zip"
        
        if not os.path.exists(zip_path):
            s3_client.download_file(bucket, s3_key, zip_path)
            
        os.makedirs(batch_folder, exist_ok=True)
        with zipfile.ZipFile(zip_path, 'r') as zf:
            zf.extractall(batch_folder)
        return batch_folder
    except Exception:
        if os.path.exists(zip_path):
            try: os.remove(zip_path)
            except: pass
        return None

# ──────────────────────────────────────────────
# Aggregation
# ──────────────────────────────────────────────
def load_analytics_for_date(batch_folder, date_str, s3_client=None, bucket=None, exotel_prefix=None, callerdesk_prefix=None):
    daily = load_daily_analytics(batch_folder)
    if daily: return daily

    if s3_client and bucket:
        parts = date_str.split('-')
        base_prefix = exotel_prefix if date_str <= "2026-07-01" else callerdesk_prefix
        daily = download_daily_analytics_from_s3(s3_client, bucket, base_prefix, date_str, parts[0], parts[1])
        if daily:
            save_daily_analytics(batch_folder, daily)
            return daily

    audio_files = get_audio_files(batch_folder)
    metadata_list = load_metadata_exotel(batch_folder) if date_str <= "2026-07-01" else load_metadata_callerdesk(batch_folder)
    meta_lookup = build_meta_lookup(metadata_list, audio_files)
    
    records = []
    for af in audio_files:
        analysis = load_analysis(batch_folder, af)
        if analysis:
            meta = meta_lookup.get(af, {})
            record = _build_record(af, analysis, meta)
            record["date_str"] = date_str
            records.append(record)

    if records:
        save_daily_analytics(batch_folder, records)
        return records

    return []

def load_all_analytics(cache_dir, date_filter=None, s3_client=None, bucket=None, exotel_prefix=None, callerdesk_prefix=None):
    all_records = []
    local_dates = scan_local_dates(cache_dir)
    local_date_strs = {d["date"]: d for d in local_dates}
    
    s3_date_strs = []
    if s3_client and bucket and exotel_prefix and callerdesk_prefix:
        s3_date_strs = scan_s3_dates(s3_client, bucket, exotel_prefix, callerdesk_prefix)

    all_date_strs = sorted(list(set(list(local_date_strs.keys()) + s3_date_strs)))

    for date_str in all_date_strs:
        if date_filter and date_str not in date_filter: continue
        
        if date_str in local_date_strs:
            date_info = local_date_strs[date_str]
            if date_info["analysis_count"] == 0 and date_info["transcript_count"] == 0 and not date_info["has_daily_analytics"]:
                continue
            batch_folder = date_info["path"]
        else:
            batch_folder = ensure_date_local(s3_client, bucket, exotel_prefix, callerdesk_prefix, date_str, cache_dir)
            if not batch_folder: continue

        records = load_analytics_for_date(
            batch_folder, date_str,
            s3_client=s3_client, bucket=bucket, 
            exotel_prefix=exotel_prefix, callerdesk_prefix=callerdesk_prefix
        )
        for r in records:
            r["date_str"] = date_str
            all_records.append(r)

    if not all_records: return pd.DataFrame()
    df = pd.DataFrame(all_records)
    for col in ["resolution_given"]:
        if col in df.columns: df[col] = df[col].fillna(False).astype(bool)
    for col in ["customer_satisfied", "resolution_satisfactory"]:
        if col in df.columns: df[col] = df[col].where(df[col].notna(), None)
    if "duration" in df.columns:
        df["duration"] = pd.to_numeric(df["duration"], errors="coerce").fillna(0).astype(int)
    return df
