"""
Call Analyzer — AI-powered call classification engine for CallerDesk.

Uses DeepSeek to analyze call transcripts and return structured JSON:
  sentiment, category, subcategory, resolution, customer satisfaction, call quality.

Results are cached as {call_id}_analysis.json alongside transcripts.
Daily aggregates are stored as {date}_call_analytics.json on S3.

Mirrors the Exotel call_analyzer exactly in field structure and prompt design.
"""

import os
import json
import requests
from semantic_mapper import semantically_map_product

# ──────────────────────────────────────────────
# Classification Prompt (matches Exotel structure)
# ──────────────────────────────────────────────
CLASSIFICATION_PROMPT = """You are an expert call center analyst. Analyze the following customer service call transcript and return a JSON object with these exact fields. Be strict — only use the allowed values.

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
"""

VALID_SENTIMENTS = {"positive", "negative", "neutral"}
VALID_QUALITIES = {"good", "average", "poor"}


# ──────────────────────────────────────────────
# Core Analysis
# ──────────────────────────────────────────────
def analyze_call(transcript, caller_info, deepseek_api_key):
    """
    Analyze a single call transcript using DeepSeek.

    Returns:
        (analysis_dict, error_string) — one will be None
    """
    if not deepseek_api_key:
        return None, "DeepSeek API key missing."

    if not transcript or len(transcript.strip()) < 10:
        return _empty_analysis("Call too short or empty"), None

    url = "https://api.deepseek.com/chat/completions"
    headers = {
        "Content-Type": "application/json",
        "Authorization": f"Bearer {deepseek_api_key}"
    }
    payload = {
        "model": "deepseek-chat",
        "messages": [
            {"role": "system", "content": CLASSIFICATION_PROMPT},
            {"role": "user", "content": f"Call Info: {caller_info}\n\nTranscript:\n{transcript}"}
        ],
        "stream": False,
        "temperature": 0.1,
        "response_format": {"type": "json_object"}
    }

    try:
        response = requests.post(url, headers=headers, json=payload, timeout=60)
        if response.status_code == 200:
            content = response.json()["choices"][0]["message"]["content"]
            analysis = _parse_and_validate(content)
            return analysis, None
        elif response.status_code in [401, 402, 429] or "balance" in response.text.lower() or "credit" in response.text.lower():
            return None, "API_QUOTA_REACHED"
        else:
            return None, f"Error {response.status_code}: {response.text}"
    except requests.exceptions.Timeout:
        return None, "Request timed out"
    except Exception as e:
        return None, f"Request failed: {e}"


VALID_CATEGORIES = {
    "Order related help", "Order Not Yet Shipped", "Shipped but Not Delivered", 
    "Delivery Marked but Not Received", "Wrong Product Received", "Product Quality Issue", 
    "Cancellation Request", "Refund Not Received", "Payment Issues", "Coupon Not Working", 
    "Website / App Issue", "Item Missing", "Address / Phone Update", "Invoice Required", 
    "Warranty Registration", "Want to buy - FBT SE ha", "Asking for Shipping Fee", 
    "Wants to buy / Need Cc", "Wants to buy Attachme", "Pincode not serviceable", 
    "Consumer Forum Escala", "Requesting for Return", "Snapmint EMI Query", 
    "Order Modification", "Feedback / Suggestions", "Queries", "Others", "Marketing", "Inbound Calls"
}
VALID_SUBCATEGORIES = {
    "Product Damaged", "Product Defective", "Product Expired", "Warranty Claim", 
    "Less Quantity", "Skin allergy", "used product received", "Cool mode complaint", 
    "Courier Delay - Delhivery", "Courier Delay - Blitz", "Stuck in Transit", 
    "RTO in Transit", "Pick Complete", "Courier Delay - Ekart", "Courier Delay - Sky Air", 
    "Order shipped timely, as..."
}

