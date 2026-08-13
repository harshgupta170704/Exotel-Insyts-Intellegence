import psycopg2
import json
import os


try:
    import streamlit as st
except ImportError:
    st = None

def get_db_connection():
    # Attempt to load from env vars or hardcoded defaults
    host = os.environ.get("POSTGRES_HOST", "postgres")
    port = int(os.environ.get("POSTGRES_PORT", 5432))
    user = os.environ.get("POSTGRES_USER", "exotel_user")
    password = os.environ.get("POSTGRES_PASSWORD", "exotel_password")
    dbname = os.environ.get("POSTGRES_DB", "exotel_db")

    secrets_path = os.path.join(os.path.dirname(__file__), "callerdesk-audio-player", ".streamlit", "secrets.toml")
    if not os.path.exists(secrets_path):
        secrets_path = os.path.join(os.path.dirname(__file__), "callerdesk-ui", ".streamlit", "secrets.toml")
    if os.path.exists(secrets_path):
        try:
            import toml
            with open(secrets_path, "r") as f:
                secrets = toml.load(f)
            if "postgres" in secrets:
                db_config = secrets["postgres"]
                host = db_config.get("host", host)
                port = db_config.get("port", port)
                user = db_config.get("user", user)
                password = db_config.get("password", password)
                dbname = db_config.get("dbname", dbname)
        except Exception:
            pass

    conn = psycopg2.connect(
        host=host,
        port=port,
        user=user,
        password=password,
        dbname=dbname
    )
    return conn

def init_db():
    try:
        conn = get_db_connection()
        cur = conn.cursor()
        # Create the table if it does not exist for analytics
        cur.execute("""
            CREATE TABLE IF NOT EXISTS exotel_call_analytics (
                filename VARCHAR(255) PRIMARY KEY,
                date_str DATE,
                customer_phone VARCHAR(50),
                agent_phone VARCHAR(50),
                data JSONB,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            );
        """)
        # Create table for unified raw metadata from Exotel and CallerDesk
        cur.execute("""
            CREATE TABLE IF NOT EXISTS raw_call_metadata (
                call_id VARCHAR(100) PRIMARY KEY,
                date_str DATE,
                from_num VARCHAR(50),
                to_num VARCHAR(50),
                duration INT,
                status VARCHAR(50),
                data JSONB,
                inserted_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            );
        """)
        conn.commit()
        cur.close()
        conn.close()
    except Exception as e:
        print(f"Failed to initialize database: {e}")

def upsert_raw_metadata(date_str, calls_list):
    if not calls_list:
        return False, "Empty calls list"
        
    try:
        conn = get_db_connection()
        cur = conn.cursor()
        
        query = """
            INSERT INTO raw_call_metadata (call_id, date_str, from_num, to_num, duration, status, data)
            VALUES (%s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT (call_id) DO UPDATE 
            SET 
                date_str = EXCLUDED.date_str,
                from_num = EXCLUDED.from_num,
                to_num = EXCLUDED.to_num,
                duration = EXCLUDED.duration,
                status = EXCLUDED.status,
                data = EXCLUDED.data;
        """
        
        for record in calls_list:
            # Exotel uses 'Sid', CallerDesk uses 'Id'
            call_id = record.get("Sid") or record.get("Id")
            if not call_id:
                continue
                
            from_num = record.get("From", "")
            to_num = record.get("To", "")
            duration = record.get("Duration", 0)
            # Enforce status logic based on audio presence
            recording_url = record.get("RecordingUrl") or record.get("file") or ""
            if recording_url and str(recording_url).strip() and str(recording_url).strip() != "None":
                status = "COMPLETED"
            else:
                status = "MISSED"
                
            record["Status"] = status
            
            # Ensure duration is int
            try:
                duration = int(duration)
            except (ValueError, TypeError):
                duration = 0
            
            cur.execute(query, (
                call_id, 
                date_str, 
                from_num, 
                to_num, 
                duration,
                status,
                json.dumps(record)
            ))
            
        conn.commit()
        cur.close()
        conn.close()
        return True, None
    except Exception as e:
        return False, str(e)

def fetch_analytics_from_postgres(start_date, end_date):
    try:
        conn = get_db_connection()
        cur = conn.cursor()
        cur.execute("""
            SELECT data FROM exotel_call_analytics 
            WHERE date_str >= %s AND date_str <= %s
            ORDER BY created_at DESC;
        """, (start_date, end_date))
        records = cur.fetchall()
        cur.close()
        conn.close()
        return True, [r[0] for r in records]
    except Exception as e:
        return False, str(e)

def fetch_raw_metadata_from_postgres(start_date, end_date):
    try:
        conn = get_db_connection()
        cur = conn.cursor()
        cur.execute("""
            SELECT data FROM raw_call_metadata 
            WHERE date_str >= %s AND date_str <= %s;
        """, (start_date, end_date))
        records = cur.fetchall()
        cur.close()
        conn.close()
        return True, [r[0] for r in records]
    except Exception as e:
        return False, str(e)

def get_raw_exotel_data(start_date, end_date):
    try:
        conn = get_db_connection()
        cur = conn.cursor()
        cur.execute("""
            SELECT data FROM raw_exotel_data 
            WHERE date_created >= %s::timestamp AND date_created < (%s::date + interval '1 day');
        """, (start_date, end_date))
        records = []
        for row in cur.fetchall():
            records.append(row[0])
        cur.close()
        conn.close()
        return records
    except Exception as e:
        print(f"Error fetching raw exotel data from DB: {e}")
        return []

def upsert_analytics_to_postgres(date_str, analytics_list):
    if not analytics_list:
        return False, "Empty analytics list"
        
    try:
        conn = get_db_connection()
        cur = conn.cursor()
        
        # We will use INSERT ... ON CONFLICT (filename) DO UPDATE SET ...
        query = """
            INSERT INTO exotel_call_analytics (filename, date_str, customer_phone, agent_phone, data, updated_at)
            VALUES (%s, %s, %s, %s, %s, CURRENT_TIMESTAMP)
            ON CONFLICT (filename) DO UPDATE 
            SET 
                date_str = EXCLUDED.date_str,
                customer_phone = EXCLUDED.customer_phone,
                agent_phone = EXCLUDED.agent_phone,
                data = EXCLUDED.data,
                updated_at = CURRENT_TIMESTAMP;
        """
        
        for record in analytics_list:
            filename = record.get("filename", "")
            customer_phone = record.get("customer_phone", "Unknown")
            agent_phone = record.get("agent_phone", "Unknown")
            
            # Ensure we have a valid filename to act as PK
            if filename:
                cur.execute(query, (
                    filename, 
                    date_str, 
                    customer_phone, 
                    agent_phone, 
                    json.dumps(record)
                ))
                
        conn.commit()
        cur.close()
        conn.close()
        return True, None
    except Exception as e:
        return False, str(e)

def check_call_exists(filename):
    """
    Checks if a call has already been fully processed and exists in Postgres.
    Returns the analytics data dictionary if it exists, otherwise False.
    """
    try:
        conn = get_db_connection()
        cur = conn.cursor()
        cur.execute("SELECT data FROM exotel_call_analytics WHERE filename = %s;", (filename,))
        result = cur.fetchone()
        cur.close()
        conn.close()
        if result:
            data = result[0]
            if data.get("transcript") == "API credits over":
                return False
            return data
        return False
    except Exception as e:
        print(f"Error checking DB for {filename}: {e}")
        return False
