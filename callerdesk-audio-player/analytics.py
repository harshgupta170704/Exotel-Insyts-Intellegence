"""
Call Intelligence Analytics Dashboard — CallerDesk

Comprehensive analytics for CallerDesk call recordings.
Mirrors the Exotel Call Intelligence Dashboard exactly:
  - Sentiment analysis (positive/negative/neutral)
  - Category & subcategory classification
  - Resolution & satisfaction metrics
  - Call quality tracking
  - Agent performance
  - Products mentioned

Tabs: Overview | Agent Performance | Categories | Call Log | Daily Breakdown
"""

import os
import json
import sys
import os
sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))
from db_manager import fetch_raw_metadata_from_postgres, get_raw_exotel_data
import streamlit as st
import pandas as pd
import altair as alt
import boto3
import base64
import time
from datetime import datetime, timedelta

from call_analyzer import (
    analyze_day, save_daily_analytics, upload_daily_analytics_to_s3,
    download_daily_analytics_from_s3, load_daily_analytics,
)
from data_loader import (
    scan_local_dates, load_all_analytics, get_audio_files, load_metadata,
    load_analytics_for_date, build_meta_lookup, scan_s3_dates
)

# ──────────────────────────────────────────────
# Styling (matches Exotel exactly)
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
    exotel_prefix = aws_secrets.get("exotel_s3_prefix", "exotel-processed/")
    callerdesk_prefix = aws_secrets.get("callerdesk_s3_prefix", "CallerDesk/")
    s3_prefix = callerdesk_prefix
    base_prefix = s3_prefix if s3_prefix.endswith('/') else f"{s3_prefix}/"
except KeyError as e:
    st.error(f"Missing AWS config in secrets.toml: {e}")
    st.stop()

access_key = aws_secrets.get("access_key_id")
secret_key = aws_secrets.get("secret_access_key")
region = aws_secrets.get("region")

deepseek_api_key = st.secrets.get("deepseek_api_key")

LOCAL_CACHE_DIR = os.environ.get("RECORDING_CACHE_DIR", os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "cache")))

