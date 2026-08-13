from db_manager import get_db_connection
import psycopg2
import json
import requests
import toml
import time
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed

# Ensure we can import the correct mapping function
sys.path.append(r"C:\Users\harsh\OneDrive\Desktop\test-both\callerdesk-audio-player")
from call_analyzer import map_to_exotel

conn = get_db_connection()
conn.autocommit = True
cur = conn.cursor()

# Get api key from secrets
with open(r"C:\Users\harsh\OneDrive\Desktop\test-both\callerdesk-audio-player\.streamlit\secrets.toml", "r") as f:
    secrets = toml.load(f)
    DEEPSEEK_API_KEY = secrets.get("deepseek", {}).get("api_key")

if not DEEPSEEK_API_KEY:
    with open(r"C:\Users\harsh\OneDrive\Desktop\test-both\callerdesk-audio-player\.streamlit\secrets.toml", "r") as f:
        for line in f:
            if line.startswith("deepseek_api_key"):
                DEEPSEEK_API_KEY = line.split("=")[1].strip().strip('"')

# The STRICT Correct Prompt
PROMPT = """You are an expert call center analyst. Analyze the following customer service call transcript and return a JSON object with these exact fields. Be strict — only use the allowed values.

**Fields:**

1. "sentiment": One of "positive", "negative", "neutral"

2 & 3. "category" and "subcategory": Choose the most appropriate Level 1 category and its corresponding Level 2 subcategory from the following hierarchical list. You MUST pick a valid pair. If a category has no subcategories listed, set "subcategory" to null.

- "Shipped but Not Delivered" (Valid Subcategories: "Stuck in Transit", "RTO in Transit", "Courier Delay - Delhivery", "Courier Delay - Blitz", "Courier Delay - Ekart", "Courier Delay - Sky Air")
- "Order related help" (Valid Subcategories: "Stuck in Transit", "RTO in Transit", "Order shipped timely, as...", null)
- "Product Quality Issue" (Valid Subcategories: "Product Damaged", "Product Defective", "Product Expired", "Skin allergy", "used product received", "Cool mode complaint")
- "Item Missing" (Valid Subcategories: "Less Quantity")
- "Warranty Registration" (Valid Subcategories: "Warranty Claim")
- Other valid categories (subcategory MUST be null): "Order Not Yet Shipped", "Delivery Marked but Not Received", "Wrong Product Received", "Cancellation Request", "Refund Not Received", "Payment Issues", "Coupon Not Working", "Website / App Issue", "Address / Phone Update", "Invoice Required", "Want to buy - FBT SE ha", "Asking for Shipping Fee", "Wants to buy / Need Cc", "Wants to buy Attachme", "Pincode not serviceable", "Consumer Forum Escala", "Requesting for Return", "Snapmint EMI Query", "Order Modification", "Feedback / Suggestions", "Queries", "Marketing", "Inbound Calls", "Others"

4. "product_mentioned": Map the customer's mentioned product to EXACTLY ONE of the following 11 categories (or "No Product Mentioned" if none fit):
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

5. "customer_satisfied": true if the customer seemed satisfied at the END of the call, false if not, null if unclear or call was too short

6. "resolution_given": true if the agent provided a clear resolution/answer/next-step, false if not

7. "resolution_satisfactory": true if the resolution appeared to satisfy the customer, false if not, null if no resolution was given or unclear

8. "call_quality": One of "good", "average", "poor"

9. "brief_summary": A one-line summary of what the call was about (max 100 chars)

**Rules:**
- Return ONLY valid JSON, no markdown, no explanation
- product_mentioned MUST be exactly one of the 11 options.
- If the transcript is completely empty or contains only unintelligible IVR prompts (with no customer/agent conversation), return:
  {"sentiment": "neutral", "category": "Others", "subcategory": null, "product_mentioned": "No Product Mentioned", "customer_satisfied": null, "resolution_given": false, "resolution_satisfactory": null, "call_quality": "average", "brief_summary": "Call empty or unintelligible"}

Transcript:
"""

def analyze_with_deepseek(transcript):
    url = "https://api.deepseek.com/chat/completions"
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
    for attempt in range(5):
        try:
            resp = requests.post(url, headers=headers, json=payload, timeout=60)
            if resp.status_code == 200:
                return json.loads(resp.json()['choices'][0]['message']['content'])
            elif resp.status_code == 429:
                time.sleep(3)
                continue
            else:
                time.sleep(3)
        except Exception as e:
            time.sleep(3)
    return None

def process_row(idx, total, pk_val, data_str, pk_col, table_name):
    if isinstance(data_str, str):
        old_data = json.loads(data_str)
    else:
        old_data = data_str
        
    transcript = old_data.get("transcript", "")
    if not transcript or len(transcript.strip()) < 10:
        return False
        
    new_analysis = analyze_with_deepseek(transcript)
    if new_analysis:
        raw_cat = new_analysis.get('category', '')
        raw_subcat = new_analysis.get('subcategory')
        mapped_cat, mapped_subcat = map_to_exotel(raw_cat, raw_subcat)
        
        old_data["category"] = mapped_cat
        old_data["subcategory"] = mapped_subcat
        old_data["sentiment"] = new_analysis.get("sentiment", "neutral")
        old_data["product_mentioned"] = new_analysis.get("product_mentioned", "No Product Mentioned")
        old_data["customer_satisfied"] = new_analysis.get("customer_satisfied")
        old_data["resolution_given"] = new_analysis.get("resolution_given", False)
        old_data["resolution_satisfactory"] = new_analysis.get("resolution_satisfactory")
        old_data["call_quality"] = new_analysis.get("call_quality", "average")
        old_data["brief_summary"] = new_analysis.get("brief_summary", "")
        old_data["raw_ai_response"] = json.dumps(new_analysis)
        
        # Open separate conn for update
        update_conn = get_db_connection()
        update_cur = update_conn.cursor()
        update_cur.execute(
            f"UPDATE {table_name} SET data = %s WHERE {pk_col} = %s",
            (json.dumps(old_data), pk_val)
        )
        update_conn.commit()
        update_conn.close()
        print(f"[{idx+1}/{total}] Mapped {pk_val} -> {mapped_cat} / {mapped_subcat}")
        return True
    return False

def process_table(table_name, pk_col):
    print(f"\n--- Processing {table_name} ---")
    cur.execute(f"SELECT {pk_col}, data FROM {table_name} WHERE data->>'category' = 'Others' AND data->>'brief_summary' NOT LIKE '%Call empty or unintelligible%' AND data->>'brief_summary' NOT LIKE '%too short%'")
    rows = cur.fetchall()
    
    print(f"Found {len(rows)} calls categorized as 'Others' to re-analyze.")
    
    updates = 0
    with ThreadPoolExecutor(max_workers=20) as executor:
        futures = {
            executor.submit(process_row, idx, len(rows), row[0], row[1], pk_col, table_name): row[0]
            for idx, row in enumerate(rows)
        }
        for future in as_completed(futures):
            try:
                if future.result():
                    updates += 1
            except Exception as e:
                print("Error processing row:", e)
        
    print(f"Completed {table_name}. Updated {updates} records.")

process_table("exotel_call_analytics", "filename")
process_table("call_analytics", "call_id")

conn.close()
