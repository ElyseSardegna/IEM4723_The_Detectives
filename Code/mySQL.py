import pandas as pd
import os
import sys
from db import engine, r    # connection settings and password live in db.py

data_folder = "/home/jovyan/data"    # ../Data on your computer

# Potential spellings of latitude and longitude columns in the CSV files
LAT_NAMES = ["lat", "latitude"]
LON_NAMES = ["lon", "long", "lng", "longitude"]

# Generous box around Boston. Points outside are declared bad data
LAT_RANGE = (42.0, 42.7)
LON_RANGE = (-71.5, -70.7)


def read_csv_file(path):
    #Read a CSV as UTF-8, falling back to latin1 if that fails
    try:
        return pd.read_csv(path, encoding="utf-8-sig")
    except UnicodeDecodeError:
        print(os.path.basename(path), "is not valid UTF-8, reading as latin1")
        return pd.read_csv(path, encoding="latin1")


def find_column(df, accepted_names):
    #Return first column matching one of the accepted names
    lookup = {col.lower(): col for col in df.columns}
    for name in accepted_names:
        if name in lookup:
            return lookup[name]
    raise KeyError(f"No column named any of {accepted_names}. Columns found: {list(df.columns)}")


def clean_data(df):
    #Standardize column names and remove rows with unusable coordinates
    df = df.copy()
    df.columns = df.columns.str.strip()

    df = df.rename(columns={find_column(df, LAT_NAMES): "lat",
                            find_column(df, LON_NAMES): "lon"})

    # Anything that is not a number becomes missing
    df["lat"] = pd.to_numeric(df["lat"], errors="coerce")
    df["lon"] = pd.to_numeric(df["lon"], errors="coerce")

    missing = df["lat"].isna() | df["lon"].isna()
    in_range = df["lat"].between(*LAT_RANGE) & df["lon"].between(*LON_RANGE)
    outside = ~missing & ~in_range

    log = {
        "csv_rows": len(df),
        "missing_or_nonnumeric": int(missing.sum()),
        "outside_boston_area": int(outside.sum()),
    }

    return df[in_range].reset_index(drop=True), log


def upload_tables(files_to_upload, connection, cursor, cleaning_log, uploaded_rows):
    #Clean each CSV and upload it to its own MySQL table
    for table_name, file_name in files_to_upload.items():
        df, cleaning_log[table_name] = clean_data(read_csv_file(os.path.join(data_folder, file_name)))
        first_column = df.columns[0]


        columns_query = [f"`{col}` TEXT" for col in df.columns]
        
        column_names = ", ".join([f"`{col}`" for col in df.columns])
        columns_query[0] = f"`{first_column}` VARCHAR(6) NOT NULL"  # Make the first column the primary key
        columns_query.append(f"PRIMARY KEY (`{first_column}`)")
        
        placeholders = ", ".join(["%s"] * len(df.columns))

        cursor.execute(f"DROP TABLE IF EXISTS `{table_name}`")
        cursor.execute(f"CREATE TABLE `{table_name}` ({', '.join(columns_query)})")

        insert_query = f"INSERT INTO `{table_name}` ({column_names}) VALUES ({placeholders})"

        data = df.astype(object).where(pd.notna(df), None).values.tolist()
        cursor.executemany(insert_query, data)

        connection.commit()

        print(table_name, "uploaded:", len(df), "rows")
        uploaded_rows[table_name] = len(df)


def print_report(files_to_upload, cleaning_log, uploaded_rows):
    #Print an overview of what is stored in SQL
    summary = []

    for table_name in files_to_upload:
        print("\n" + "=" * 60)
        print(table_name)
        print("=" * 60)

        # Don't report on a table left over from an earlier run
        if table_name not in uploaded_rows:
            print("NOT UPLOADED in this run. See the upload error above.")
            summary.append({"table": table_name, "rows": None, "columns": None, "status": "NOT UPLOADED"})
            continue

        try:
            # Query MySQL so the report shows what was actually stored
            sql_rows = int(pd.read_sql(f"SELECT COUNT(*) AS n FROM `{table_name}`", engine)["n"].iloc[0])
            column_info = pd.read_sql(f"SHOW COLUMNS FROM `{table_name}`", engine)
            stored = pd.read_sql(f"SELECT * FROM `{table_name}`", engine)

            log = cleaning_log[table_name]
            print("Rows in CSV:                          ", log["csv_rows"])
            print("Removed (missing/non-numeric lat/lon):", log["missing_or_nonnumeric"])
            print("Removed (outside Boston area):        ", log["outside_boston_area"])
            print("Rows sent to MySQL:                   ", uploaded_rows[table_name])
            print("Rows counted in MySQL:                ", sql_rows)

            print("\nColumns:")
            overview = pd.DataFrame({
                "column": column_info["Field"],
                "sql_type": column_info["Type"],
                "missing_values": stored.isna().sum().values,
            })
            print(overview.to_string(index=False))

            print("\nCoordinate ranges:")
            for col in ("lat", "lon"):
                values = pd.to_numeric(stored[col], errors="coerce")
                print(f"  {col}: {values.min()} to {values.max()}")

            print("\nFirst 5 rows:")
            print(stored.head().to_string(index=False))

            if sql_rows != uploaded_rows[table_name]:
                status = "ROW COUNT MISMATCH"
            elif sql_rows == 0:
                status = "EMPTY TABLE"
            else:
                status = "OK"

            summary.append({"table": table_name, "rows": sql_rows,
                            "columns": len(column_info), "status": status})

        except Exception as error:
            print("REPORT FAILED:", error)
            summary.append({"table": table_name, "rows": None, "columns": None, "status": "REPORT FAILED"})

    summary_df = pd.DataFrame(summary)

    print("\n" + "=" * 60)
    print("SUMMARY")
    print("=" * 60)
    print(summary_df.to_string(index=False))

    if (summary_df["status"] == "OK").all():
        print("\nAll tables uploaded successfully!")
        return True

    print("\nUpload incomplete. Check the statuses above.")
    return False


def main():
    files_to_upload = {
        "boston_attractions": "Boston_Attractions_Data.csv",
        "boston_crime_nonviolent": "BostonCrime1Yr_Nonviolent.csv",
        "boston_crime_violent": "BostonCrime1Yr_Violent.csv"
    }

    cleaning_log = {}     # what cleaning removed, per table
    uploaded_rows = {}    # rows successfully committed, per table

    connection = engine.raw_connection()
    cursor = connection.cursor()
    print("BOOM! Connected to MySQL successfully!")

    try:
        upload_tables(files_to_upload, connection, cursor, cleaning_log, uploaded_rows)
    except Exception as error:
        connection.rollback()
        print("UPLOAD FAILED:", type(error).__name__, error)
    finally:
        cursor.close()
        connection.close()

    success = print_report(files_to_upload, cleaning_log, uploaded_rows)

    # clear the dashboard's cached tables in redis so it reads the new upload
    stale_keys = list(r.scan_iter("dashboard:*"))
    if stale_keys:
        r.delete(*stale_keys)

    # Non-zero exit code tells docker compose upload failed
    # then streamlit service can't start
    sys.exit(0 if success else 1)


if __name__ == "__main__":
    main()