@st.cache_resource
def get_s3_client():
    if access_key and secret_key and region:
        return boto3.client(
            's3',
            aws_access_key_id=access_key,
            aws_secret_access_key=secret_key,
            region_name=region
        )
    else:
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
    st.title("📞 CallerDesk Call Analytics Dashboard")
    st.markdown("View CallerDesk call records to analyze call volume and distributions.")

    st.sidebar.header("Data Fetching")
    st.sidebar.write("Select a date range to view raw call data.")

    import datetime as dt

    today = dt.date.today()
    start_date = st.sidebar.date_input("Start Date", value=today - dt.timedelta(days=7))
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

    # Load metadata from Postgres
    raw_calls = []
    success, records = fetch_raw_metadata_from_postgres(start_str, end_str)
    if success and records:
        raw_calls = records

    if not raw_calls:
        st.warning(f"No data found in database for {start_str} to {end_str}.")
        st.stop()

    df_raw = pd.DataFrame(raw_calls)

    # Exotel has DateCreated, CallerDesk has CreatedAt
    if "CreatedAt" not in df_raw.columns and "DateCreated" in df_raw.columns:
        df_raw["CreatedAt"] = df_raw["DateCreated"]

    if "CreatedAt" in df_raw.columns:
        df_raw["CreatedAt"] = pd.to_datetime(df_raw["CreatedAt"], errors='coerce')
        
    if "Duration" in df_raw.columns:
        df_raw["Duration"] = pd.to_numeric(df_raw["Duration"], errors='coerce').fillna(0)

    # KPIs
    total_raw = len(df_raw)
    picked = (df_raw["Status"].str.upper().isin(["ANSWER", "COMPLETED"])).sum() if "Status" in df_raw.columns else 0
    missed = total_raw - picked
    pick_pct = (picked / total_raw * 100) if total_raw > 0 else 0
    avg_dur = df_raw.loc[df_raw["Duration"] > 0, "Duration"].mean() if "Duration" in df_raw.columns else 0
    if pd.isna(avg_dur):
        avg_dur = 0

    c1, c2, c3, c4, c5 = st.columns(5)
    c1.metric("Total Calls", f"{total_raw:,}")
    c2.metric("Picked", f"{picked:,}")
    c3.metric("Missed", f"{missed:,}")
    c4.metric("% Answered", f"{pick_pct:.1f}%")
    c5.metric("Avg Duration", f"{avg_dur:.1f}s")

    st.divider()

    col_chart, col_repeat = st.columns([6, 4])
    
    with col_chart:
        st.subheader("📈 Calls Per Day")
        if "CreatedAt" in df_raw.columns:
            daily_counts = df_raw.groupby(df_raw["CreatedAt"].dt.date).size().reset_index(name="Calls")
            daily_counts.columns = ["Date", "Calls"]
            
            daily_counts["Date"] = daily_counts["Date"].astype(str)
            
            chart = alt.Chart(daily_counts).mark_bar(
                cornerRadiusTopLeft=6, 
                cornerRadiusTopRight=6,
                color=alt.Gradient(
                    gradient='linear',
                    stops=[
                        alt.GradientStop(color='#667eea', offset=0),
                        alt.GradientStop(color='#764ba2', offset=1)
                    ],
                    x1=0, x2=0, y1=1, y2=0
                )
            ).encode(
                x=alt.X("Date:N", title="Date", axis=alt.Axis(labelAngle=-45)),
                y=alt.Y("Calls:Q", title="Number of Calls"),
                tooltip=["Date", "Calls"]
            ).properties(height=350)
            st.altair_chart(chart, use_container_width=True)
        else:
            st.info("Date information not available.")

    with col_repeat:
        st.subheader("🔄 Repeated Callers")
        if "From" in df_raw.columns:
            valid_calls = df_raw[df_raw["From"].notna() & (df_raw["From"] != "") & (df_raw["From"].astype(str).str.lower() != "unknown")]
            caller_counts = valid_calls["From"].value_counts().reset_index()
            caller_counts.columns = ["Phone Number", "Total Calls"]
            
            if "Status" in valid_calls.columns:
                picked_mask = valid_calls["Status"].astype(str).str.upper().isin(["ANSWER", "COMPLETED"])
                picked_counts = valid_calls[picked_mask].groupby("From").size().reset_index(name="Picked")
                caller_counts = caller_counts.merge(picked_counts, left_on="Phone Number", right_on="From", how="left").drop(columns=["From"], errors='ignore')
                caller_counts["Picked"] = caller_counts["Picked"].fillna(0)
                caller_counts["% Answered"] = (caller_counts["Picked"] / caller_counts["Total Calls"] * 100).round(1).astype(str) + "%"
                caller_counts = caller_counts.drop(columns=["Picked"])
                
            repeated_callers = caller_counts[caller_counts["Total Calls"] > 1].head(100)
            
            if not repeated_callers.empty:
                st.dataframe(repeated_callers, use_container_width=True, hide_index=True, height=350)
            else:
                st.info("No repeated callers found in this date range.")
        else:
            st.info("Caller information not available.")

    st.divider()
    st.subheader("📋 Raw Call Logs")

    display_cols = [c for c in ["CreatedAt", "From", "To", "Duration", "Status"] if c in df_raw.columns]
    st.dataframe(df_raw[display_cols].sort_values("CreatedAt", ascending=False) if display_cols else df_raw, use_container_width=True, hide_index=True)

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

@st.cache_data(ttl=300, show_spinner=False)
def get_s3_dates():
    try:
        return scan_s3_dates(s3, bucket_name, exotel_prefix, callerdesk_prefix)
    except Exception:
        return []