VALID_HIERARCHY = {
    "Shipped but Not Delivered": {"Stuck in Transit", "RTO in Transit", "Courier Delay - Delhivery", "Courier Delay - Blitz", "Courier Delay - Ekart", "Courier Delay - Sky Air"},
    "Order related help": {"Stuck in Transit", "RTO in Transit", "Order shipped timely, as..."},
    "Product Quality Issue": {"Product Damaged", "Product Defective", "Product Expired", "Skin allergy", "used product received", "Cool mode complaint"},
    "Item Missing": {"Less Quantity"},
    "Warranty Registration": {"Warranty Claim"}
}

def map_to_exotel(raw_cat, raw_subcat):
    if not isinstance(raw_cat, str): raw_cat = ""
    if not isinstance(raw_subcat, str): raw_subcat = ""
    
    # Check if it's a perfectly valid hierarchical pair
    if raw_cat in VALID_CATEGORIES:
        if raw_cat in VALID_HIERARCHY:
            if raw_subcat in VALID_HIERARCHY[raw_cat]:
                return raw_cat, raw_subcat
        else:
            # For categories with no subcategories, subcat should be null
            return raw_cat, None
            
    # Fuzzy mapping fallback
    combined = f"{raw_cat} {raw_subcat}".lower()
    
    if "quality" in combined or "damage" in combined or "defect" in combined or "expire" in combined or "allergy" in combined or "used product" in combined or "cool mode" in combined:
        new_cat = "Product Quality Issue"
        if "damage" in combined: new_subcat = "Product Damaged"
        elif "defect" in combined: new_subcat = "Product Defective"
        elif "expire" in combined: new_subcat = "Product Expired"
        elif "allergy" in combined: new_subcat = "Skin allergy"
        elif "used" in combined: new_subcat = "used product received"
        elif "cool" in combined: new_subcat = "Cool mode complaint"
        else: new_subcat = None
        
    elif "cancel" in combined:
        new_cat = "Cancellation Request"
        new_subcat = None
        
    elif "shipped" in combined or "delivery" in combined or "delay" in combined or "delhivery" in combined or "blitz" in combined or "ekart" in combined or "sky air" in combined:
        new_cat = "Shipped but Not Delivered"
        if "stuck" in combined or "delay" in combined: new_subcat = "Stuck in Transit"
        elif "rto" in combined: new_subcat = "RTO in Transit"
        elif "delhivery" in combined: new_subcat = "Courier Delay - Delhivery"
        elif "blitz" in combined: new_subcat = "Courier Delay - Blitz"
        elif "ekart" in combined: new_subcat = "Courier Delay - Ekart"
        elif "sky air" in combined: new_subcat = "Courier Delay - Sky Air"
        else: new_subcat = None
        
    elif "order" in combined:
        new_cat = "Order related help"
        if "stuck" in combined: new_subcat = "Stuck in Transit"
        elif "rto" in combined: new_subcat = "RTO in Transit"
        else: new_subcat = None
        
    elif "refund" in combined:
        new_cat = "Refund Not Received"
        new_subcat = None
        
    elif "warranty" in combined:
        new_cat = "Warranty Registration"
        new_subcat = "Warranty Claim"
        
    elif "address" in combined or "phone" in combined:
        new_cat = "Address / Phone Update"
        new_subcat = None
        
    elif "feedback" in combined or "suggest" in combined:
        new_cat = "Feedback / Suggestions"
        new_subcat = None
        
    elif "payment" in combined or "money" in combined:
        new_cat = "Payment Issues"
        new_subcat = None
        
    elif "missing" in combined or "less quantity" in combined:
        new_cat = "Item Missing"
        new_subcat = "Less Quantity"
        
    elif "query" in combined or "queries" in combined:
        new_cat = "Queries"
        new_subcat = None
        
    else:
        new_cat = "Others"
        new_subcat = None
        
    return new_cat, new_subcat


