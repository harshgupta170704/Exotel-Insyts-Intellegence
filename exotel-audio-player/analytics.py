"""
Call Intelligence Analytics Dashboard

Comprehensive analytics for Exotel call recordings:
  - Sentiment analysis (positive/negative/neutral)
  - Category classification (order/warranty/shipment/other)
  - Agent performance tracking
  - Resolution metrics
  - Customer satisfaction
"""

import os
import json
import streamlit as st
import pandas as pd
import altair as alt
import boto3
from datetime import datetime

from call_analyzer import (
    analyze_day, save_daily_analytics, upload_daily_analytics_to_s3,
    download_daily_analytics_from_s3, load_daily_analytics,
)
from data_loader import (
    scan_local_dates, load_all_analytics, get_mp3_files, load_metadata,
    load_analytics_for_date,
)

# ──────────────────────────────────────────────
# Page Config
# ──────────────────────────────────────────────
# st.set_page_config(
#     page_title="Call Intelligence Dashboard",
#     page_icon="📊",
#     layout="wide",
#     initial_sidebar_state="expanded"
# )

# ──────────────────────────────────────────────
# Styling
# ──────────────────────────────────────────────
st.markdown("""
<style>
    @import url('https://fonts.googleapis.com/css2?family=Inter:wght@300;400;500;600;700&display=swap');

    html, body, [class*="css"] { font-family: 'Inter', sans-serif; }

    .kpi-card {
        background: linear-gradient(135deg, #1a1a2e 0%, #16213e 100%);
        border: 1px solid rgba(255,255,255,0.08);
        border-radius: 16px;
        padding: 16px 8px;
        text-align: center;
        transition: transform 0.2s, box-shadow 0.2s;
    }
    .kpi-card:hover {
        transform: translateY(-2px);
        box-shadow: 0 8px 25px rgba(0,0,0,0.3);
    }
    .kpi-value {
        font-size: 1.7rem;
        font-weight: 700;
        margin: 4px 0;
        background: linear-gradient(135deg, #00d2ff, #3a7bd5);
        -webkit-background-clip: text;
        -webkit-text-fill-color: transparent;
    }
    .kpi-value.green {
        background: linear-gradient(135deg, #11998e, #38ef7d);
        -webkit-background-clip: text;
        -webkit-text-fill-color: transparent;
    }
    .kpi-value.red {
        background: linear-gradient(135deg, #eb3349, #f45c43);
        -webkit-background-clip: text;
        -webkit-text-fill-color: transparent;
    }
    .kpi-value.amber {
        background: linear-gradient(135deg, #f7971e, #ffd200);
        -webkit-background-clip: text;
        -webkit-text-fill-color: transparent;
    }
    .kpi-value.purple {
        background: linear-gradient(135deg, #667eea, #764ba2);
        -webkit-background-clip: text;
        -webkit-text-fill-color: transparent;
    }
    .kpi-label {
        font-size: 0.75rem;
        color: #8892b0;
        font-weight: 500;
        text-transform: uppercase;
        letter-spacing: 0.5px;
    }

    .section-header {
        font-size: 1.3rem;
        font-weight: 600;
        color: #ccd6f6;
        margin: 24px 0 12px 0;
        padding-bottom: 8px;
        border-bottom: 2px solid rgba(100, 126, 234, 0.3);
    }

    div[data-testid="stMetricValue"] { font-size: 1.8rem; }

    .stTabs [data-baseweb="tab-list"] {
        gap: 8px;
    }
    .stTabs [data-baseweb="tab"] {
        border-radius: 8px;
        padding: 8px 20px;
    }
</style>
""", unsafe_allow_html=True)


# ──────────────────────────────────────────────
# Load Secrets & S3 Client
# ──────────────────────────────────────────────
try:
    aws_secrets = st.secrets["aws"]
    bucket_name = aws_secrets["bucket_name"]
    s3_prefix = aws_secrets.get("s3_prefix", "exotel-processed/")
    base_prefix = s3_prefix if s3_prefix.endswith('/') else f"{s3_prefix}/"
except KeyError as e:
    st.error(f"Missing AWS config in secrets.toml: {e}")
    st.stop()

deepseek_api_key = st.secrets.get("deepseek_api_key")

LOCAL_CACHE_DIR = os.environ.get("RECORDING_CACHE_DIR", r"C:\Users\harsh\Downloads\Harsh-exotel")

@st.cache_resource
def get_s3_client():
    ak = aws_secrets.get("access_key_id")
    sk = aws_secrets.get("secret_access_key")
    rg = aws_secrets.get("region")
    if ak and sk and rg:
        return boto3.client('s3', aws_access_key_id=ak, aws_secret_access_key=sk, region_name=rg)
    return boto3.client('s3')

try:
    s3 = get_s3_client()
except Exception as e:
    st.error(f"Failed to create S3 client: {e}")
    st.stop()


# ──────────────────────────────────────────────
# Helper: KPI Card
# ──────────────────────────────────────────────
def kpi_card(label, value, color=""):
    color_class = f" {color}" if color else ""
    st.markdown(f"""
    <div class="kpi-card">
        <div class="kpi-label">{label}</div>
        <div class="kpi-value{color_class}">{value}</div>
    </div>
    """, unsafe_allow_html=True)


# ──────────────────────────────────────────────
# Sidebar Navigation
# ──────────────────────────────────────────────
st.sidebar.title('Navigation')
nav_mode = st.sidebar.radio('Select View', ['🧠 AI Intelligence', '📊 Raw Data (JSON)'])
st.sidebar.divider()