# Scan local and remote dates
local_dates = scan_local_dates(LOCAL_CACHE_DIR)
s3_dates = get_s3_dates()
date_strings = sorted(list(set([d["date"] for d in local_dates] + s3_dates)))

if not date_strings:
    st.warning("No data found in local cache or S3. Download recordings first using the Audio Player or Pipeline page.")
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
        st.sidebar.caption(f"{icon} {d_info['date']} — {d_info['audio_count']} calls, {d_info['transcript_count']} transcripts, {d_info['analysis_count']} analyzed")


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
            audio_files = get_audio_files(batch_folder)
            metadata = load_metadata(batch_folder)

            progress_bar = st.sidebar.progress(0, text="Analyzing...")
            status_text = st.sidebar.empty()

            def progress_cb(current, total, name):
                progress_bar.progress(current / total, text=f"Analyzing {current}/{total}...")

            analytics_list, stats = analyze_day(
                batch_folder, audio_files, metadata,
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
        s3_client=s3, bucket=bucket_name, 
        exotel_prefix=exotel_prefix, callerdesk_prefix=callerdesk_prefix
    )

with st.spinner("Loading analytics data..."):
    df = get_analytics_df(tuple(filtered_dates))

    if not df.empty:
        # Clean up "Others" category when it's actually just a blank/short call
        if "category" in df.columns and "brief_summary" in df.columns:
            short_mask = (df["category"] == "Others") & (
                df["brief_summary"].astype(str).str.contains(r'short|empty|unintelligible|voicemail', case=False, na=False)
            )
            df.loc[short_mask, "category"] = "Voicemail / Short Call"

        # Prevent pandas from silently dropping rows with NaN in the sidebar filters
        for col in ["sentiment", "category", "product_mentioned", "agent_phone", "customer_phone"]:
            if col in df.columns:
                df[col] = df[col].fillna("Unknown")
        if "subcategory" in df.columns:
            # Map null subcategories to their parent category name instead of "Not Applicable" for better UI
            df["subcategory"] = df["subcategory"].fillna(df["category"])

        if "sentiment" in df.columns:
            df["sentiment"] = df["sentiment"].astype(str).str.lower()

        # Normalize product mentions
        if "product_mentioned" in df.columns:
            def normalize_product(p):
                if pd.isna(p) or not isinstance(p, str): return "No Product Mentioned"
                p_lower = p.lower()
                if "none" in p_lower or "not mentioned" in p_lower or "n/a" in p_lower or "no product" in p_lower or "cant classify" in p_lower or p.strip() == "-": return "No Product Mentioned"
                if p.strip() == "": return "No Product Mentioned"
                
                # Map to the 11 allowed categories
                if any(x in p_lower for x in ['razor', 'shav', 'cartridge', 'blade', 'alum']): return "Shaving Products"
                if any(x in p_lower for x in ['beard']): return "Beard Care"
                if any(x in p_lower for x in ['trimmer', 'clipp', 'grooming device']): return "Trimmers & Grooming Devices"
                if any(x in p_lower for x in ['face', 'charcoal', 'coffee', 'acne', 'scrub', 'mask', 'moisturizer', 'sunscreen', 'serum', 'lip']): return "Face Care / Skincare"
                if any(x in p_lower for x in ['bath', 'soap', 'body wash', 'body lotion', 'deodorant', 'roll-on', 'talc', 'wipe']): return "Bath & Body"
                if any(x in p_lower for x in ['perfume', 'fragrance', 'edp', 'venice', 'mexico', 'valencia', 'kyoto', 'gotham', 'sicily', 'monaco']): return "Fragrances"
                if any(x in p_lower for x in ['hair wax', 'hair clay', 'hair styling', 'hair serum', 'hair shampoo', 'hair conditioner']): return "Hair Care"
                if any(x in p_lower for x in ['wax strip', 'hair removal']): return "Hair Removal"
                if any(x in p_lower for x in ['kit', 'gift set', 'hamp']): return "Grooming Kits & Gift Sets"
                if any(x in p_lower for x in ['combo']): return "Men's Grooming Combos"
                if any(x in p_lower for x in ['women']): return "Women's Products"
                
                return p.replace('_', ' ').title()
            df["product_mentioned"] = df["product_mentioned"].apply(normalize_product)
            
        def infer_product_category(p):
            p_lower = str(p).lower()
            if "no product mentioned" in p_lower or p == "cant classify": return "No Product Mentioned"
            return normalize_product(p)
            if "shav" in p_lower or "razor" in p_lower or "blade" in p_lower or "alum" in p_lower or "foam" in p_lower or "gel" in p_lower: return "Shaving Products"
            if "beard" in p_lower: return "Beard Care"
            if "trimmer" in p_lower or "grooming device" in p_lower or "clipp" in p_lower or "bft" in p_lower: return "Trimmers & Grooming Devices"
            if "face" in p_lower or "skin" in p_lower or "mask" in p_lower or "serum" in p_lower or "lip" in p_lower or "moisturizer" in p_lower or "sunscreen" in p_lower or "acne" in p_lower: return "Face Care / Skincare"
            if "bath" in p_lower or "body" in p_lower or "soap" in p_lower or "lotion" in p_lower or "deodorant" in p_lower or "roll-on" in p_lower or "talc" in p_lower or "wipes" in p_lower: return "Bath & Body"
            if "perfume" in p_lower or "fragrance" in p_lower or "edp" in p_lower or "venice" in p_lower or "mexico" in p_lower or "valencia" in p_lower or "kyoto" in p_lower or "gotham" in p_lower or "sicily" in p_lower or "monaco" in p_lower or "cologne" in p_lower: return "Fragrances"
            if "hair" in p_lower and "remov" not in p_lower and "strip" not in p_lower: return "Hair Care"
            if "wax strip" in p_lower or "hair remov" in p_lower: return "Hair Removal"
            if "kit" in p_lower or "gift" in p_lower or "hamper" in p_lower: return "Grooming Kits & Gift Sets"
            if "combo" in p_lower: return "Men's Grooming Combos"
            if "women" in p_lower: return "Women's Products"
            if "charcoal" in p_lower or "coffee" in p_lower: return "Face Care / Skincare" 
            return "Others"

        if "product_category" in df.columns:
            def normalize_product_cat(row):
                c = row.get("product_category", "")
                p = row.get("product_mentioned", "")
                if pd.isna(c) or c == "" or c == "Unknown Category" or str(c).lower() == "cant classify":
                    return infer_product_category(p)
                # Ensure no "Others" bypass
                if str(c).strip().lower() in ["other", "others", "none", "unknown"]:
                    return infer_product_category(p)
                return str(c).replace('_', ' ').title()
            df["product_category"] = df.apply(normalize_product_cat, axis=1)
        else:
            if "product_mentioned" in df.columns:
                df["product_category"] = df["product_mentioned"].apply(infer_product_category)
            else:
                df["product_category"] = "Unknown Category"

        # Fix PyArrow ArrowTypeError for mixed type boolean columns
        for col in ["Satisfied", "IsActionable"]:
            if col in df.columns:
                df[col] = df[col].astype(str)

