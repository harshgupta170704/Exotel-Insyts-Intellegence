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
    dates_map = {}
    
    dirs_to_scan = [cache_dir]
    if cache_dir == "/app/downloads":
        dirs_to_scan.append("/app/downloaded_data")
    else:
        # local fallback
        parent = os.path.dirname(os.path.dirname(__file__))
        dirs_to_scan.append(os.path.join(parent, "downloaded_data"))
        dirs_to_scan.append(os.path.join(parent, "cache"))
        
    for d_dir in set(dirs_to_scan):
        if not os.path.exists(d_dir):
            continue
        for entry in sorted(os.listdir(d_dir)):
            full_path = os.path.join(d_dir, entry)
            if os.path.isdir(full_path) and len(entry) == 10 and entry[4] == '-':
                audio_exts = ('.mp3', '.wav')
                audio_count = len([f for f in os.listdir(full_path) if f.endswith(audio_exts)])
                transcript_count = len([f for f in os.listdir(full_path) if f.endswith('_transcript.txt')])
                analysis_count = len([f for f in os.listdir(full_path)
                                      if f.endswith('_analysis.json') and f != 'call_analytics.json'])
                has_daily = os.path.exists(os.path.join(full_path, 'call_analytics.json'))
                has_metadata = os.path.exists(os.path.join(full_path, 'metadata.json')) or \
                               os.path.exists(os.path.join(full_path, 'metadata.csv'))
                
                if entry in dates_map:
                    # Merge counts
                    d = dates_map[entry]
                    d["audio_count"] += audio_count
                    d["transcript_count"] += transcript_count
                    d["analysis_count"] += analysis_count
                    d["has_daily_analytics"] = d["has_daily_analytics"] or has_daily
                    d["has_metadata"] = d["has_metadata"] or has_metadata
                    # We keep the first path for simplicity, or we could handle multiple paths. 
                    # We'll just stick to the first path found for that date.
                else:
                    dates_map[entry] = {
                        "date": entry,
                        "path": full_path,
                        "audio_count": audio_count,
                        "transcript_count": transcript_count,
                        "analysis_count": analysis_count,
                        "has_daily_analytics": has_daily,
                        "has_metadata": has_metadata,
                    }
                    
    return sorted(list(dates_map.values()), key=lambda x: x["date"])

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
            call_sid = str(row.get('CallSid', ''))
            # Use fname if valid, else use call_sid
            effective_id = fname if fname and fname != 'nan' else call_sid
            if effective_id and effective_id != 'nan':
                meta_list.append({
                    'Id': effective_id.replace('.mp3', '').replace('.wav', ''),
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
def get_db_connection():
    import psycopg2
    import os
    import toml
    host = "postgres"
    port = 5432
    user = "exotel_user"
    password = "exotel_password"
    dbname = "exotel_db"
    
    secrets_path = os.path.join(os.path.dirname(__file__), ".streamlit", "secrets.toml")
    if os.path.exists(secrets_path):
        try:
            secrets = toml.load(secrets_path)
            if "postgres" in secrets:
                pg_config = secrets["postgres"]
                host = pg_config.get("host", os.environ.get("POSTGRES_HOST", host))
                port = int(pg_config.get("port", os.environ.get("POSTGRES_PORT", port)))
                user = pg_config.get("user", os.environ.get("POSTGRES_USER", user))
                password = pg_config.get("password", os.environ.get("POSTGRES_PASSWORD", password))
                dbname = pg_config.get("dbname", os.environ.get("POSTGRES_DB", dbname))
        except Exception:
            pass
            
    return psycopg2.connect(host=host, port=port, user=user, password=password, dbname=dbname)

def scan_s3_dates_with_prefix(s3_client, bucket, prefix):
    # Deprecated
    return []

def scan_s3_dates(s3_client, bucket, exotel_prefix, callerdesk_prefix):
    # Fetch distinct dates from PostgreSQL instead of slow S3 scan
    try:
        conn = get_db_connection()
        cur = conn.cursor()
        dates = set()
        
        cur.execute("SELECT DISTINCT date_str FROM raw_call_metadata;")
        for row in cur.fetchall():
            if row[0]:
                dates.add(row[0].strftime("%Y-%m-%d"))
                
        cur.close()
        conn.close()
        return sorted(list(dates))
    except Exception as e:
        print(f"Failed to fetch dates from DB: {e}. Falling back to S3 scan.")
        import re
        dates = set()
        prefixes_to_try = [p for p in [callerdesk_prefix, exotel_prefix, "Exotel/"] if p]
        
        try:
            paginator = s3_client.get_paginator('list_objects_v2')
            for prefix in prefixes_to_try:
                if not prefix.endswith('/'):
                    prefix += '/'
                # Only scan the archives/ or analytics/ folder to be faster, but let's scan all to be safe
                for page in paginator.paginate(Bucket=bucket, Prefix=prefix):
                    for obj in page.get('Contents', []):
                        match = re.search(r'(\d{4}-\d{2}-\d{2})', obj['Key'])
                        if match:
                            dates.add(match.group(1))
        except Exception as s3_err:
            print(f"S3 fallback scan also failed: {s3_err}")
            
        return sorted(list(dates))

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

    # Try all prefixes to find the ZIP file
    parts = date_str.split('-')
    found_prefix = None
    
    for pfx in [callerdesk_prefix, exotel_prefix, "Exotel/"]:
        if pfx and not pfx.endswith('/'):
            pfx += '/'
        archives_prefix = f"{pfx}archives/" if not pfx.endswith('archives/') else pfx
        if not pfx: archives_prefix = "archives/"
            
        s3_key_archives = f"{archives_prefix}year={parts[0]}/month={parts[1]}/{date_str}.zip"
        s3_key_base = f"{pfx}year={parts[0]}/month={parts[1]}/{date_str}.zip"
        
        for s3_key in [s3_key_archives, s3_key_base]:
            try:
                # Check if file exists in S3 before trying to download
                s3_client.head_object(Bucket=bucket, Key=s3_key)
                
                if not os.path.exists(zip_path):
                    s3_client.download_file(bucket, s3_key, zip_path)
                    
                found_prefix = pfx
                break
            except Exception:
                continue
                
        if found_prefix:
            break
            
    os.makedirs(batch_folder, exist_ok=True)
    
    if os.path.exists(zip_path):
        try:
            with zipfile.ZipFile(zip_path, 'r') as zf:
                zf.extractall(batch_folder)
        except Exception:
            pass
            
    # Try fetching metadata for the prefix we found (or try all if zip was missing)
    meta_json_path = os.path.join(batch_folder, "metadata.json")
    meta_csv_path = os.path.join(batch_folder, "metadata.csv")
    
    prefixes_to_try = [found_prefix] if found_prefix else [callerdesk_prefix, exotel_prefix, "Exotel/"]
    
    for pfx in prefixes_to_try:
        if not pfx: continue
        if not pfx.endswith('/'): pfx += '/'
        
        if not os.path.exists(meta_json_path) and not os.path.exists(meta_csv_path):
            meta_key = f"{pfx}metadata/year={parts[0]}/month={parts[1]}/{date_str}_to_{date_str}_calls.json"
            try:
                s3_client.download_file(bucket, meta_key, meta_json_path)
            except Exception:
                pass
                
        if os.path.exists(meta_json_path) or os.path.exists(meta_csv_path):
            return batch_folder
            
        # Last resort fallback: Check if we have the daily analytics JSON in S3
        from call_analyzer import get_analytics_s3_key
        analytics_key = get_analytics_s3_key(pfx, date_str, parts[0], parts[1])
        analytics_local_path = os.path.join(batch_folder, "call_analytics.json")
        try:
            s3_client.download_file(bucket, analytics_key, analytics_local_path)
            return batch_folder
        except Exception:
            pass
            
    return None

# ──────────────────────────────────────────────
# Aggregation
# ──────────────────────────────────────────────
def load_analytics_for_date(batch_folder, date_str, s3_client=None, bucket=None, exotel_prefix=None, callerdesk_prefix=None):
    daily = load_daily_analytics(batch_folder)
    if daily: return daily

    if s3_client and bucket:
        parts = date_str.split('-')
        for base_prefix in [callerdesk_prefix, exotel_prefix, "Exotel/"]:
            if not base_prefix.endswith('/'): base_prefix += '/'
            daily = download_daily_analytics_from_s3(s3_client, bucket, base_prefix, date_str, parts[0], parts[1])
            if daily:
                save_daily_analytics(batch_folder, daily)
                return daily

    audio_files = get_audio_files(batch_folder)
    # Generic metadata loader
    metadata_list = load_metadata(batch_folder)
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
    try:
        conn = get_db_connection()
        cur = conn.cursor()
        
        all_records = []
        
        # Exotel Analytics
        cur.execute("SELECT date_str, data FROM exotel_call_analytics;")
        for row in cur.fetchall():
            date_val = row[0]
            date_str = date_val.strftime("%Y-%m-%d") if date_val else None
            if date_filter and date_str not in date_filter: continue
            data = row[1]
            data['date_str'] = date_str
            all_records.append(data)
            
        cur.close()
        conn.close()
        
        if not all_records: return pd.DataFrame()
        df = pd.DataFrame(all_records)
        for col in ["resolution_given"]:
            if col in df.columns: df[col] = df[col].fillna(False).astype(bool)
        for col in ["customer_satisfied", "resolution_satisfactory"]:
            if col in df.columns: df[col] = df[col].where(df[col].notna(), None)
        if "duration" in df.columns:
            df["duration"] = pd.to_numeric(df["duration"], errors="coerce").fillna(0).astype(int)
        return df
    except Exception as e:
        print(f"Failed to fetch analytics from DB: {e}. Falling back to S3.")
        all_records = []
        if date_filter:
            for date_str in date_filter:
                daily_records = load_analytics_for_date(cache_dir, date_str, s3_client, bucket, exotel_prefix, callerdesk_prefix)
                if daily_records:
                    for rec in daily_records:
                        rec['date_str'] = date_str
                        all_records.append(rec)
        
        if not all_records: return pd.DataFrame()
        
        df = pd.DataFrame(all_records)
        for col in ["resolution_given"]:
            if col in df.columns: df[col] = df[col].fillna(False).astype(bool)
        for col in ["customer_satisfied", "resolution_satisfactory"]:
            if col in df.columns: df[col] = df[col].where(df[col].notna(), None)
        if "duration" in df.columns:
            df["duration"] = pd.to_numeric(df["duration"], errors="coerce").fillna(0).astype(int)
        return df
