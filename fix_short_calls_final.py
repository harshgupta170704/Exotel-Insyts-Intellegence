from db_manager import get_db_connection
import psycopg2
import json
import os
import requests
import toml
import time

conn = get_db_connection()
cur = conn.cursor()

# Get api key from secrets
with open(r"C:\Users\harsh\OneDrive\Desktop\callerdesk\callerdesk-audio-player\.streamlit\secrets.toml", "r") as f:
    secrets = toml.load(f)
    DEEPSEEK_API_KEY = secrets.get("deepseek", {}).get("api_key")

if not DEEPSEEK_API_KEY:
    # try reanalyze_all logic
    with open(r"C:\Users\harsh\OneDrive\Desktop\callerdesk\callerdesk-audio-player\.streamlit\secrets.toml", "r") as f:
        for line in f:
            if line.startswith("deepseek_api_key"):
                DEEPSEEK_API_KEY = line.split("=")[1].strip().strip('"')

cache_dir = r"C:\Users\harsh\Downloads\Insyt-Unified-Cache"

PROMPT = """You are an expert call center analyst. Analyze the following customer service call transcript and return a JSON object with these exact fields. Be strict - only use the allowed values.

**Fields:**

1. "sentiment": One of "positive", "negative", "neutral"

2. "category": Choose the most appropriate category from:
   "Order Inquiry", "Complaint", "Support", "Sales", "Billing", "Returns & Refunds",
   "Product Information", "Delivery Issue", "Account Management", "Technical Support",
   "Feedback", "General Inquiry", "Inbound Calls", "Others"

3. "subcategory": A more specific label for the call. Choose from:
   "Product Damaged", "Product Defective", "Warranty Claim", "Courier Delay",
   "Stuck in Transit", "RTO in Transit", "Wrong Number", "Not Reachable",
   "Price Inquiry", "Order Status", "Cancellation Request", "Refund Not Received",
   "Payment Issues", "Address Update", "Callback Request", "Follow-up",
   "Escalation", "New Order", "Demo Request", "Feedback Positive", "Feedback Negative",
   or null if none fit

4. "product_mentioned": The product or service discussed in the call. You MUST semantically map the product to EXACTLY ONE of the following 11 categories (or return "No Product Mentioned" if none fit):
   1. Shaving Products
   2. Beard Care
   3. Trimmers & Grooming Devices
   4. Face Care / Skincare
   5. Bath & Body
   6. Fragrances
   7. Hair Care
   8. Hair Removal
   9. Grooming Kits & Gift Sets
   10. Men's Grooming Combos
   11. Women's Products

5. "customer_satisfied": true if the customer seemed satisfied at the END of the call, false if not, null if unclear

6. "resolution_given": true if the agent provided a clear resolution/answer/next-step, false if not

7. "resolution_satisfactory": true if the resolution appeared to satisfy the customer, false if not, null if no resolution was given or unclear

8. "call_quality": One of "good", "average", "poor"

9. "brief_summary": A one-line summary of what the call was about (max 100 chars)

**Rules:**
- Return ONLY valid JSON, no markdown, no explanation
- product_mentioned MUST be an exact item from the catalog above, or "No Product Mentioned". Do NOT invent product names.
- Even if the transcript is very short, attempt to classify it based on the customer's intent. If it's completely empty or unintelligible silence, categorize as "Others" with brief_summary "Call empty or unintelligible".

Transcript:
"""

def analyze_with_deepseek(transcript):
    url = "https://api.deepseek.com/v1/chat/completions"
    headers = {"Content-Type": "application/json", "Authorization": f"Bearer {DEEPSEEK_API_KEY}"}
    payload = {
        "model": "deepseek-chat",
        "messages": [
            {"role": "system", "content": "You output strictly valid JSON. Never return markdown."},
            {"role": "user", "content": PROMPT + transcript}
        ],
        "temperature": 0.0,
        "response_format": {"type": "json_object"}
    }
    for attempt in range(3):
        try:
            resp = requests.post(url, headers=headers, json=payload, timeout=40)
            if resp.status_code == 200:
                return json.loads(resp.json()['choices'][0]['message']['content'])
            elif resp.status_code == 429:
                time.sleep(3)
                continue
            else:
                time.sleep(3)
        except:
            time.sleep(3)
    return None

import glob
transcript_files = glob.glob(os.path.join(cache_dir, "*", "*_transcript.txt"))
transcript_map = {}
for tf in transcript_files:
    basename = os.path.basename(tf).replace("_transcript.txt", "")
    transcript_map[basename] = tf

for table, pk_col in [("exotel_call_analytics", "filename"), ("call_analytics", "call_id")]:
    cur.execute(f"SELECT {pk_col}, data FROM {table} WHERE data->>'brief_summary' LIKE '%too short%'")
    rows = cur.fetchall()
    print(f"Found {len(rows)} too short calls in {table}")
    
    updates = 0
    for pk_val, data_str in rows:
        val = pk_val.replace(".mp3", "").replace(".wav", "")
        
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
                
            # Changed rule: only throw away if < 5 characters (e.g. completely empty)
            if not transcript or len(transcript) < 5 or transcript.startswith("Error"):
                continue
                
            print(f"Reanalyzing {pk_val}...")
            new_analysis = analyze_with_deepseek(transcript)
            
            if new_analysis:
                if isinstance(data_str, str):
                    old_data = json.loads(data_str)
                else:
                    old_data = data_str
                
                # Merge old fields that we need to keep
                for k, v in new_analysis.items():
                    old_data[k] = v
                old_data["transcript"] = transcript
                
                cur.execute(f"UPDATE {table} SET data = %s WHERE {pk_col} = %s", (json.dumps(old_data), pk_val))
                updates += 1
                
                analysis_path = t_path.replace("_transcript.txt", "_analysis.json")
                if os.path.exists(analysis_path):
                    with open(analysis_path, "w", encoding="utf-8") as af:
                        json.dump(old_data, af)
                        
    print(f"Re-analyzed and updated {updates} records in {table}")
    conn.commit()

cur.close()
conn.close()