if df.empty:
    st.info("No analyzed calls found for the selected date range. Use the sidebar to process transcripts first.")
    st.markdown("""
    ### Getting Started
    1. **Fetch calls** — Use the CallerDesk Pipeline page to download call recordings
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
# KPI Row (matches Exotel exactly: 7 cards)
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
# Tab Layout (matches Exotel exactly)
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
                "Delayed Delivery": "⏳ Delayed Delivery",
                "Complaint": "😤 Complaint",
                "Support": "🛠️ Support",
                "Sales": "💰 Sales",
                "Returns & Refunds": "↩️ Returns",
                "Technical Support": "🔧 Technical",
                "General Inquiry": "❓ General",
                "Feedback": "💬 Feedback",
                "Wrong Product Received": "🔄 Wrong Product",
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

    # Product Mentions Breakdown
    st.markdown('<div class="section-header">Product Mentions (Semantic Mapping)</div>', unsafe_allow_html=True)
    if "product_mentioned" in fdf.columns:
        prod_data = fdf[fdf["product_mentioned"] != "No Product Mentioned"].groupby(["product_category", "product_mentioned"]).size().reset_index(name="Count").sort_values(["product_category", "Count"], ascending=[True, False])
        if not prod_data.empty:
            prod_data["Percentage"] = (prod_data["Count"] / prod_data["Count"].sum() * 100).round(1).astype(str) + "%"
            prod_data.columns = ["Product Category", "Product Mentioned", "Count", "Percentage"]
            st.dataframe(prod_data, use_container_width=True, hide_index=True)
        else:
            st.info("No specific products were identified in these calls.")

    # Calls Per Day
    st.markdown('<div class="section-header">Calls Per Day</div>', unsafe_allow_html=True)
    if "date_str" in fdf.columns:
        daily_calls = fdf.groupby("date_str").size().reset_index(name="Count")
        chart_daily = alt.Chart(daily_calls).mark_bar(color="#647eea", cornerRadiusTopLeft=4, cornerRadiusTopRight=4).encode(
            x=alt.X("date_str:N", title="Date", axis=alt.Axis(labelAngle=-45)),
            y=alt.Y("Count:Q", title="Number of Calls"),
            tooltip=["date_str", "Count"]
        ).properties(height=300)
        st.altair_chart(chart_daily, use_container_width=True)

    # Repeated Callers
    st.markdown('<div class="section-header">Repeated Callers (Top 10)</div>', unsafe_allow_html=True)
    if "customer_phone" in fdf.columns:
        # Count how many times each customer phone called
        top_callers = fdf.groupby("customer_phone").size().reset_index(name="Total Calls")
        top_callers = top_callers.sort_values("Total Calls", ascending=False).head(10)
        
        # Only show if there is actually data
        if not top_callers.empty and top_callers["Total Calls"].max() > 0:
            chart_callers = alt.Chart(top_callers).mark_bar(color="#f45c43", cornerRadiusTopRight=4, cornerRadiusBottomRight=4).encode(
                x=alt.X("Total Calls:Q", title="Total Calls"),
                y=alt.Y("customer_phone:N", sort="-x", title="Customer Phone"),
                tooltip=["customer_phone", "Total Calls"]
            ).properties(height=300)
            st.altair_chart(chart_callers, use_container_width=True)
        else:
            st.info("No customer phone data available to display repeated callers.")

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

    # Agent phone → name mapping (add your CallerDesk agent names here)
    AGENT_NAMES = {
        # "9876543210": "Agent Name",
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
                satisfied=("customer_satisfied", lambda x: int(x.sum()))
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
        products_data = fdf[fdf["product_mentioned"].notna() & (fdf["product_mentioned"] != "")]["product_mentioned"]
        if not products_data.empty:
            prod_counts = products_data.value_counts().reset_index()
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

        # Add Track # column
        if "filename" in fdf.columns and "date_str" in fdf.columns:
            track_numbers = []
            date_file_order = {}
            for _, row in fdf.iterrows():
                d = row["date_str"]
                if d not in date_file_order:
                    d_info = next((ld for ld in local_dates if ld["date"] == d), None)
                    if d_info:
                        date_files = get_audio_files(d_info["path"])
                    else:
                        date_files = sorted(fdf[fdf["date_str"] == d]["filename"].unique().tolist())
                    date_file_order[d] = date_files
            for _, row in fdf.iterrows():
                d = row["date_str"]
                fname = row["filename"]
                file_list = date_file_order.get(d, [])
                if fname in file_list:
                    track_numbers.append(str(file_list.index(fname) + 1))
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
