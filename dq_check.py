from pathlib import Path
import sqlite3
from datetime import datetime, timedelta

BASE_DIR = Path(__file__).resolve().parent
LANDING_DIR = BASE_DIR / "landing"
DB_PATH = BASE_DIR / "weather.db"


def get_connection():
    conn = sqlite3.connect(DB_PATH)
    conn.execute("PRAGMA foreign_keys = ON;")
    return conn
 
 
def log_dq_issue(cursor, check_type, severity, observation_time=None, location_id=None, details=None):
    # Fix 1: Normalize text case to match your database definitions if needed
    # (Though if you ran the rebuild script with COLLATE NOCASE, this is an extra safety layer)
    clean_check_type = check_type.strip().capitalize() if check_type else check_type
    clean_severity = severity.strip().capitalize() if severity else severity

    # Fix 2: Safety check to prevent table constraint failures before hitting SQLite
    if clean_check_type == 'Freshness' and observation_time is not None:
        # If your business logic requires a details instead, shift the timestamp there
        details = f"{details or ''} [Orig Obs Time: {observation_time}]".strip()
        observation_time = None

    try:
        # Enforce strict 5-parameter tuple binding mapping
        cursor.execute("""
            INSERT OR IGNORE INTO dq_log (check_type, severity, observation_time, location_id, details)
            VALUES (?, ?, ?, ?, ?);
         """, (check_type, severity, observation_time, location_id, details))
        
        cursor.connection.commit()
        
    except Exception as e:
        print(f"Data Quality Logging Failed for {clean_check_type} at location {location_id}!")
        print(f"Values attempted: {clean_check_type}, {clean_severity}, {observation_time}, {location_id}")
        raise e

    

def log_dq_checkpoint(cursor, check_type, observation_time, location_id):
    cursor.execute("""
         INSERT INTO dq_checkpoint (location_id, check_type, last_checked_time)
         VALUES (?, ?, ?)
         ON CONFLICT(location_id, check_type)
         DO UPDATE SET last_checked_time = excluded.last_checked_time;
    """, (location_id, check_type, observation_time))
    cursor.connection.commit()
    
    
# Freshness Check
# This function checks the freshness of the latest record in the weather_data table.
def check_freshness(cursor, freshness_threshold_minutes=20):
    freshness_threshold = 60 * freshness_threshold_minutes

    cursor.execute("SELECT observation_time, location_id FROM weather_data ORDER BY observation_time DESC LIMIT 1;")
    latest_record = cursor.fetchone()
    
    if latest_record:
        observation_time, location_id = latest_record
        observation_time = datetime.strptime(observation_time, "%Y-%m-%dT%H:%M")
        current_time = datetime.now()
        time_difference = (current_time - observation_time).total_seconds()
        
        if time_difference > freshness_threshold:
            log_dq_issue(cursor, 'Freshness', 'Critical', observation_time, location_id, details=f"Freshness check failed. Last observation was at {observation_time}.")
            print(f"Freshness check failed for location {location_id}. Last observation was at {observation_time}.")
        else:
            print(f"Freshness check passed for location {location_id}. Last observation was at {observation_time}.")
    else:
        print("No records found in weather_data table.")


# Gap Check
# Check for gaps in the observation_time sequence for each location_id. 
# If a gap larger than the specified threshold is found, log it as a data quality issue.
def check_gap(cursor, gap_threshold_minutes=20):
   gap_threshold = 60 * gap_threshold_minutes
         
   # Fetch the last checkpoint
   cursor.execute("SELECT MAX(last_checked_time) FROM dq_checkpoint WHERE check_type = 'Gap';")
   last_checkpoint = cursor.fetchone()[0]

   # Dynamically execute based on whether a checkpoint exists
   if last_checkpoint:
      # last_checkpoint[0] is last_checked_time
      cursor.execute(
         "SELECT observation_time, location_id FROM weather_data WHERE observation_time > ? ORDER BY observation_time;", 
         (last_checkpoint,)
      )
   else:
      # Fallback query with NO placeholder and NO parameters passed
      cursor.execute("SELECT observation_time, location_id FROM weather_data ORDER BY observation_time;")

   records = cursor.fetchall()
   
   if not records:
      print("No new records found in weather_data for Gap check.")
      return
   
   for i in range(len(records) - 1):
         current_time = datetime.strptime(records[i][0], "%Y-%m-%dT%H:%M")
         next_time = datetime.strptime(records[i + 1][0], "%Y-%m-%dT%H:%M")
         time_difference = (next_time - current_time).total_seconds()
         
         if time_difference > gap_threshold:
            print(f"Gap check failed for location {records[i + 1][1]}. Gap detected between {current_time} and {next_time}.")
            log_dq_issue(cursor, check_type='Gap', severity='Critical', observation_time=records[i + 1][0], location_id=records[i + 1][1], details=f"Gap detected between {current_time} and {next_time}.")
         else:
            print(f"Gap check passed for location {records[i + 1][1]}. No gap detected between {current_time} and {next_time}.")
      
   return records[-1] if records else None  # Return the last record for checkpointing



