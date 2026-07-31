import streamlit as st
import pandas as pd
import json
import datetime
import altair as alt

# --- Page Configuration ---
st.set_page_config(page_title="Exotel Call Analytics", page_icon="📞", layout="wide")

# --- Custom CSS for aesthetic improvements ---
st.markdown("""
<style>
    .metric-card {
        background-color: #1E1E1E;
        padding: 20px;
        border-radius: 10px;
        box-shadow: 0 4px 6px rgba(0,0,0,0.1);
        text-align: center;
        margin-bottom: 20px;
    }
    .metric-value {
        font-size: 2.5rem;
        font-weight: bold;
        color: #4CAF50;
    }
    .metric-label {
        font-size: 1rem;
        color: #A0A0A0;
    }
</style>
""", unsafe_allow_html=True)

st.title("📞 Exotel Call Analytics Dashboard")
st.markdown("Upload your Exotel JSON call logs to gain insights into call volumes, durations, missed calls, and caller behavior.")

# --- Sidebar Controls ---
st.sidebar.header("Configuration & Filters")

uploaded_file = st.sidebar.file_uploader("Upload Exotel JSON file", type=['json'])

exotel_prefix = st.sidebar.text_input("Exotel Number Prefix (To)", value="8069", help="Filter calls where the 'To' number starts with this prefix.")

# --- Helper Functions ---
def categorize_time(hour):
    if 0 <= hour < 10:
        return "12 AM to 10 AM"
    elif 10 <= hour < 19:
        return "10 AM to 7 PM"
    else:
        return "7 PM to 12 AM"

@st.cache_data
def load_and_process_data(file_content):
    try:
        data = json.loads(file_content)
        if isinstance(data, dict) and "Calls" in data:
            df = pd.DataFrame([c.get("Call", {}) for c in data["Calls"]])
        else:
            df = pd.DataFrame(data)
        
        # Ensure standard columns exist
        required_cols = ["DateCreated", "To", "From", "Duration"]
        for col in required_cols:
            if col not in df.columns:
                df[col] = None
                
        # Parse Dates
        df['DateCreated'] = pd.to_datetime(df['DateCreated'], errors='coerce')
        df = df.dropna(subset=['DateCreated']) # Drop invalid dates
        
        # Convert Duration to numeric
        df['Duration'] = pd.to_numeric(df['Duration'], errors='coerce').fillna(0).astype(int)
        
        # Determine Answered (Picked) vs Missed
        # Assuming Duration > 0 implies it was picked/recorded
        df['Status_Custom'] = df['Duration'].apply(lambda x: "Picked" if x > 0 else "Missed")
        
        # Classify by Time Buckets
        df['Hour'] = df['DateCreated'].dt.hour
        df['TimeBucket'] = df['Hour'].apply(categorize_time)
        
        # Extract Date for filtering/density graphs
        df['Date'] = df['DateCreated'].dt.date
        
        return df
    except Exception as e:
        st.error(f"Error parsing JSON: {e}")
        return pd.DataFrame()

