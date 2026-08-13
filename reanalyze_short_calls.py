from db_manager import get_db_connection
import psycopg2
import json
import os
import glob
import sys
sys.path.append(r"C:\Users\harsh\OneDrive\Desktop\test-both\callerdesk-audio-player")
from call_analyzer import analyze_call

conn = get_db_connection()
cur = conn.cursor()

# Get api key from secrets
import toml
with open(r"C:\Users\harsh\OneDrive\Desktop\test-both\callerdesk-audio-player\.streamlit\secrets.toml", "r") as f:
    secrets = toml.load(f)
    api_key = secrets.get("deepseek", {}).get("api_key")

cache_dir = r"C:\Users\harsh\OneDrive\Desktop\test-both\cache"

# Build a lookup of all transcripts
transcript_files = glob.glob(os.path.join(cache_dir, "*", "*_transcript.txt"))
transcript_map = {}
for tf in transcript_files:
    basename = os.path.basename(tf).replace("_transcript.txt", "")
    transcript_map[basename] = tf

for table, pk_col in [("exotel_call_analytics", "filename"), ("call_analytics", "call_id")]:
    cur.execute(f"SELECT {pk_col}, data FROM {table} WHERE data->>'brief_summary' LIKE '%too short%'")
    rows = cur.fetchall()
    
    updates = 0
    for pk_val, data_str in rows:
        val = pk_val.replace(".mp3", "").replace(".wav", "")
        
        # Try to find the exact or partial match
        t_path = None
        if val in transcript_map:
            t_path = transcript_map[val]
        else:
            for k, v in transcript_map.items():
                if val in k:
                    t_path = v
                    break
        
        if t_path:
            with open(t_path, "r", encoding="utf-8") as f:
                transcript = f.read().strip()
                
            # If transcript really is empty or just error, skip
            if not transcript or len(transcript) < 10 or transcript.startswith("Error"):
                continue
                
            # Re-analyze!
            new_analysis, err = analyze_call(transcript, {"Duration": "100", "From": "0", "To": "0"}, api_key)
            if new_analysis and "Error" not in str(new_analysis.get("brief_summary", "")):
                # Keep original data ID if present
                if isinstance(data_str, str):
                    old_data = json.loads(data_str)
                else:
                    old_data = data_str
                
                # Update DB
                cur.execute(f"UPDATE {table} SET data = %s WHERE {pk_col} = %s", (json.dumps(new_analysis), pk_val))
                updates += 1
                
                # Also update local _analysis.json if exists
                analysis_path = t_path.replace("_transcript.txt", "_analysis.json")
                if os.path.exists(analysis_path):
                    with open(analysis_path, "w", encoding="utf-8") as af:
                        json.dump(new_analysis, af)
                        
    print(f"Re-analyzed and updated {updates} records in {table}")
    conn.commit()

cur.close()
conn.close()