if nav_mode == '📊 Raw Data (JSON)':
    # Inline imports for this mode
    from datetime import datetime
    
    st.title("📞 Exotel Call Analytics Dashboard")
    st.markdown("View Exotel call records fetched dynamically from PostgreSQL to analyze call volume, missed calls, and time-of-day distributions.")

    # --- Sidebar Controls for Data Sync & Fetch ---
    st.sidebar.header("Data Fetching (Exotel -> PostgreSQL)")
    st.sidebar.write("Select a date range to view. If data is missing in Postgres, it will be fetched directly from Exotel.")
    
    import datetime
    import pandas as pd
    
    today = datetime.date.today()
    start_date = st.sidebar.date_input("Start Date", value=today - datetime.timedelta(days=7))
    end_date = st.sidebar.date_input("End Date", value=today)
    
    if st.sidebar.button("Load Data"):
        st.session_state["raw_data_start"] = start_date
        st.session_state["raw_data_end"] = end_date
        st.session_state["raw_data_loaded"] = True
        
    if not st.session_state.get("raw_data_loaded", False):
        st.info("Please select a date range and click 'Load Data' in the sidebar to view calls.")
        st.stop()
        
    current_start = st.session_state["raw_data_start"]
    current_end = st.session_state["raw_data_end"]
    
    if current_start > current_end:
        st.sidebar.error("Start Date must be before End Date.")
        st.stop()
        
    start_str = current_start.strftime("%Y-%m-%d")
    end_str = current_end.strftime("%Y-%m-%d")
    
    # Load Data from PostgreSQL for the selected date range
    try:
        from db_manager import get_db_connection
        conn = get_db_connection()
        # Ensure we capture dates properly since date_created is varchar in DB
        query = f"SELECT data FROM raw_exotel_data WHERE date_created >= '{start_str} 00:00:00' AND date_created <= '{end_str} 23:59:59'"
        df_records = pd.read_sql(query, conn)
        conn.close()
        
        if df_records.empty:
            st.info(f"No data found in PostgreSQL for {start_str} to {end_str}. Fetching directly from Exotel API...")
            try:
                from exotel_direct_fetcher import fetch_and_upsert_exotel_data
                with st.spinner("Fetching data from Exotel API..."):
                    fetch_and_upsert_exotel_data(start_str, end_str)
                    
                    # Re-query
                    conn = get_db_connection()
                    df_records = pd.read_sql(query, conn)
                    conn.close()
                    if not df_records.empty:
                        st.success("Successfully fetched and saved data from Exotel!")
                    else:
                        st.warning("No calls found on Exotel for this date range.")
                        st.stop()
            except Exception as e:
                st.error(f"Failed to fetch from Exotel API: {e}")
                st.stop()
                
        import json
        calls = []
        for d in df_records["data"]:
            if isinstance(d, str):
                calls.append(json.loads(d))
            else:
                calls.append(d)
                
        df = pd.DataFrame(calls)
    except Exception as e:
        st.error(f"Error loading raw data: {e}")
        st.stop()

    # Ensure required columns exist
    required_columns = ["DateCreated", "Duration", "From", "To"]
    missing_cols = [c for c in required_columns if c not in df.columns]
    if missing_cols:
        st.error(f"Missing required columns in the JSON file: {missing_cols}")
        st.stop()

    # Preprocess Data
    # Convert DateCreated to datetime
    df["DateCreated"] = pd.to_datetime(df["DateCreated"], errors='coerce')
    df["Duration"] = pd.to_numeric(df["Duration"], errors='coerce').fillna(0)

    import os
    LOCAL_CACHE_DIR = os.environ.get("RECORDING_CACHE_DIR", r"C:\Users\harsh\Downloads\Harsh-exotel")

    @st.cache_data(ttl=10)
    def get_downloaded_sids():
        downloaded_sids = set()
        if os.path.exists(LOCAL_CACHE_DIR):
            for root, dirs, files in os.walk(LOCAL_CACHE_DIR):
                for file in files:
                    if file == "metadata.csv":
                        try:
                            meta_df = pd.read_csv(os.path.join(root, file))
                            if "CallSid" in meta_df.columns and "Status" in meta_df.columns:
                                success_sids = meta_df[meta_df["Status"] == "success"]["CallSid"].tolist()
                                downloaded_sids.update(success_sids)
                        except:
                            pass
                    elif file.endswith('.mp3'):
                        # Fallback to parsing filename
                        sid = file.split('_')[-1].replace('.mp3', '')
                        downloaded_sids.add(sid)
        return downloaded_sids

    # Drop rows with invalid dates
    df = df.dropna(subset=["DateCreated"])

    # Determine Picked (Answered) vs Missed
    df["IsPicked"] = df["Duration"] > 0
    df["CallStatus"] = df["IsPicked"].apply(lambda x: "Picked" if x else "Missed")

    # Determine which calls actually have a downloaded recording
    downloaded_sids = get_downloaded_sids()
    if "Sid" in df.columns:
        df["HasRecording"] = df["Sid"].isin(downloaded_sids)
    else:
        df["HasRecording"] = False

    # --- Filters ---
    st.sidebar.header("Filters")

    # Exotel Number Prefix filter (Optional)
    exotel_prefix = st.sidebar.text_input("Exotel Number Prefix (e.g., 8069)", value="")

    # Apply Filters
    filtered_df = df.copy()

    # 2. Exotel Prefix Filter
    # We check if either 'From' or 'To' starts with the prefix.
    if exotel_prefix:
        mask_prefix = filtered_df["To"].astype(str).str.contains(exotel_prefix, na=False) | \
                      filtered_df["From"].astype(str).str.contains(exotel_prefix, na=False)
        filtered_df = filtered_df.loc[mask_prefix].copy()

    if filtered_df.empty:
        st.warning(f"No data available for the selected filters (Date: {start_date} to {end_date}, Prefix: '{exotel_prefix}').")
        st.write("Here is a sample of the numbers in your file to help you adjust the Exotel Number Prefix:")
        st.dataframe(df[["From", "To"]].drop_duplicates().head(10), use_container_width=True, hide_index=True)
        st.stop()

    # --- Time Bucket Classification ---
    def get_time_bucket(hour):
        if 0 <= hour < 10:
            return "12 AM to 10 AM"
        elif 10 <= hour < 19:
            return "10 AM to 7 PM"
        else:
            return "7 PM to 12 AM"

    filtered_df["Hour"] = filtered_df["DateCreated"].dt.hour
    filtered_df["TimeBucket"] = filtered_df["Hour"].apply(get_time_bucket)

    # --- Identify the Customer Number (for Repeat Callers) ---
    # If 'To' starts with exotel_prefix, the customer is 'From'. Else the customer is 'To'.
    def get_customer_number(row, prefix):
        to_num = str(row["To"])
        from_num = str(row["From"])
        if to_num.startswith(prefix):
            return from_num
        elif from_num.startswith(prefix):
            return to_num
        return from_num # fallback

    filtered_df["CustomerNumber"] = filtered_df.apply(lambda r: get_customer_number(r, exotel_prefix), axis=1)


    # --- KPI Calculation ---
    total_calls = len(filtered_df)
    picked_calls = filtered_df["IsPicked"].sum()
    total_recordings = filtered_df["HasRecording"].sum()
    missed_calls = total_calls - total_recordings
    picked_percentage = (total_recordings / total_calls * 100) if total_calls > 0 else 0
    avg_duration = filtered_df.loc[filtered_df["IsPicked"], "Duration"].mean()
    if pd.isna(avg_duration):
        avg_duration = 0

    # Repeat Callers
    caller_counts = filtered_df["CustomerNumber"].value_counts()
    repeat_callers_count = (caller_counts > 1).sum()

    # --- Dashboard UI ---
    st.header("Key Metrics")
    c1, c2, c3, c4, c5, c6 = st.columns(6)
    c1.metric("Total Calls", f"{total_calls:,}")
    c2.metric("Total Recordings", f"{total_recordings:,}")
    c3.metric("Missed/No Record", f"{missed_calls:,}")
    c4.metric("% Answered", f"{picked_percentage:.1f}%")
    c5.metric("Avg Duration", f"{avg_duration:.1f}s")
    c6.metric("Repeat Callers", f"{repeat_callers_count:,}")

    st.divider()

    col1, col2 = st.columns([1, 1])

    with col1:
        st.subheader("Calls by Time of Day")
        # Group by TimeBucket and CallStatus
        # We want a stacked bar chart showing Picked vs Missed in each bucket
        time_bucket_order = ["12 AM to 10 AM", "10 AM to 7 PM", "7 PM to 12 AM"]

        bucket_counts = filtered_df.groupby(["TimeBucket", "CallStatus"]).size().reset_index(name="Count")

        if not bucket_counts.empty:
            # Convert TimeBucket to categorical for correct sorting
            bucket_counts["TimeBucket"] = pd.Categorical(bucket_counts["TimeBucket"], categories=time_bucket_order, ordered=True)
            bucket_counts = bucket_counts.sort_values("TimeBucket")

            # Pivot for stacked bar chart using Streamlit native charts
            pivot_df = bucket_counts.pivot(index="TimeBucket", columns="CallStatus", values="Count").fillna(0)
            st.bar_chart(pivot_df, use_container_width=True)
        else:
            st.info("No data for Time of Day chart.")

    with col2:
        st.subheader("Density of Picked Calls Over Time")
        # Density graph of picked calls. We will aggregate by date and hour.
        picked_df = filtered_df[filtered_df["IsPicked"]].copy()
        if not picked_df.empty:
            # Floor date to the nearest hour for the trend
            picked_df["DateHour"] = picked_df["DateCreated"].dt.floor("h")
            density_counts = picked_df.groupby("DateHour").size().reset_index(name="Picked Calls")
            density_counts.set_index("DateHour", inplace=True)

            st.line_chart(density_counts, use_container_width=True)
        else:
            st.info("No picked calls available to show density graph.")

    st.divider()

    col3, col4 = st.columns([1, 2])

    with col3:
        st.subheader("Top Repeat Callers")
        if repeat_callers_count > 0:
            repeaters = caller_counts[caller_counts > 1].reset_index()
            repeaters.columns = ["Customer Number", "Total Calls"]
            st.dataframe(repeaters, use_container_width=True, hide_index=True)
        else:
            st.info("No repeat callers found in the selected interval.")

    with col4:
        st.subheader("Recent Calls Data")
        # Show the raw/filtered data but just relevant columns
        display_df = filtered_df[["DateCreated", "CustomerNumber", "Duration", "CallStatus", "TimeBucket"]].sort_values("DateCreated", ascending=False).head(100)
        st.dataframe(display_df, use_container_width=True, hide_index=True)

    
    st.stop()