# Validity
'''
This function validates the weather parameter values of each record.
Checkpoints which observation_times are already validated, check only newer ones.

'''
def check_validity(cursor):
   cursor.execute("SELECT MAX(last_checked_time) FROM dq_checkpoint WHERE check_type = 'Validity';")
   last_checkpoint = cursor.fetchone()[0]

   if last_checkpoint:
      cursor.execute("""
         SELECT observation_time,
                  location_id,
                  temperature,
                  apparent_temperature,
                  relative_humidity,
                  wind_speed,
                  wind_gusts,
                  wind_direction,
                  precipitation,
                  rain,
                  showers,
                  snowfall,
                  pressure_msl,
                  surface_pressure,
                  cloud_cover,
                  is_day,
                  weather_code
         FROM weather_data
         WHERE observation_time > ?
      """, (last_checkpoint,))
   else:
      cursor.execute("""
         SELECT observation_time,
                  location_id,
                  temperature,
                  apparent_temperature,
                  relative_humidity,
                  wind_speed,
                  wind_gusts,
                  wind_direction,
                  precipitation,
                  rain,
                  showers,
                  snowfall,
                  pressure_msl,
                  surface_pressure,
                  cloud_cover,
                  is_day,
                  weather_code
         FROM weather_data;
      """)

   records = cursor.fetchall()

   if not records:
      print("No new records found in weather_data for Validity check.")
      return

   for record in records:
    (observation_time, location_id, temperature, apparent_temperature,
     relative_humidity, wind_speed, wind_gusts, wind_direction,
     precipitation, rain, showers, snowfall, pressure_msl,
     surface_pressure, cloud_cover, is_day, weather_code) = record

    invalid_params = []

    # Global checks
    if temperature < -90.0 or temperature > 60.0:
        invalid_params.append("temperature")
    if apparent_temperature < -100.0 or apparent_temperature > 85.0:
        invalid_params.append("apparent_temperature")
    if relative_humidity < 0.0 or relative_humidity > 100.0:
        invalid_params.append("relative_humidity")
    if wind_speed < 0.0 or wind_speed > 450.0:
        invalid_params.append("wind_speed")
    if wind_gusts < 0.0 or wind_gusts > 450.0:
        invalid_params.append("wind_gusts")
    if wind_direction < 0.0 or wind_direction > 360.0:
        invalid_params.append("wind_direction")
    if precipitation < 0.0 or precipitation > 400.0:
        invalid_params.append("precipitation")
    if rain < 0.0 or rain > 400.0:
        invalid_params.append("rain")
    if showers < 0.0 or showers > 400.0:
        invalid_params.append("showers")
    if snowfall < 0.0 or snowfall > 150.0:
        invalid_params.append("snowfall")
    if cloud_cover < 0.0 or cloud_cover > 100.0:
        invalid_params.append("cloud_cover")
    if pressure_msl < 850.0 or pressure_msl > 1090.0:
        invalid_params.append("pressure_msl")
    if surface_pressure < 500.0 or surface_pressure > 1090.0:
        invalid_params.append("surface_pressure")
    if is_day not in (0, 1):
        invalid_params.append("is_day")
    if weather_code < 0 or weather_code > 99:
        invalid_params.append("weather_code")

    # Local checks
    if temperature < 2.0 or temperature > 43.0:
        invalid_params.append("temperature (local)")
    if apparent_temperature < 0.0 or apparent_temperature > 60.0:
        invalid_params.append("apparent_temperature (local)")
    if relative_humidity < 25.0 or relative_humidity > 100.0:
        invalid_params.append("relative_humidity (local)")
    if wind_speed > 160.0:
        invalid_params.append("wind_speed (local)")
    if wind_gusts > 210.0:
        invalid_params.append("wind_gusts (local)")
    if precipitation > 150.0:
        invalid_params.append("precipitation (local)")
    if rain > 150.0:
        invalid_params.append("rain (local)")
    if showers > 150.0:
        invalid_params.append("showers (local)")
    if snowfall > 0.0:
        invalid_params.append("snowfall (local)")
    if pressure_msl < 960.0 or pressure_msl > 1020.0:
        invalid_params.append("pressure_msl (local)")
    if surface_pressure < 750.0 or surface_pressure > 1020.0:
        invalid_params.append("surface_pressure (local)")
    if wind_gusts < wind_speed:
        invalid_params.append("wind_gusts < wind_speed")
    if surface_pressure > pressure_msl:
        invalid_params.append("surface_pressure > pressure_msl")
    if temperature > 32.0 and relative_humidity >= 85.0:
        invalid_params.append("heat + humidity anomaly")
    if precipitation > 10.0 and cloud_cover <= 70.0:
        invalid_params.append("precipitation/cloud_cover mismatch")

    if invalid_params:
        severity = "Critical" if any("(local)" not in p for p in invalid_params) else "Warning"
        details = "Invalid parameters: " + ", ".join(invalid_params)
        log_dq_issue(cursor, 'Validity', severity, observation_time, location_id, details=details)
        print(f"Validity check failed for location {location_id} at {observation_time}. {details}")
    else:
        print(f"Validity check passed for location {location_id} at {observation_time}.")

   return records[-1]  # Return the last record for checkpointing



def main():
   try:
      conn = get_connection()
      cursor = conn.cursor()

      check_freshness(cursor)
      
      gap_result = check_gap(cursor)
      if gap_result:
         log_dq_checkpoint(cursor, 'Gap', gap_result[0], gap_result[1])
      
      validity_result = check_validity(cursor)
      if validity_result:
         log_dq_checkpoint(cursor, 'Validity', validity_result[0], validity_result[1])
      
   except sqlite3.Error as e:
      print(f"Database error: {e}")
   finally:
      cursor.close()
      conn.close()
        
        
if __name__ == "__main__":
    main()