def _parse_and_validate(json_str):
    """Parse DeepSeek JSON response and validate/fix fields."""
    try:
        data = json.loads(json_str)
    except json.JSONDecodeError:
        return _empty_analysis("Failed to parse AI response")

    if data.get("sentiment") not in VALID_SENTIMENTS:
        data["sentiment"] = "neutral"
        
    # Apply strict Exotel mapping
    raw_cat = data.get("category", "")
    raw_subcat = data.get("subcategory", "")
    new_cat, new_subcat = map_to_exotel(raw_cat, raw_subcat)
    data["category"] = new_cat
    data["subcategory"] = new_subcat
    
    # Strictly map product
    data["product_mentioned"] = semantically_map_product(data.get("product_mentioned", ""))
    
    if data.get("call_quality") not in VALID_QUALITIES:
        data["call_quality"] = "average"

    defaults = {
        "sentiment": "neutral",
        "category": "Others",
        "subcategory": None,
        "product_mentioned": None,
        "customer_satisfied": None,
        "resolution_given": False,
        "resolution_satisfactory": None,
        "call_quality": "average",
        "brief_summary": "No summary available"
    }
    for key, default in defaults.items():
        if key not in data:
            data[key] = default

    return data


def _empty_analysis(reason="Call too short or unintelligible"):
    """Return a default analysis for calls that can't be meaningfully analyzed."""
    return {
        "sentiment": "neutral",
        "category": "Others",
        "subcategory": None,
        "product_mentioned": None,
        "customer_satisfied": None,
        "resolution_given": False,
        "resolution_satisfactory": None,
        "call_quality": "average",
        "brief_summary": reason
    }


# ──────────────────────────────────────────────
# File I/O
# ──────────────────────────────────────────────
def get_analysis_path(batch_folder, audio_filename):
    return os.path.join(batch_folder, f"{audio_filename}_analysis.json")


def get_daily_analytics_path(batch_folder):
    return os.path.join(batch_folder, "call_analytics.json")


def load_analysis(batch_folder, audio_filename):
    path = get_analysis_path(batch_folder, audio_filename)
    if os.path.exists(path):
        try:
            with open(path, "r", encoding="utf-8") as f:
                return json.load(f)
        except (json.JSONDecodeError, IOError):
            return None
    return None


def save_analysis(batch_folder, audio_filename, analysis):
    path = get_analysis_path(batch_folder, audio_filename)
    try:
        with open(path, "w", encoding="utf-8") as f:
            json.dump(analysis, f, indent=2, ensure_ascii=False)
        return True
    except IOError:
        return False


def load_daily_analytics(batch_folder):
    path = get_daily_analytics_path(batch_folder)
    if os.path.exists(path):
        try:
            with open(path, "r", encoding="utf-8") as f:
                return json.load(f)
        except (json.JSONDecodeError, IOError):
            return None
    return None


def save_daily_analytics(batch_folder, analytics_list):
    path = get_daily_analytics_path(batch_folder)
    try:
        with open(path, "w", encoding="utf-8") as f:
            json.dump(analytics_list, f, indent=2, ensure_ascii=False)
        return True
    except IOError:
        return False


# ──────────────────────────────────────────────
# S3 Operations
# ──────────────────────────────────────────────
def get_analytics_s3_key(base_prefix, date_str, year, month):
    suffix = "_call_analytics.json"
    return f"{base_prefix}analytics/year={year}/month={month}/{date_str}{suffix}"


def upload_daily_analytics_to_s3(s3_client, bucket, base_prefix, date_str, year, month, analytics_list):
    try:
        s3_key = get_analytics_s3_key(base_prefix, date_str, year, month)
        s3_client.put_object(
            Bucket=bucket,
            Key=s3_key,
            Body=json.dumps(analytics_list, indent=2, ensure_ascii=False).encode('utf-8'),
            ContentType='application/json'
        )
        return True, None
    except Exception as e:
        return False, str(e)