# ──────────────────────────────────────────────
# Title
# ──────────────────────────────────────────────
st.markdown("# 📊 Call Intelligence Dashboard")
st.markdown("*AI-powered sentiment, classification, and agent performance analytics*")

# ──────────────────────────────────────────────
# Sidebar — Data Management
# ──────────────────────────────────────────────
st.sidebar.header("📁 Data Management")

# Scan local dates
local_dates = scan_local_dates(LOCAL_CACHE_DIR)
date_strings = [d["date"] for d in local_dates]

if not date_strings:
    st.warning("No data found in local cache. Download recordings first using app.py.")
    st.stop()

# Date filter
st.sidebar.subheader("Date Range")
min_date = datetime.strptime(min(date_strings), "%Y-%m-%d").date()
max_date = datetime.strptime(max(date_strings), "%Y-%m-%d").date()

start_date = st.sidebar.date_input("From", min_date, min_value=min_date, max_value=max_date)
end_date = st.sidebar.date_input("To", max_date, min_value=min_date, max_value=max_date)

filtered_dates = [d for d in date_strings if start_date <= datetime.strptime(d, "%Y-%m-%d").date() <= end_date]

# Show date inventory
st.sidebar.subheader("Available Dates")
for d_info in local_dates:
    if d_info["date"] in filtered_dates:
        icon = "✅" if d_info["has_daily_analytics"] else ("📝" if d_info["transcript_count"] > 0 else "⏳")
        st.sidebar.caption(f"{icon} {d_info['date']} — {d_info['mp3_count']} calls, {d_info['transcript_count']} transcripts, {d_info['analysis_count']} analyzed")


