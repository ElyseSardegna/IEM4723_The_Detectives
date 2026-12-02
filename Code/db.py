import pandas as pd
import redis
from sqlalchemy import create_engine

# ---------- MySQL ----------
MYSQL_HOST = "mysql"      # use "localhost" (and port 1111) if running outside the docker containers
MYSQL_PORT = 3306
MYSQL_USER = "root"
MYSQL_PASSWORD = "OSUGoPokes"
MYSQL_DATABASE = "IEM4723_The_Detectives"

engine = create_engine(
    f"mysql+pymysql://{MYSQL_USER}:{MYSQL_PASSWORD}@{MYSQL_HOST}:{MYSQL_PORT}/{MYSQL_DATABASE}"
)

# ---------- Redis ----------
REDIS_HOST = "redis"      # use "localhost" (and port 3333) if running outside the docker containers
REDIS_PORT = 6379

r = redis.Redis(
    host=REDIS_HOST,
    port=REDIS_PORT,
    decode_responses=True,
)

r.ping()
print("Redis connection successful.")


# Function to read a MySQL table into a pandas DataFrame
# Shared with other code files in the project
def read_table(table_name):
    """Return a MySQL table as a DataFrame, with lat/lon converted back to numbers."""
    df = pd.read_sql(f"SELECT * FROM `{table_name}`", engine)

    # Tables are uploaded as TEXT, so coordinates must be converted before mapping or math
    for col in ("lat", "lon"):
        if col in df.columns:
            df[col] = pd.to_numeric(df[col], errors="coerce")

    return df