import psycopg2
import toml
import os
import json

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
cur = conn.cursor()

cur.execute("SELECT data FROM call_analytics LIMIT 5;")
rows = cur.fetchall()
for r in rows:
    data = r[0]
    print(f"Call ID: {data.get('call_id')}")
    print(f"  Category: {data.get('category')} | Sub: {data.get('subcategory')}")
    print(f"  Product: {data.get('product_mentioned')}")
    if 'raw_ai_response' in data:
        try:
            raw = json.loads(data['raw_ai_response'])
            print(f"  Raw Cat: {raw.get('category')} | Raw Sub: {raw.get('subcategory')} | Raw Product: {raw.get('product_mentioned')}")
        except:
            print(f"  Raw Response: {data['raw_ai_response']}")
    print("-" * 40)
    
print("EXOTEL")
cur.execute("SELECT data FROM exotel_call_analytics LIMIT 2;")
rows = cur.fetchall()
for r in rows:
    data = r[0]
    print(f"Call ID: {data.get('call_id')}")
    if 'raw_ai_response' in data:
        try:
            raw = json.loads(data['raw_ai_response'])
            print(f"  Raw Cat: {raw.get('category')} | Raw Product: {raw.get('product_mentioned')}")
        except:
            print("  Raw response not valid JSON")
            
cur.close()
conn.close()