# ──────────────────────────────────────────────
# Sidebar — Process Day
# ──────────────────────────────────────────────
st.sidebar.divider()
st.sidebar.subheader("🔄 Process a Day")
process_date = st.sidebar.selectbox("Select date to analyze", filtered_dates, key="process_date_select")

if process_date:
    d_info = next((d for d in local_dates if d["date"] == process_date), None)
    if d_info:
        st.sidebar.caption(f"📊 {d_info['transcript_count']} transcripts → {d_info['analysis_count']} analyzed")

        if st.sidebar.button("🧠 Analyze Transcripts", use_container_width=True, type="primary"):
            batch_folder = d_info["path"]
            mp3_files = get_mp3_files(batch_folder)
            metadata = load_metadata(batch_folder)

            progress_bar = st.sidebar.progress(0, text="Analyzing...")
            status_text = st.sidebar.empty()

            def progress_cb(current, total, name):
                progress_bar.progress(current / total, text=f"Analyzing {current}/{total}...")

            analytics_list, stats = analyze_day(
                batch_folder, mp3_files, metadata,
                deepseek_api_key, progress_callback=progress_cb
            )

            if analytics_list:
                save_daily_analytics(batch_folder, analytics_list)
                # Upload to S3
                parts = process_date.split('-')
                upload_daily_analytics_to_s3(
                    s3, bucket_name, base_prefix,
                    process_date, parts[0], parts[1], analytics_list
                )

            progress_bar.progress(1.0, text="Done!")
            st.sidebar.success(
                f"✅ Analyzed: {stats['analyzed']} new | "
                f"Cached: {stats['skipped']} | "
                f"Errors: {stats['errors']} | "
                f"No transcript: {stats['no_transcript']}"
            )
            st.rerun()


# ──────────────────────────────────────────────
# Load Analytics Data
# ──────────────────────────────────────────────
@st.cache_data(ttl=30, show_spinner=False)
def get_analytics_df(dates_tuple):
    return load_all_analytics(
        LOCAL_CACHE_DIR,
        date_filter=list(dates_tuple),
        s3_client=s3, bucket=bucket_name, base_prefix=base_prefix
    )

with st.spinner("Loading analytics data..."):
    df = get_analytics_df(tuple(filtered_dates))
    
    if not df.empty:
        # Normalize categories to combine similar ones
        def normalize_cat(cat):
            if not isinstance(cat, str):
                return cat
            cat_lower = cat.lower().replace('_', ' ')
            if "delay" in cat_lower: return "Delayed Delivery"
            if "cancel" in cat_lower: return "Cancellation Request"
            if "payment" in cat_lower: return "Payment Issues"
            if "defect" in cat_lower or "quality" in cat_lower or "damage" in cat_lower: return "Product Quality Issue"
            if "wrong product" in cat_lower: return "Wrong Product Received"
            if "missing" in cat_lower or "less quantity" in cat_lower: return "Item Missing"
            if "warranty" in cat_lower: return "Warranty"
            if "order" in cat_lower: return "Order Related Help"
            if "ship" in cat_lower or "delivery" in cat_lower and "delay" not in cat_lower: return "Shipment"
            if cat_lower in ["other", "others", "none", "other (please specify)"]: return "Others"
            return cat.replace('_', ' ').title()

        def normalize_subcat(subcat):
            if not isinstance(subcat, str):
                return subcat
            s = subcat.lower().replace('_', ' ')
            if "delay" in s or "stuck" in s: return "Delayed Delivery"
            if "cancel" in s: return "Cancellation Request"
            if "payment" in s: return "Payment Issues"
            if "missing" in s or "less quantity" in s: return "Item Missing"
            if "wrong product" in s: return "Wrong Product Received"
            if "defect" in s or "quality" in s or "damage" in s or "allergy" in s or "used product" in s or "expire" in s: return "Product Quality Issue"
            if "return" in s or "pick" in s: return "Return Pickup"
            if "address" in s or "phone" in s: return "Address/Phone Update"
            if "order not" in s or "not yet shipped" in s: return "Order Not Yet Shipped"
            # Keep order subcategories specific and avoid overlap with category 'Order Related Help'
            if s in ["order related help", "order related", "order", "general order query", "track order"]: return "General Order Query"
            return subcat.replace('_', ' ').title()
            
        if "category" in df.columns:
            df["category"] = df["category"].apply(normalize_cat)
            
        if "subcategory" in df.columns:
            df["subcategory"] = df["subcategory"].apply(normalize_subcat)
            
        # Ensure category is set correctly if subcategory strongly indicates a specific bucket
        if "category" in df.columns and "subcategory" in df.columns:
            def sync_category(row):
                cat = row["category"]
                subcat = row["subcategory"]
                if isinstance(subcat, str):
                    s = subcat.lower()
                    if "wrong product" in s: return "Wrong Product Received"
                    if "defect" in s or "quality" in s or "damage" in s or "allergy" in s or "used product" in s or "expire" in s: return "Product Quality Issue"
                    if "warranty" in s: return "Warranty"
                    if "missing" in s or "less quantity" in s: return "Item Missing"
                    if "delay" in s or "stuck" in s: return "Delayed Delivery"
                    if "cancel" in s: return "Cancellation Request"
                    if "payment" in s: return "Payment Issues"
                return cat
            df["category"] = df.apply(sync_category, axis=1)
            
            # Fill empty subcategories with a general fallback based on their category
            def fill_empty_subcat(row):
                cat = row["category"]
                subcat = row["subcategory"]
                if pd.isna(subcat) or subcat is None or str(subcat).strip().lower() in ["none", "other", "others", ""]:
                    if cat == "Warranty": return "General Warranty"
                    if cat == "Product Quality Issue": return "General Quality Issue"
                    if cat == "Shipment": return "General Shipment Query"
                    if cat == "Order Related Help": return "General Order Query"
                    return cat
                return subcat
            df["subcategory"] = df.apply(fill_empty_subcat, axis=1)
        
        # Recategorize short/empty calls into a distinct "Short Calls" category
        if "brief_summary" in df.columns and "category" in df.columns:
            short_call_mask = df["brief_summary"].str.contains("too short", case=False, na=False)
            df.loc[short_call_mask, "category"] = "Short Calls"
            
        # Semantic mapping for historical arbitrary products to strict BSC categories
        def normalize_product(p):
            if pd.isna(p) or not isinstance(p, str): return "No Product Mentioned"
            p_lower = p.lower()
            
            valid_cats = ["Razors & Blades", "Trimmers & Grooming", "Skincare & Bath", "Shaving Prep & Aftercare", "Perfumes & Deos", "Others", "No Product Mentioned"]
            for v in valid_cats:
                if p.strip().lower() == v.lower(): return v
                
            if "none" in p_lower or "not mentioned" in p_lower or "n/a" in p_lower or "no product" in p_lower or p.strip() == "-": return "No Product Mentioned"
                
            if "trimmer" in p_lower or "groomer" in p_lower or "bft" in p_lower: return "Trimmers & Grooming"
            if "razor" in p_lower or "blade" in p_lower or "shaver" in p_lower or "sensi" in p_lower or "defender" in p_lower: return "Razors & Blades"
            if "perfume" in p_lower or "fragrance" in p_lower or "cologne" in p_lower or "scent" in p_lower or "veleno" in p_lower or "deo" in p_lower: return "Perfumes & Deos"
            if "skin" in p_lower or "wash" in p_lower or "cream" in p_lower or "lotion" in p_lower or "charcoal" in p_lower or "soap" in p_lower or "pack" in p_lower or "scrub" in p_lower: return "Skincare & Bath"
            if "foam" in p_lower or "gel" in p_lower or "after shave" in p_lower or "balm" in p_lower or "brush" in p_lower or "fitkari" in p_lower: return "Shaving Prep & Aftercare"
            
            return "Others"

        if "product_mentioned" in df.columns:
            df["product_mentioned"] = df["product_mentioned"].apply(normalize_product)
            
        # Fix PyArrow ArrowTypeError for mixed type boolean columns from LLM output
        for col in ["Satisfied", "IsActionable"]:
            if col in df.columns:
                df[col] = df[col].astype(str)