# --- Main App ---
if uploaded_file is not None:
    # Read file
    content = uploaded_file.getvalue().decode("utf-8")
    raw_df = load_and_process_data(content)
    
    if not raw_df.empty:
        # Date Filter
        min_date = raw_df['Date'].min()
        max_date = raw_df['Date'].max()
        
        st.sidebar.subheader("Date Range Filter")
        start_date = st.sidebar.date_input("Start Date", min_value=min_date, max_value=max_date, value=min_date)
        end_date = st.sidebar.date_input("End Date", min_value=min_date, max_value=max_date, value=max_date)
        
        # Apply Filters
        filtered_df = raw_df[(raw_df['Date'] >= start_date) & (raw_df['Date'] <= end_date)]
        
        if exotel_prefix:
            # Assuming 'To' is the Exotel number getting the call
            filtered_df = filtered_df[filtered_df['To'].astype(str).str.startswith(exotel_prefix)]
            
        st.write(f"### Showing data for **{len(filtered_df)}** total calls matching criteria.")
        
        if len(filtered_df) > 0:
            # --- KPIs ---
            total_calls = len(filtered_df)
            picked_calls = len(filtered_df[filtered_df['Status_Custom'] == "Picked"])
            missed_calls = total_calls - picked_calls
            pickup_rate = (picked_calls / total_calls) * 100 if total_calls > 0 else 0
            
            avg_duration = filtered_df[filtered_df['Status_Custom'] == 'Picked']['Duration'].mean()
            avg_duration = avg_duration if pd.notna(avg_duration) else 0
            
            # Repeat Callers (Unique 'From' numbers with > 1 call)
            caller_counts = filtered_df['From'].value_counts()
            repeat_callers = caller_counts[caller_counts > 1]
            repeat_callers_count = len(repeat_callers)
            
            # Display KPIs
            col1, col2, col3, col4, col5 = st.columns(5)
            
            def metric_card(title, value, suffix=""):
                return f"""
                <div class="metric-card">
                    <div class="metric-label">{title}</div>
                    <div class="metric-value">{value}{suffix}</div>
                </div>
                """
                
            with col1: st.markdown(metric_card("Total Calls", total_calls), unsafe_allow_html=True)
            with col2: st.markdown(metric_card("Picked Calls", picked_calls), unsafe_allow_html=True)
            with col3: st.markdown(metric_card("Missed Calls", missed_calls), unsafe_allow_html=True)
            with col4: st.markdown(metric_card("Avg Duration", f"{avg_duration:.0f}", "s"), unsafe_allow_html=True)
            with col5: st.markdown(metric_card("Pickup Rate", f"{pickup_rate:.1f}", "%"), unsafe_allow_html=True)
            
            st.divider()
            
            # --- Visualizations ---
            
            # 1. Time Bucket Classification
            st.subheader("📊 Calls by Time of Day")
            bucket_summary = filtered_df.groupby(['TimeBucket', 'Status_Custom']).size().reset_index(name='Count')
            
            # Custom sorting for Time Buckets
            bucket_order = ["12 AM to 10 AM", "10 AM to 7 PM", "7 PM to 12 AM"]
            
            time_chart = alt.Chart(bucket_summary).mark_bar().encode(
                x=alt.X('TimeBucket:N', sort=bucket_order, title='Time of Day'),
                y=alt.Y('Count:Q', title='Number of Calls'),
                color=alt.Color('Status_Custom:N', scale=alt.Scale(domain=['Picked', 'Missed'], range=['#4CAF50', '#F44336']), legend=alt.Legend(title="Call Status")),
                tooltip=['TimeBucket', 'Status_Custom', 'Count']
            ).properties(height=400, use_container_width=True).interactive()
            
            st.altair_chart(time_chart, use_container_width=True)
            
            # 2. Density Graph of Picked Calls
            st.subheader("📈 Picked Calls Density (Volume Over Time)")
            picked_df = filtered_df[filtered_df['Status_Custom'] == 'Picked']
            if not picked_df.empty:
                # Aggregate by Date and Hour
                picked_df['DateHour'] = picked_df['DateCreated'].dt.floor('h')
                density_data = picked_df.groupby('DateHour').size().reset_index(name='Volume')
                
                density_chart = alt.Chart(density_data).mark_area(opacity=0.6, color='#2196F3').encode(
                    x=alt.X('DateHour:T', title='Timeline (Hourly)'),
                    y=alt.Y('Volume:Q', title='Number of Picked Calls'),
                    tooltip=['DateHour:T', 'Volume:Q']
                ).properties(height=350, use_container_width=True).interactive()
                
                st.altair_chart(density_chart, use_container_width=True)
            else:
                st.info("No picked calls available to generate density graph.")
                
            # 3. Repeat Callers Analysis
            st.subheader("👥 Repeat Callers Analysis")
            st.write(f"Total **{repeat_callers_count}** unique numbers called more than once.")
            
            if repeat_callers_count > 0:
                repeat_df = repeat_callers.reset_index()
                repeat_df.columns = ['Caller Number (From)', 'Number of Calls']
                
                # Show top 50 repeat callers
                st.dataframe(repeat_df.head(50), use_container_width=True)
                
        else:
            st.warning("No data found for the selected date range and prefix.")
else:
    # Landing page info
    st.info("👈 Please upload your Exotel JSON call data from the sidebar to begin.")
    st.markdown("""
    ### Features:
    - **Custom Date Intervals:** Pick exact start and end dates.
    - **Smart Filtering:** Automatically isolate calls to your primary business numbers (e.g., prefix `8069`).
    - **Time Bucket Analysis:** See exactly when your calls peak (Morning, Day, Night).
    - **Actionable KPIs:** Monitor Picked vs Missed rates and average call durations instantly.
    - **Customer Retention:** Identify frequent callers and potential VIPs.
    """)
