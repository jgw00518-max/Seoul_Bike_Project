"""Run the original predictors against the dated CSVs included with the server."""
import csv
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timedelta
from pathlib import Path
from uuid import uuid4
from zoneinfo import ZoneInfo

KST = ZoneInfo("Asia/Seoul")


def sql_time(value):
    return value.strftime("%Y-%m-%d %H:%M:%S")


def read_rows(path: Path):
    with path.open(encoding="utf-8-sig", newline="") as source:
        return list(csv.DictReader(source))


def stock_rows(data_dir: Path):
    return read_rows(data_dir / "bicycle" / "stock_history" / "station_stock_history.csv")


class SnapshotConnection:
    """Expose the read cursor interface used by the MySQL model adapters."""

    def __init__(self, uri):
        self.connection = sqlite3.connect(uri, uri=True)
        self.connection.row_factory = lambda cursor, values: {
            desc[0]: value for desc, value in zip(cursor.description, values)
        }

    @contextmanager
    def cursor(self):
        cursor = SnapshotCursor(self.connection.cursor())
        try:
            yield cursor
        finally:
            cursor.raw.close()

    def close(self):
        self.connection.close()


class SnapshotCursor:
    def __init__(self, cursor):
        self.raw = cursor

    def execute(self, sql, params=()):
        self.raw.execute(sql.replace("%s", "?"), params)

    def fetchone(self):
        return self.raw.fetchone()

    def fetchall(self):
        return self.raw.fetchall()


class BikeSnapshot:
    def __init__(self, data_dir: Path):
        stocks = stock_rows(data_dir)
        flows = read_rows(data_dir / "bicycle" / "hourly_summary" / "station_rent_return_168h.csv")
        forecast_file = sorted((data_dir / "weather_air_48h").glob("openmeteo_48h_*.csv"))[-1]
        forecasts = read_rows(forecast_file)
        weather_columns = ("기온(°C)", "강수량(mm)", "풍속(m/s)", "습도(%)",
                           "적설(cm)", "미세먼지(PM10)", "초미세먼지(PM2.5)")
        # Use the archived delivery time, so only completed flow hours can enter a model.
        observed_end = max(datetime.strptime(row["stationDt"], "%Y%m%d%H") for row in stocks)
        self.as_of = (observed_end + timedelta(hours=1)).replace(tzinfo=KST)
        as_of_str = sql_time(self.as_of)

        weather = []
        for row in forecasts:
            dt = datetime(int(row["연"]), int(row["월"]), int(row["일"]), int(row["시"]))
            weather.append((sql_time(dt), *(float(row[column]) for column in weather_columns), as_of_str))

        histories = {}
        for row in stocks:
            dt = datetime.strptime(row["stationDt"], "%Y%m%d%H")
            histories[int(row["stationNo"]), sql_time(dt)] = [int(row["parkingBikeTotCnt"]), None, None, None]
        for row in flows:
            dt = datetime.fromisoformat(row["dt"])
            if dt + timedelta(hours=1) <= self.as_of.replace(tzinfo=None):
                values = histories.setdefault((int(row["정거장번호"]), sql_time(dt)), [None, None, None, None])
                values[1:] = [int(row[key]) for key in ("대여건수", "반납건수", "순증감량")]

        self.uri = f"file:bike_{uuid4().hex}?mode=memory&cache=shared"
        self.keeper = sqlite3.connect(self.uri, uri=True)
        self.keeper.executescript("""
            CREATE TABLE bike_hourly_history (
                station_id INTEGER, dt TEXT, available_bikes INTEGER, rent_count INTEGER,
                return_count INTEGER, net_change INTEGER, updated_at TEXT, PRIMARY KEY (station_id, dt)
            );
            CREATE TABLE weather_air_forecast (
                dt TEXT PRIMARY KEY, temperature REAL, precipitation REAL, wind_speed REAL,
                humidity REAL, snowfall REAL, pm10 REAL, pm2_5 REAL, updated_at TEXT
            );
            CREATE TABLE weather_air_observation (
                dt TEXT PRIMARY KEY, temperature REAL, precipitation REAL, wind_speed REAL,
                humidity REAL, snowfall REAL, apparent_temperature REAL,
                pm10 REAL, pm2_5 REAL, updated_at TEXT
            );
            CREATE TABLE station_1297_weather_observation (
                dt TEXT, collected_at TEXT, temperature REAL, precipitation REAL, wind_speed REAL,
                humidity REAL, snowfall REAL, apparent_temperature REAL, apparent_temperature_supplied INTEGER,
                pm10 REAL, pm2_5 REAL
            );
        """)
        self.keeper.executemany(
            "INSERT INTO bike_hourly_history VALUES (?, ?, ?, ?, ?, ?, ?)",
            [(*key, *values, as_of_str) for key, values in histories.items()],
        )
        self.keeper.executemany("INSERT INTO weather_air_forecast VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)", weather)
        self.keeper.commit()

    def connect(self):
        return SnapshotConnection(self.uri)

    def close(self):
        self.keeper.close()