if df.empty:
    st.info("No analyzed calls found for the selected date range. Use the sidebar to process transcripts first.")
    st.markdown("""
    ### Getting Started
    1. **Transcribe calls** — Run `python batch_transcribe.py 2026-06-03` from terminal
    2. **Analyze** — Click "🧠 Analyze Transcripts" in the sidebar for any date with transcripts
    3. **View insights** — Analytics will appear here automatically
    """)
    st.stop()


# ──────────────────────────────────────────────
# Sidebar Filters
# ──────────────────────────────────────────────
st.sidebar.divider()
st.sidebar.subheader("🔍 Filters")

# Sentiment filter
sentiments = sorted(df["sentiment"].dropna().unique().tolist()) if "sentiment" in df.columns else []
selected_sentiments = st.sidebar.multiselect("Sentiment", sentiments, default=sentiments)

# Category filter
categories = sorted(df["category"].dropna().unique().tolist()) if "category" in df.columns else []
selected_categories = st.sidebar.multiselect("Category", categories, default=categories)

# Subcategory filter
subcategories = sorted(df["subcategory"].dropna().unique().tolist()) if "subcategory" in df.columns else []
selected_subcategories = st.sidebar.multiselect("Subcategory", subcategories, default=subcategories)

# Product filter
products = sorted(df["product_mentioned"].dropna().unique().tolist()) if "product_mentioned" in df.columns else []
selected_products = st.sidebar.multiselect("Products Mentioned", products, default=products)

# Agent filter
agents = sorted(df["agent_phone"].dropna().unique().tolist()) if "agent_phone" in df.columns else []
selected_agents = st.sidebar.multiselect("Agent Phone", agents, default=agents)

# Customer filter
customers = sorted(df["customer_phone"].dropna().unique().tolist()) if "customer_phone" in df.columns else []
selected_customers = st.sidebar.multiselect("Customer Phone", customers, default=customers)

# Apply filters
mask = pd.Series(True, index=df.index)
if selected_sentiments and "sentiment" in df.columns:
    mask &= df["sentiment"].isin(selected_sentiments)
if selected_categories and "category" in df.columns:
    mask &= df["category"].isin(selected_categories)
if selected_subcategories and "subcategory" in df.columns:
    mask &= df["subcategory"].isin(selected_subcategories)
if selected_products and "product_mentioned" in df.columns:
    mask &= df["product_mentioned"].isin(selected_products)
if selected_agents and "agent_phone" in df.columns:
    mask &= df["agent_phone"].isin(selected_agents)
if selected_customers and "customer_phone" in df.columns:
    mask &= df["customer_phone"].isin(selected_customers)

fdf = df[mask].copy()

if fdf.empty:
    st.warning("No calls match the selected filters.")
    st.stop()


# ──────────────────────────────────────────────
# KPI Row
# ──────────────────────────────────────────────
total_calls = len(fdf)
pos_count = len(fdf[fdf["sentiment"] == "positive"]) if "sentiment" in fdf.columns else 0
neg_count = len(fdf[fdf["sentiment"] == "negative"]) if "sentiment" in fdf.columns else 0
neu_count = len(fdf[fdf["sentiment"] == "neutral"]) if "sentiment" in fdf.columns else 0

neg_pct = (neg_count / total_calls * 100) if total_calls > 0 else 0
pos_neu_count = pos_count + neu_count
pos_neu_pct = (pos_neu_count / total_calls * 100) if total_calls > 0 else 0

resolution_rate = (fdf["resolution_given"].sum() / total_calls * 100) if "resolution_given" in fdf.columns and total_calls > 0 else 0

satisfied_calls = fdf[fdf["customer_satisfied"] == True] if "customer_satisfied" in fdf.columns else pd.DataFrame()
satisfaction_pool = fdf[fdf["customer_satisfied"].notna()] if "customer_satisfied" in fdf.columns else pd.DataFrame()
satisfaction_rate = (len(satisfied_calls) / len(satisfaction_pool) * 100) if len(satisfaction_pool) > 0 else 0