def download_daily_analytics_from_s3(s3_client, bucket, base_prefix, date_str, year, month):
    try:
        s3_key = get_analytics_s3_key(base_prefix, date_str, year, month)
        response = s3_client.get_object(Bucket=bucket, Key=s3_key)
        content = response['Body'].read().decode('utf-8')
        return json.loads(content)
    except Exception:
        return None


# ──────────────────────────────────────────────
# Batch Processing
# ──────────────────────────────────────────────
def analyze_day(batch_folder, audio_files, metadata_list, deepseek_api_key, progress_callback=None, force=False):
    """
    Analyze all calls in a day that have transcripts.

    Args:
        batch_folder: Path to the date folder
        audio_files: List of audio filenames
        metadata_list: List of call metadata dicts (from CallerDesk JSON)
        deepseek_api_key: DeepSeek API key
        progress_callback: Optional function(current, total, filename) for progress
        force: If True, re-analyze even if analysis JSON exists

    Returns:
        (analytics_list, stats_dict)
    """
    # Build a lookup from filename to metadata
    meta_lookup = {}
    for call in metadata_list:
        call_id = call.get("Id", call.get("call_id", ""))
        for af in audio_files:
            if call_id and call_id in af:
                meta_lookup[af] = call
                break

    analytics_list = []
    stats = {"total": len(audio_files), "analyzed": 0, "skipped": 0, "errors": 0, "no_transcript": 0}

    for i, audio_file in enumerate(audio_files):
        if progress_callback:
            progress_callback(i + 1, len(audio_files), audio_file)

        # Check if analysis already exists (skip if not forcing)
        if not force:
            existing = load_analysis(batch_folder, audio_file)
            if existing:
                meta = meta_lookup.get(audio_file, {})
                record = _build_record(audio_file, existing, meta)
                analytics_list.append(record)
                stats["skipped"] += 1
                continue

        # Check if transcript exists
        transcript_path = os.path.join(batch_folder, f"{audio_file}_transcript.txt")
        if not os.path.exists(transcript_path):
            stats["no_transcript"] += 1
            continue

        with open(transcript_path, "r", encoding="utf-8") as f:
            transcript = f.read().strip()

        if not transcript or transcript.startswith("Error") or transcript.startswith("Request failed"):
            stats["no_transcript"] += 1
            continue

        # Run analysis
        meta = meta_lookup.get(audio_file, {})
        caller_info = f"From: {meta.get('From', 'Unknown')} → To: {meta.get('To', 'Unknown')}"

        analysis, error = analyze_call(transcript, caller_info, deepseek_api_key)
        if analysis:
            save_analysis(batch_folder, audio_file, analysis)
            record = _build_record(audio_file, analysis, meta)
            analytics_list.append(record)
            stats["analyzed"] += 1
        elif error == "API_QUOTA_REACHED":
            stats["errors"] += 1
            if progress_callback:
                progress_callback(i + 1, len(audio_files), "API Quota Reached. Pausing run.")
            break
        else:
            stats["errors"] += 1

    return analytics_list, stats


def _build_record(audio_filename, analysis, meta):
    """Combine analysis results with call metadata into a single record."""
    record = {
        "filename": audio_filename,
        "call_id": meta.get("Id", meta.get("call_id", "")),
        "date": meta.get("CreatedAt", meta.get("date", "")),
        "duration": meta.get("Duration", meta.get("duration", 0)),
        "from_phone": meta.get("From", meta.get("from_phone", "Unknown")),
        "to_phone": meta.get("To", meta.get("to_phone", "Unknown")),
        "customer_phone": meta.get("From", meta.get("customer_phone", "Unknown")),
        "agent_phone": meta.get("To", meta.get("agent_phone", "Unknown")),
        "recording_url": meta.get("RecordingUrl", meta.get("recording_url", "")),
    }
    record.update(analysis)
    return record
