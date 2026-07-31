"""
Call Analyzer — AI-powered call classification engine.

Uses DeepSeek to analyze call transcripts and return structured JSON:
  sentiment, category, subcategory, resolution, customer satisfaction, agent info.

Results are cached as {mp3}_analysis.json alongside transcripts.
Daily aggregates are stored as {date}_call_analytics.json on S3.
"""

import os
import json
import requests

# ──────────────────────────────────────────────
# Classification Prompt
# ──────────────────────────────────────────────
CLASSIFICATION_PROMPT = """You are an expert call center analyst. Analyze the following customer service call transcript and return a JSON object with these exact fields. Be strict — only use the allowed values.

**Fields:**

1. "sentiment": One of "positive", "negative", "neutral"
   - positive: Customer is happy, grateful, or satisfied
   - negative: Customer is frustrated, angry, or dissatisfied
   - neutral: Customer is matter-of-fact, no strong emotion

2. "category": Choose the most appropriate Level 1 category from the following exact strings:
   "Order related help", "Order Not Yet Shipped", "Shipped but Not Delivered", "Delivery Marked but Not Received", "Wrong Product Received", "Product Quality Issue", "Cancellation Request", "Refund Not Received", "Payment Issues", "Coupon Not Working", "Website / App Issue", "Item Missing", "Address / Phone Update", "Invoice Required", "Warranty Registration", "Want to buy - FBT SE ha", "Asking for Shipping Fee", "Wants to buy / Need Cc", "Wants to buy Attachme", "Pincode not serviceable", "Consumer Forum Escala", "Requesting for Return", "Snapmint EMI Query", "Order Modification", "Feedback / Suggestions", "Queries", "Others", "Marketing", "Inbound Calls"

3. "subcategory": Choose the most appropriate Level 2 subcategory from the following exact strings, or null if none fit:
   "Product Damaged", "Product Defective", "Product Expired", "Warranty Claim", "Less Quantity", "Skin allergy", "used product received", "Cool mode complaint", "Courier Delay - Delhivery", "Courier Delay - Blitz", "Stuck in Transit", "RTO in Transit", "Pick Complete", "Courier Delay - Ekart", "Courier Delay - Sky Air", "Order shipped timely, as..."

4. "product_mentioned": Map the customer's mentioned product to the nearest Bombay Shaving Company (BSC) product category. Use ONLY one of the following exact strings:
   - "Razors & Blades" (e.g., Defender For Him/Her, Sensi Smart, Sensi Stud, Sensi Flo, blades, shaving kits)
   - "Trimmers & Grooming" (e.g., Beard Trimmer, Body Trimmer)
   - "Skincare & Bath" (e.g., Face wash, Charcoal face wash, scrub, soaps, moisturizer, face pack)
   - "Shaving Prep & Aftercare" (e.g., Shaving foams, creams, gels, after shave lotion/balm, brush, fitkari)
   - "Perfumes & Deos" (e.g., Veleno, Mexico, Miami, perfumes, deodorants, roll-ons)
   - "Others" (if a product is mentioned but doesn't fit above)
   - null (if no product is discussed at all)

5. "customer_satisfied": true if the customer seemed satisfied at the END of the call, false if not, null if unclear or call was too short

6. "resolution_given": true if the agent provided a clear resolution/answer/next-step, false if not

7. "resolution_satisfactory": true if the resolution appeared to satisfy the customer, false if not, null if no resolution was given or unclear

8. "call_quality": One of "good", "average", "poor"
   - good: Agent was professional, empathetic, resolved the issue
   - average: Agent addressed the issue but could improve
   - poor: Agent was unhelpful, rude, or failed to address the issue

9. "brief_summary": A one-line summary of what the call was about (max 100 chars)

**Rules:**
- Return ONLY valid JSON, no markdown, no explanation
- If the transcript is too short or unintelligible (e.g., just IVR prompts, silence, or <20 words), return:
  {"sentiment": "neutral", "category": "Others", "subcategory": null, "product_mentioned": null, "customer_satisfied": null, "resolution_given": false, "resolution_satisfactory": null, "call_quality": "average", "brief_summary": "Call too short or unintelligible"}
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
        else:
            return None, f"Error {response.status_code}: {response.text}"
    except requests.exceptions.Timeout:
        return None, "Request timed out"
    except Exception as e:
        return None, f"Request failed: {e}"


def _parse_and_validate(json_str):
    """Parse DeepSeek JSON response and validate/fix fields."""
    try:
        data = json.loads(json_str)
    except json.JSONDecodeError:
        return _empty_analysis("Failed to parse AI response")

    if data.get("sentiment") not in VALID_SENTIMENTS:
        data["sentiment"] = "neutral"
    if not data.get("category"):
        data["category"] = "Others"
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
def get_analysis_path(batch_folder, mp3_filename):
    return os.path.join(batch_folder, f"{mp3_filename}_analysis.json")


def get_daily_analytics_path(batch_folder):
    return os.path.join(batch_folder, "call_analytics.json")


def load_analysis(batch_folder, mp3_filename):
    path = get_analysis_path(batch_folder, mp3_filename)
    if os.path.exists(path):
        try:
            with open(path, "r", encoding="utf-8") as f:
                return json.load(f)
        except (json.JSONDecodeError, IOError):
            return None
    return None


def save_analysis(batch_folder, mp3_filename, analysis):
    path = get_analysis_path(batch_folder, mp3_filename)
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
    return f"{base_prefix}analytics/year={year}/month={month}/{date_str}_call_analytics.json"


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
def analyze_day(batch_folder, mp3_files, metadata, deepseek_api_key, progress_callback=None, force=False):
    """
    Analyze all calls in a day that have transcripts.

    Args:
        batch_folder: Path to the date folder
        mp3_files: List of mp3 filenames
        metadata: Dict of {filename: {from, to, date, duration, status}}
        deepseek_api_key: DeepSeek API key
        progress_callback: Optional function(current, total, mp3_name) for progress
        force: If True, re-analyze even if analysis JSON exists

    Returns:
        (analytics_list, stats_dict)
    """
    analytics_list = []
    stats = {"total": len(mp3_files), "analyzed": 0, "skipped": 0, "errors": 0, "no_transcript": 0}

    for i, mp3 in enumerate(mp3_files):
        if progress_callback:
            progress_callback(i + 1, len(mp3_files), mp3)

        # Check if analysis already exists (skip if not forcing)
        if not force:
            existing = load_analysis(batch_folder, mp3)
            if existing:
                meta = metadata.get(mp3, {})
                record = _build_record(mp3, existing, meta)
                analytics_list.append(record)
                stats["skipped"] += 1
                continue

        # Check if transcript exists
        transcript_path = os.path.join(batch_folder, f"{mp3}_transcript.txt")
        if not os.path.exists(transcript_path):
            stats["no_transcript"] += 1
            continue

        with open(transcript_path, "r", encoding="utf-8") as f:
            transcript = f.read().strip()

        if not transcript or transcript.startswith("Error") or transcript.startswith("Request failed") or transcript.startswith("ElevenLabs API key missing."):
            stats["no_transcript"] += 1
            continue

        # Run analysis
        meta = metadata.get(mp3, {})
        caller_info = f"From: {meta.get('from', 'Unknown')} → To: {meta.get('to', 'Unknown')}"

        analysis, error = analyze_call(transcript, caller_info, deepseek_api_key)
        if analysis:
            save_analysis(batch_folder, mp3, analysis)
            record = _build_record(mp3, analysis, meta)
            analytics_list.append(record)
            stats["analyzed"] += 1
        else:
            stats["errors"] += 1

    return analytics_list, stats


def _build_record(mp3_filename, analysis, meta):
    """Combine analysis results with call metadata into a single record."""
    from_phone = meta.get('from', 'Unknown')
    to_phone = meta.get('to', 'Unknown')

    # Try to extract from filename if metadata missing
    if from_phone == 'Unknown':
        parts = mp3_filename.replace('.mp3', '').split('_')
        try:
            to_idx = parts.index('to')
            from_phone = parts[to_idx - 1]
            to_phone = parts[to_idx + 1]
        except (ValueError, IndexError):
            pass

    record = {
        "filename": mp3_filename,
        "date": meta.get('date', ''),
        "duration": meta.get('duration', 0),
        "from_phone": from_phone,
        "to_phone": to_phone,
        "agent_phone": to_phone,
        "customer_phone": from_phone,
    }
    record.update(analysis)
    return record