avg_duration = fdf["duration"].mean() if "duration" in fdf.columns else 0

c1, c2, c3, c4, c5, c6, c7 = st.columns(7)
with c1: kpi_card("Total Calls", f"{total_calls:,}")
with c2: kpi_card("Positive", f"{pos_count:,}", "green")
with c3: kpi_card("Negative", f"{neg_count:,} ({neg_pct:.0f}%)", "red")
with c4: kpi_card("Pos+Neu", f"{pos_neu_count:,} ({pos_neu_pct:.0f}%)", "amber")
with c5: kpi_card("Resolution Rate", f"{resolution_rate:.0f}%", "green")
with c6: kpi_card("Satisfaction", f"{satisfaction_rate:.0f}%", "purple")
with c7: kpi_card("Avg Duration", f"{avg_duration:.0f}s")

st.markdown("")

# ──────────────────────────────────────────────
# Tab Layout
# ──────────────────────────────────────────────
tab1, tab2, tab3, tab4, tab5 = st.tabs(["📊 Overview", "👤 Agent Performance", "📂 Categories", "📋 Call Log", "📅 Daily Breakdown"])

# ══════════════════════════════════════════════
# TAB 1: Overview
# ══════════════════════════════════════════════
with tab1:
    col_left, col_right = st.columns(2)

    with col_left:
        st.markdown('<div class="section-header">Sentiment Distribution</div>', unsafe_allow_html=True)
        if "sentiment" in fdf.columns:
            sent_data = fdf["sentiment"].value_counts().reset_index()
            sent_data.columns = ["Sentiment", "Count"]

            color_map = {"positive": "#38ef7d", "negative": "#f45c43", "neutral": "#ffd200"}

            chart = alt.Chart(sent_data).mark_arc(innerRadius=60, outerRadius=120, stroke="#0a0a0a", strokeWidth=2).encode(
                theta=alt.Theta("Count:Q"),
                color=alt.Color("Sentiment:N", scale=alt.Scale(
                    domain=list(color_map.keys()),
                    range=list(color_map.values())
                ), legend=alt.Legend(orient="bottom")),
                tooltip=["Sentiment", "Count"]
            ).properties(height=300)

            st.altair_chart(chart, use_container_width=True)

    with col_right:
        st.markdown('<div class="section-header">Category Breakdown</div>', unsafe_allow_html=True)
        if "category" in fdf.columns:
            cat_data = fdf["category"].value_counts().reset_index()
            cat_data.columns = ["Category", "Count"]

            cat_labels = {
                "Order Related Help": "🛒 Order Related",
                "Warranty": "🛡️ Warranty",
                "Shipment": "📦 Shipment",
                "Others": "📋 Others",
                "Short Calls": "⏱️ Short Calls",
                "Product Quality Issue": "⚠️ Quality Issue",
                "Cancellation Request": "🚫 Cancellation",
                "Payment Issues": "💳 Payment Issues",
                "Item Missing": "❓ Item Missing",
                "Delayed Delivery": "⏳ Delayed Delivery"
            }
            cat_data["Label"] = cat_data["Category"].map(cat_labels).fillna(cat_data["Category"])

            chart = alt.Chart(cat_data).mark_bar(cornerRadiusTopLeft=8, cornerRadiusTopRight=8).encode(
                x=alt.X("Label:N", sort="-y", title="", axis=alt.Axis(labelAngle=-30, labelOverlap=False)),
                y=alt.Y("Count:Q", title="Number of Calls"),
                color=alt.Color("Category:N", legend=None),
                tooltip=["Label", "Count"]
            ).properties(height=300)

            st.altair_chart(chart, use_container_width=True)

    # Subcategory breakdown
    st.markdown('<div class="section-header">Subcategory Details</div>', unsafe_allow_html=True)
    if "subcategory" in fdf.columns:
        sub_data = fdf.groupby("subcategory").size().reset_index(name="Count").sort_values("Count", ascending=False)
        sub_data["Percentage"] = (sub_data["Count"] / sub_data["Count"].sum() * 100).round(1).astype(str) + "%"
        sub_data.columns = ["Subcategory", "Count", "Percentage"]
        st.dataframe(sub_data, use_container_width=True, hide_index=True)

    # Daily sentiment trend
    st.markdown('<div class="section-header">Daily Sentiment Trend</div>', unsafe_allow_html=True)
    if "date_str" in fdf.columns and "sentiment" in fdf.columns:
        trend_data = fdf.groupby(["date_str", "sentiment"]).size().reset_index(name="Count")

        chart = alt.Chart(trend_data).mark_line(point=True, strokeWidth=2.5).encode(
            x=alt.X("date_str:N", title="Date", axis=alt.Axis(labelAngle=-45)),
            y=alt.Y("Count:Q", title="Calls"),
            color=alt.Color("sentiment:N", scale=alt.Scale(
                domain=["positive", "negative", "neutral"],
                range=["#38ef7d", "#f45c43", "#ffd200"]
            )),
            tooltip=["date_str", "sentiment", "Count"]
        ).properties(height=300)

        st.altair_chart(chart, use_container_width=True)

