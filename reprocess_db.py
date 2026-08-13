import os
import json
import psycopg2
import toml
from download_and_analyze import analyze_call_with_deepseek, map_to_exotel, get_s3_client, S3_BUCKET_NAME, S3_PREFIX
from datetime import datetime

secrets_path = os.path.join("callerdesk-audio-player", ".streamlit", "secrets.toml")
secrets = toml.load(secrets_path)
db_config = secrets["postgres"]

conn = psycopg2.connect(
    host=db_config["host"],
    port=db_config["port"],
    user=db_config["user"],
    password=db_config["password"],
    dbname=db_config["dbname"]
)

def reprocess():
    cur = conn.cursor()
    cur.execute("SELECT call_id, date_str, data FROM call_analytics;")
    rows = cur.fetchall()
    
    total = len(rows)
    print(f"Found {total} records in call_analytics. Reprocessing...")
    
    updated_records_by_date = {}
    
    for idx, row in enumerate(rows, 1):
        call_id = row[0]
        date_str = row[1].strftime("%Y-%m-%d") if row[1] else None
        data = row[2]
        
        print(f"[{idx}/{total}] Processing {call_id}...")
        
        transcript = data.get("transcript", "")
        if not transcript or transcript == "API credits over":
            print(f"  Skipping {call_id}: No valid transcript.")
            # Still keep it in our list for S3 upload
            if date_str not in updated_records_by_date:
                updated_records_by_date[date_str] = []
            updated_records_by_date[date_str].append(data)
            continue
            
        call_info = {
            "Duration": data.get("duration"),
            "From": data.get("customer_phone"),
            "To": data.get("agent_phone")
        }
        
        analysis = analyze_call_with_deepseek(transcript, call_info)
        if not analysis:
            print(f"  Failed to get analysis for {call_id}")
            if date_str not in updated_records_by_date:
                updated_records_by_date[date_str] = []
            updated_records_by_date[date_str].append(data)
            continue
            
        mapped_cat, mapped_subcat = map_to_exotel(
            analysis.get('category', ''), 
            analysis.get('subcategory', '')
        )
        
        data["sentiment"] = analysis.get('sentiment', 'Unknown')
        data["category"] = mapped_cat
        data["subcategory"] = mapped_subcat
        data["agent_performance_score"] = analysis.get('agent_performance_score', 0)
        data["resolution_status"] = analysis.get('resolution_status', 'Unknown')
        data["customer_satisfied"] = analysis.get('customer_satisfied', None)
        data["resolution_given"] = analysis.get('resolution_given', False)
        data["resolution_satisfactory"] = analysis.get('resolution_satisfactory', None)
        data["call_quality"] = analysis.get('call_quality', 'Unknown')
        data["brief_summary"] = analysis.get('brief_summary', '')
        data["product_mentioned"] = analysis.get('product_mentioned', 'No Product Mentioned')
        data["ai_reasoning"] = analysis.get('ai_reasoning', '')
        data["raw_ai_response"] = analysis.get('raw_ai_response', '')
        
        print(f"  Updated: {mapped_cat} -> {mapped_subcat} | {data['product_mentioned']}")
        
        # Update DB
        cur.execute("UPDATE call_analytics SET data = %s WHERE call_id = %s;", (json.dumps(data), call_id))
        conn.commit()
        
        if date_str not in updated_records_by_date:
            updated_records_by_date[date_str] = []
        updated_records_by_date[date_str].append(data)
        
    cur.close()
    conn.close()
    
    # Upload to S3
    s3_client = get_s3_client()
    prefix = S3_PREFIX if S3_PREFIX.endswith("/") else f"{S3_PREFIX}/"
    
    print("\nUpdating S3 backups...")
    for date_str, records in updated_records_by_date.items():
        dt = datetime.strptime(date_str, "%Y-%m-%d")
        year = dt.strftime("%Y")
        month = dt.strftime("%m")
        s3_analytics_key = f"{prefix}analytics/year={year}/month={month}/{date_str}_call_analytics.json"
        
        try:
            s3_client.put_object(
                Bucket=S3_BUCKET_NAME,
                Key=s3_analytics_key,
                Body=json.dumps(records, indent=2).encode('utf-8'),
                ContentType="application/json"
            )
            print(f"Uploaded corrected data to {s3_analytics_key}")
        except Exception as e:
            print(f"Failed to upload to S3 for {date_str}: {e}")

if __name__ == "__main__":
    reprocess()