# ══════════════════════════════════════════════
# TAB 2: Agent Performance
# ══════════════════════════════════════════════
with tab2:
    st.markdown('<div class="section-header">Agent Performance Summary</div>', unsafe_allow_html=True)

    AGENT_NAMES = {
        "7065106155": "Mayank Yadav",
        "9289933804": "Ajay Rao",
        "8510084015": "Aditya Sah",
        "9870380739": "Rohit Kumar",
        "8585943417": "Aryan Rai"
    }

    if "agent_phone" in fdf.columns:
        def map_agent(agent_val):
            agent_str = str(agent_val)
            clean_phone = agent_str[-10:] if len(agent_str) >= 10 else agent_str
            name = AGENT_NAMES.get(clean_phone)
            if name:
                return f"{name} ({clean_phone})"
            return clean_phone
            
        fdf["agent_display"] = fdf["agent_phone"].apply(map_agent)
        
        agent_stats = []
        for agent in fdf["agent_display"].unique():
            adf = fdf[fdf["agent_display"] == agent]
            total = len(adf)

            pos = len(adf[adf["sentiment"] == "positive"]) if "sentiment" in adf.columns else 0
            neg = len(adf[adf["sentiment"] == "negative"]) if "sentiment" in adf.columns else 0
            sentiment_score = (pos / total * 100) if total > 0 else 0

            res_given = adf["resolution_given"].sum() if "resolution_given" in adf.columns else 0
            res_rate = (res_given / total * 100) if total > 0 else 0

            sat_pool = adf[adf["customer_satisfied"].notna()] if "customer_satisfied" in adf.columns else pd.DataFrame()
            sat_count = len(adf[adf["customer_satisfied"] == True]) if "customer_satisfied" in adf.columns else 0
            sat_rate = (sat_count / len(sat_pool) * 100) if len(sat_pool) > 0 else 0

            good_q = len(adf[adf["call_quality"] == "good"]) if "call_quality" in adf.columns else 0
            quality_score = (good_q / total * 100) if total > 0 else 0

            avg_dur = adf["duration"].mean() if "duration" in adf.columns else 0

            agent_stats.append({
                "Agent": agent,
                "Total Calls": total,
                "Positive %": f"{sentiment_score:.0f}%",
                "Negative": neg,
                "Resolution Rate": f"{res_rate:.0f}%",
                "Satisfaction": f"{sat_rate:.0f}%",
                "Quality Score": f"{quality_score:.0f}%",
                "Avg Duration": f"{avg_dur:.0f}s",
            })

        agent_df = pd.DataFrame(agent_stats).sort_values("Total Calls", ascending=False)
        st.dataframe(agent_df, use_container_width=True, hide_index=True)

        # Agent sentiment comparison chart
        st.markdown('<div class="section-header">Agent Sentiment Comparison</div>', unsafe_allow_html=True)
        agent_sent = fdf.groupby(["agent_display", "sentiment"]).size().reset_index(name="Count")

        chart = alt.Chart(agent_sent).mark_bar(cornerRadiusTopLeft=4, cornerRadiusTopRight=4).encode(
            x=alt.X("agent_display:N", title="Agent", axis=alt.Axis(labelAngle=-45, labelOverlap=False)),
            y=alt.Y("Count:Q", title="Calls", stack="normalize"),
            color=alt.Color("sentiment:N", scale=alt.Scale(
                domain=["positive", "negative", "neutral"],
                range=["#38ef7d", "#f45c43", "#ffd200"]
            )),
            tooltip=["agent_display", "sentiment", "Count"]
        ).properties(height=350)

        st.altair_chart(chart, use_container_width=True)

# ══════════════════════════════════════════════
# TAB 3: Categories
# ══════════════════════════════════════════════
with tab3:
    cat_col1, cat_col2 = st.columns(2)

    with cat_col1:
        st.markdown('<div class="section-header">Resolution by Category</div>', unsafe_allow_html=True)
        if "category" in fdf.columns and "resolution_given" in fdf.columns:
            res_data = fdf.groupby("category").agg(
                total=("resolution_given", "count"),
                resolved=("resolution_given", "sum")
            ).reset_index()
            res_data["Resolution %"] = (pd.to_numeric(res_data["resolved"], errors="coerce") / pd.to_numeric(res_data["total"], errors="coerce") * 100).round(0)
            res_data.columns = ["Category", "Total", "Resolved", "Resolution %"]
            st.dataframe(res_data, use_container_width=True, hide_index=True)

    with cat_col2:
        st.markdown('<div class="section-header">Satisfaction by Category</div>', unsafe_allow_html=True)
        if "category" in fdf.columns and "customer_satisfied" in fdf.columns:
            sat_data = fdf[fdf["customer_satisfied"].notna()].groupby("category").agg(
                total=("customer_satisfied", "count"),
                satisfied=("customer_satisfied", "sum")
            ).reset_index()
            sat_data["Satisfaction %"] = (pd.to_numeric(sat_data["satisfied"], errors="coerce") / pd.to_numeric(sat_data["total"], errors="coerce") * 100).round(0)
            sat_data.columns = ["Category", "Total (with data)", "Satisfied", "Satisfaction %"]
            st.dataframe(sat_data, use_container_width=True, hide_index=True)

    # Category × Sentiment heatmap
    st.markdown('<div class="section-header">Category × Sentiment Heatmap</div>', unsafe_allow_html=True)
    if "category" in fdf.columns and "sentiment" in fdf.columns:
        heat_data = fdf.groupby(["category", "sentiment"]).size().reset_index(name="Count")

        chart = alt.Chart(heat_data).mark_rect(cornerRadius=4).encode(
            x=alt.X("sentiment:N", title="Sentiment"),
            y=alt.Y("category:N", title="Category"),
            color=alt.Color("Count:Q", scale=alt.Scale(scheme="viridis"), title="Calls"),
            tooltip=["category", "sentiment", "Count"]
        ).properties(height=250)

        text = chart.mark_text(fontSize=14, fontWeight="bold").encode(
            text="Count:Q",
            color=alt.condition(alt.datum.Count > heat_data["Count"].median(), alt.value("black"), alt.value("white"))
        )

        st.altair_chart(chart + text, use_container_width=True)

    # Calls by Subcategory
    st.markdown('<div class="section-header">Calls by Subcategory</div>', unsafe_allow_html=True)
    if "subcategory" in fdf.columns:
        subcat_data = fdf.groupby("subcategory").size().reset_index(name="Count").sort_values("Count", ascending=False)
        subcat_data.columns = ["Subcategory", "Count"]
        st.dataframe(subcat_data, use_container_width=True, hide_index=True)

    # Products mentioned
    st.markdown('<div class="section-header">Products Mentioned</div>', unsafe_allow_html=True)
    if "product_mentioned" in fdf.columns:
        products = fdf[fdf["product_mentioned"].notna() & (fdf["product_mentioned"] != "")]["product_mentioned"]
        if not products.empty:
            prod_counts = products.value_counts().reset_index()
            prod_counts.columns = ["Product", "Mentions"]
            st.dataframe(prod_counts, use_container_width=True, hide_index=True)
        else:
            st.info("No products specifically mentioned in analyzed calls.")

# ══════════════════════════════════════════════
# TAB 4: Call Log
# ══════════════════════════════════════════════
with tab4:
    st.markdown('<div class="section-header">Detailed Call Log</div>', unsafe_allow_html=True)

    # Display columns
    display_cols = []
    col_map = {
        "date_str": "Date",
        "customer_phone": "Customer",
        "agent_phone": "Agent",
        "duration": "Duration (s)",
        "sentiment": "Sentiment",
        "category": "Category",
        "subcategory": "Subcategory",
        "product_mentioned": "Products Mentioned",
        "resolution_given": "Resolution",
        "customer_satisfied": "Satisfied",
        "call_quality": "Quality",
        "brief_summary": "Summary",
    }

    for col, label in col_map.items():
        if col in fdf.columns:
            display_cols.append(col)

    if display_cols:
        display_df = fdf[display_cols].copy()

        # Add Track # column — the 1-based index of this recording within its date
        # This matches the track number shown in the Audio Player's "Jump to track" input
        if "filename" in fdf.columns and "date_str" in fdf.columns:
            track_numbers = []
            # Build per-date sorted filename lists (same order as audio player)
            date_file_order = {}
            for _, row in fdf.iterrows():
                d = row["date_str"]
                if d not in date_file_order:
                    # Get actual mp3 files from the folder (just like audio player)
                    d_info = next((ld for ld in local_dates if ld["date"] == d), None)
                    if d_info:
                        date_files = get_mp3_files(d_info["path"])
                    else:
                        date_files = sorted(fdf[fdf["date_str"] == d]["filename"].unique().tolist())
                    date_file_order[d] = date_files
            for _, row in fdf.iterrows():
                d = row["date_str"]
                fname = row["filename"]
                file_list = date_file_order.get(d, [])
                if fname in file_list:
                    track_numbers.append(file_list.index(fname) + 1)
                else:
                    track_numbers.append("—")
            display_df.insert(0, "Track #", track_numbers)

        display_df = display_df.rename(columns=col_map)
        display_df = display_df.sort_values("Date", ascending=False) if "Date" in display_df.columns else display_df

        # Sentiment emoji
        if "Sentiment" in display_df.columns:
            emoji_map = {"positive": "😊 Positive", "negative": "😠 Negative", "neutral": "😐 Neutral"}
            display_df["Sentiment"] = display_df["Sentiment"].map(emoji_map).fillna(display_df["Sentiment"])

        # Resolution emoji
        if "Resolution" in display_df.columns:
            display_df["Resolution"] = display_df["Resolution"].map({True: "✅ Yes", False: "❌ No"}).fillna("—")

        # Satisfaction emoji
        if "Satisfied" in display_df.columns:
            display_df["Satisfied"] = display_df["Satisfied"].map({True: "😊 Yes", False: "😞 No"}).fillna("—")

        st.dataframe(display_df, use_container_width=True, hide_index=True, height=600)
        st.caption(f"Showing {len(display_df)} calls")

        if "Track #" in display_df.columns:
            st.info("💡 **Tip:** Use the **Track #** to find a specific call in the Audio Player — select the same date, then use **Jump to track** to go directly to that recording.")
    else:
        st.info("No data to display.")

# ══════════════════════════════════════════════
# TAB 5: Daily Breakdown
# ══════════════════════════════════════════════
with tab5:
    st.markdown('<div class="section-header">Per-Day Summary</div>', unsafe_allow_html=True)

    if "date_str" in fdf.columns:
        daily_stats = []
        for date in sorted(fdf["date_str"].unique()):
            ddf = fdf[fdf["date_str"] == date]
            total = len(ddf)
            pos = len(ddf[ddf["sentiment"] == "positive"]) if "sentiment" in ddf.columns else 0
            neg = len(ddf[ddf["sentiment"] == "negative"]) if "sentiment" in ddf.columns else 0
            neu = total - pos - neg

            res = ddf["resolution_given"].sum() if "resolution_given" in ddf.columns else 0
            res_pct = (res / total * 100) if total > 0 else 0

            sat_pool = ddf[ddf["customer_satisfied"].notna()] if "customer_satisfied" in ddf.columns else pd.DataFrame()
            sat = len(ddf[ddf["customer_satisfied"] == True]) if "customer_satisfied" in ddf.columns else 0
            sat_pct = (sat / len(sat_pool) * 100) if len(sat_pool) > 0 else 0

            daily_stats.append({
                "Date": date,
                "Total": total,
                "😊 Positive": pos,
                "😠 Negative": neg,
                "😐 Neutral": neu,
                "Resolution %": f"{res_pct:.0f}%",
                "Satisfaction %": f"{sat_pct:.0f}%",
            })

        daily_df = pd.DataFrame(daily_stats)
        st.dataframe(daily_df, use_container_width=True, hide_index=True)

        # Daily volume chart
        st.markdown('<div class="section-header">Daily Call Volume</div>', unsafe_allow_html=True)
        vol_data = fdf.groupby("date_str").size().reset_index(name="Calls")

        chart = alt.Chart(vol_data).mark_bar(
            cornerRadiusTopLeft=6, cornerRadiusTopRight=6,
            color=alt.Gradient(gradient='linear', stops=[
                alt.GradientStop(color='#667eea', offset=0),
                alt.GradientStop(color='#764ba2', offset=1)
            ], x1=0, x2=0, y1=1, y2=0)
        ).encode(
            x=alt.X("date_str:N", title="Date", axis=alt.Axis(labelAngle=-45)),
            y=alt.Y("Calls:Q", title="Number of Calls"),
            tooltip=["date_str", "Calls"]
        ).properties(height=300)

        st.altair_chart(chart, use_container_width=True)
