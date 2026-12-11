from __future__ import annotations

import asyncio
import copy
import importlib
import inspect
import json
import logging
import math
import os
import re
import time
from contextlib import asynccontextmanager, closing, nullcontext
from datetime import datetime, timedelta
from pathlib import Path
from threading import Event, Lock
from typing import Any, Optional
from zoneinfo import ZoneInfo

import pandas as pd
from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException, Query

try:
    from threadpoolctl import threadpool_limits
except ImportError:
    def threadpool_limits(*args, **kwargs):
        return nullcontext()

from app_forecasts import build_predictions
from snapshot import BikeSnapshot, sql_time, stock_rows

try:
    from model_4457 import ForecastError, HybridStationPredictor
except Exception:
    class ForecastError(Exception):
        def __init__(self, status_code: int, detail: str):
            super().__init__(detail)
            self.status_code = int(status_code)
            self.detail = str(detail)

    HybridStationPredictor = None

# =============================================================================
# 0. 환경변수 및 DB / API / 모델 경로 설정
# =============================================================================
KST = ZoneInfo("Asia/Seoul")
BASE_DIR = Path(__file__).resolve().parent
load_dotenv(BASE_DIR / ".env")
DATA_DIR = BASE_DIR / "Data"
DATA_MODE = os.getenv("BIKE_DATA_MODE", "live").lower()
if DATA_MODE not in ("live", "snapshot"):
    raise ValueError("BIKE_DATA_MODE must be live or snapshot")
if DATA_MODE == "live":
    import requests
    from apscheduler.events import EVENT_JOB_ERROR, EVENT_JOB_MAX_INSTANCES, EVENT_JOB_MISSED
    from apscheduler.schedulers.asyncio import AsyncIOScheduler

MODELS_DIR = BASE_DIR / "models"
MODELS_DIR.mkdir(parents=True, exist_ok=True)

SEOUL_API_KEY = (os.getenv("SEOUL_API_KEY") or "71426c52696a677734375264557659").strip()
TARGET_STATION_IDS = [4457, 1297, 1210, 4870, 4897, 1231]

DB_HOST = os.getenv("DB_HOST") or os.getenv("BIKE_DB_HOST") or "192.168.10.46"
DB_PORT = int(os.getenv("DB_PORT") or os.getenv("BIKE_DB_PORT") or "3306")
DB_USER = os.getenv("DB_USER") or os.getenv("BIKE_DB_USER") or "root"
DB_PASSWORD = (
    os.getenv("DB_PASSWORD")
    if os.getenv("DB_PASSWORD") is not None
    else (os.getenv("BIKE_DB_PASSWORD") if os.getenv("BIKE_DB_PASSWORD") is not None else "qwer1234")
)
DB_NAME = os.getenv("DB_NAME") or os.getenv("BIKE_DB_NAME") or "seoul_bike_db"

SEOUL_API_BASE = "http://openapi.seoul.go.kr:8088"
RENT_API_URL = (
    f"{SEOUL_API_BASE}/{{key}}/json/tbCycleRentData/{{start}}/{{end}}/{{date}}/{{hour}}"
)
BIKE_FILTER_MODE = "both"
PAGE_SIZE = 1000
MAX_PAGES = 20
REQUEST_DELAY = 0.15
MAX_RETRIES = 5

OPEN_METEO_LAT = 37.5145
OPEN_METEO_LON = 127.1059
OPEN_METEO_WEATHER_URL = "https://api.open-meteo.com/v1/forecast"
OPEN_METEO_AIR_URL = "https://air-quality-api.open-meteo.com/v1/air-quality"

# 기본 실행 주기 유지. 테스트 환경에서는 .env로 단축 가능 (분 단위).
JOB_INTERVAL_MINUTES = float(os.getenv("JOB_INTERVAL_MINUTES", "10"))
RECOVERY_INTERVAL_MINUTES = float(os.getenv("RECOVERY_INTERVAL_MINUTES", "30"))
if not all(math.isfinite(v) and v > 0 for v in (JOB_INTERVAL_MINUTES, RECOVERY_INTERVAL_MINUTES)):
    raise ValueError("스케줄러 실행 주기는 양수여야 합니다.")

logger = logging.getLogger("uvicorn.error").getChild("scheduler")
LOOKBACK_HOURS = 168
STOCK_HISTORY_SLOTS = LOOKBACK_HOURS + 1

STOCK_JOB_ID = "stock_hourly_job"
RECOVERY_JOB_ID = "stock_recovery_job"
INTEGRATED_JOB_ID = "bicycle_weather_hourly_job"


class FatalAPIError(Exception):
    pass


class ShutdownRequested(Exception):
    """서버 종료 시 블로킹 수집 스레드를 즉시 중단하기 위한 내부 신호."""


shutdown_event = Event()
running_job_tasks: set[asyncio.Task] = set()


def _check_shutdown() -> None:
    if shutdown_event.is_set():
        raise ShutdownRequested("서버 종료 요청으로 수집 중단")


def _sleep_or_stop(seconds: float) -> None:
    if seconds <= 0:
        _check_shutdown()
        return
    if shutdown_event.wait(seconds):
        raise ShutdownRequested("서버 종료 요청으로 대기 중단")


# =============================================================================
# 1. 동적 정거장 예측 모델 레지스트리 (신규 model_1297 및 타 정거장 자동 대응)
# =============================================================================
def call_predict_with_strict(
    predictor: Any,
    target_dt: str,
    conn_factory: Any,
    strict: bool = True,
    now: Optional[datetime] = None,
) -> dict[str, Any]:
    """
    predictor.predict가 strict / now 키워드 인자를 받는지 여부와 무관하게
    신규 model_1297.py(strict_mode 속성) 및 기존 구현 모두를 스레드 안전하게 호출한다.
    """
    sig = inspect.signature(predictor.predict)
    kwargs: dict[str, Any] = {}
    if "now" in sig.parameters and now is not None:
        kwargs["now"] = now
    if "strict" in sig.parameters:
        kwargs["strict"] = strict
        return predictor.predict(target_dt, conn_factory, **kwargs)

    if hasattr(predictor, "strict_mode") and bool(getattr(predictor, "strict_mode")) != bool(strict):
        # 96개 모델 dict를 복제하지 않고 인스턴스 얕은 복사본의 strict_mode만 전환 (동시 요청 간 경합 방지)
        cloned = copy.copy(predictor)
        cloned.strict_mode = bool(strict)
        return cloned.predict(target_dt, conn_factory, **kwargs)

    return predictor.predict(target_dt, conn_factory, **kwargs)


class PredictorRegistry:
    """
    정거장별 예측 모델 자동 탐색 및 캐싱 레지스트리
    1) BASE_DIR/model_{station_id}.py 존재 시 create_predictor(models_dir)로 로드
    2) 전용 모듈이 없어도 models/에 4457 계열(recursive+oneshot) 파일 쌍이 있으면
       공통 HybridStationPredictor(station_id)로 자동 로드
    """

    def __init__(self, models_dir: Path, base_dir: Path):
        self.models_dir = models_dir
        self.base_dir = base_dir
        self._cache: dict[int, Any] = {}
        self._load_errors: dict[int, str] = {}
        self._load_lock = Lock()

    def discover_available_stations(self) -> list[int]:
        found: set[int] = set()

        # 1) 전용 모듈 파일(model_{station_id}.py) 탐색
        for p in self.base_dir.glob("model_*.py"):
            m = re.match(r"model_(\d+)\.py$", p.name)
            if m:
                found.add(int(m.group(1)))

        # 2) models/ 폴더 내 단일 통합 번들 탐색
        for p in self.models_dir.glob("station_*_models_*.joblib"):
            m = re.match(r"station_(\d+)_models_.*\.joblib$", p.name)
            if m:
                found.add(int(m.group(1)))

        for p in self.models_dir.glob("station_*_residual_*.joblib"):
            m = re.match(r"station_(\d+)_residual_.*\.joblib$", p.name)
            if m:
                found.add(int(m.group(1)))

        # 3) models/ 폴더 내 4457 계열 (recursive + oneshot 쌍) 탐색
        rec_ids, one_ids = set(), set()
        for p in self.models_dir.glob("station_*_recursive_full_23_26.joblib"):
            m = re.match(r"station_(\d+)_recursive_full_23_26\.joblib$", p.name)
            if m:
                rec_ids.add(int(m.group(1)))
        for p in self.models_dir.glob("station_*_oneshot_full_23_26.joblib"):
            m = re.match(r"station_(\d+)_oneshot_full_23_26\.joblib$", p.name)
            if m:
                one_ids.add(int(m.group(1)))
        found.update(rec_ids & one_ids)

        return sorted(found)

    def get_predictor(self, station_id: int) -> Any:
        with self._load_lock:
            return self._load_predictor(station_id)

    def _load_predictor(self, station_id: int) -> Any:
        if station_id in self._cache:
            return self._cache[station_id]

        module_name = f"model_{station_id}"
        predictor = None

        # 전용 모듈 우선 로드
        try:
            mod = importlib.import_module(module_name)
            if hasattr(mod, "create_predictor"):
                predictor = mod.create_predictor(models_dir=self.models_dir)
        except ModuleNotFoundError as e:
            if e.name != module_name:
                self._load_errors[station_id] = f"의존성 누락: {e.name}"
                raise HTTPException(
                    status_code=503,
                    detail=f"정거장 {station_id} 모델 의존성 누락: {e.name}",
                ) from None
            predictor = None
        except FileNotFoundError as e:
            self._load_errors[station_id] = str(e)
            raise HTTPException(status_code=404, detail=str(e)) from None
        except Exception as e:
            self._load_errors[station_id] = str(e)
            raise HTTPException(
                status_code=503,
                detail=f"정거장 {station_id} 모델 초기화 실패: {e}",
            ) from None

        # 전용 모듈이 없으면 4457 계열 공통 예측기 폴백
        if predictor is None:
            if HybridStationPredictor is None:
                raise HTTPException(
                    status_code=404,
                    detail=f"정거장 {station_id}에 등록된 학습 모델 모듈이 없습니다.",
                )
            try:
                predictor = HybridStationPredictor(station_id=station_id, models_dir=self.models_dir)
            except FileNotFoundError as e:
                self._load_errors[station_id] = str(e)
                raise HTTPException(
                    status_code=404,
                    detail=f"정거장 {station_id}에 등록된 학습 모델 파일이 없습니다. ({e})",
                ) from None
            except Exception as e:
                self._load_errors[station_id] = str(e)
                raise HTTPException(
                    status_code=503,
                    detail=f"정거장 {station_id} 공통 모델 초기화 실패: {e}",
                ) from None

        self._load_errors.pop(station_id, None)
        self._cache[station_id] = predictor
        return predictor

    def preload_all(self) -> list[int]:
        loaded: list[int] = []
        for st_id in self.discover_available_stations():
            try:
                self.get_predictor(st_id)
                loaded.append(st_id)
            except HTTPException as e:
                self._load_errors[st_id] = str(e.detail)
                logger.warning("[모델 프리로드 실패] 정거장 %s: %s", st_id, e.detail)
            except Exception as e:
                self._load_errors[st_id] = str(e)
                logger.warning("[모델 프리로드 실패] 정거장 %s: %s", st_id, e)
        return loaded

    def loaded_stations(self) -> list[int]:
        with self._load_lock:
            return sorted(self._cache.keys())

    def load_errors(self) -> dict[int, str]:
        with self._load_lock:
            return dict(self._load_errors)


predictor_registry = PredictorRegistry(MODELS_DIR, BASE_DIR)


# =============================================================================
# 2. MySQL 연결 및 DB 유틸리티
# =============================================================================
snapshot: BikeSnapshot | None = None


def forecast_clock() -> datetime:
    return snapshot.as_of if snapshot is not None else datetime.now(KST)


def connect():
    if snapshot is not None:
        return snapshot.connect()
    import pymysql
    return pymysql.connect(
        host=DB_HOST,
        port=DB_PORT,
        user=DB_USER,
        password=DB_PASSWORD,
        database=DB_NAME,
        charset="utf8mb4",
        cursorclass=pymysql.cursors.DictCursor,
        autocommit=False,
        init_command="SET time_zone = '+09:00', transaction_isolation = 'REPEATABLE-READ'",
        connect_timeout=10,
        read_timeout=30,
        write_timeout=30,
    )


def upsert_bike_rent_return(rows: list[tuple]) -> int:
    if not rows:
        return 0
    sql = """
        INSERT INTO bike_hourly_history (
            station_id, dt, rent_count, return_count, net_change
        ) VALUES (%s, %s, %s, %s, %s) AS new_row
        ON DUPLICATE KEY UPDATE
            rent_count   = new_row.rent_count,
            return_count = new_row.return_count,
            net_change   = new_row.net_change,
            updated_at   = CURRENT_TIMESTAMP
    """
    conn = connect()
    try:
        with conn.cursor() as cur:
            cur.executemany(sql, rows)
        conn.commit()
        return len(rows)
    finally:
        conn.close()


def upsert_bike_stock(rows: list[tuple]) -> int:
    if not rows:
        return 0
    sql = """
        INSERT INTO bike_hourly_history (
            station_id, dt, available_bikes
        ) VALUES (%s, %s, %s) AS new_row
        ON DUPLICATE KEY UPDATE
            available_bikes = new_row.available_bikes,
            updated_at      = CURRENT_TIMESTAMP
    """
    conn = connect()
    try:
        with conn.cursor() as cur:
            cur.executemany(sql, rows)
        conn.commit()
        return len(rows)
    finally:
        conn.close()


def prune_old_bike_history(window_start: datetime) -> int:
    sql = "DELETE FROM bike_hourly_history WHERE dt < %s"
    conn = connect()
    try:
        with conn.cursor() as cur:
            deleted = cur.execute(sql, (window_start.strftime("%Y-%m-%d %H:00:00"),))
        conn.commit()
        return deleted
    finally:
        conn.close()


def upsert_weather_air_forecast(rows: list[tuple]) -> int:
    if not rows:
        return 0
    sql = """
        INSERT INTO weather_air_forecast (
            dt, temperature, precipitation, wind_speed, humidity, snowfall, pm10, pm2_5
        ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s) AS new_row
        ON DUPLICATE KEY UPDATE
            temperature   = new_row.temperature,
            precipitation = new_row.precipitation,
            wind_speed    = new_row.wind_speed,
            humidity      = new_row.humidity,
            snowfall      = new_row.snowfall,
            pm10          = new_row.pm10,
            pm2_5         = new_row.pm2_5,
            updated_at    = CURRENT_TIMESTAMP
    """
    conn = connect()
    try:
        with conn.cursor() as cur:
            cur.executemany(sql, rows)
        conn.commit()
        return len(rows)
    finally:
        conn.close()


# =============================================================================
# 3. 공통 유틸리티 및 수집 서비스
# =============================================================================
def _finite_or(val: Any, default: float) -> float:
    try:
        f = float(val)
        return f if math.isfinite(f) else default
    except (TypeError, ValueError):
        return default


def normalize_station_id(val) -> str:
    if val is None or (isinstance(val, float) and math.isnan(val)):
        return ""
    s = str(val).strip()
    if s.endswith(".0"):
        s = s[:-2]
    stripped = s.lstrip("0")
    return stripped if stripped else ("0" if s else "")


def get_default_target_dt(now: Optional[datetime] = None) -> datetime:
    current = now or datetime.now(KST)
    # 종료된 시간대만 자동 수집: 아직 집계 중인 현재 시간대의 오적재 방지.
    target = current - timedelta(hours=1)
    return target.replace(minute=0, second=0, microsecond=0, tzinfo=None)


def get_default_stock_station_dt() -> str:
    return (datetime.now(KST) - timedelta(hours=1)).strftime("%Y%m%d%H")


def validate_station_dt(station_dt: str):
    try:
        parsed = datetime.strptime(station_dt, "%Y%m%d%H")
        if parsed.strftime("%Y%m%d%H") != station_dt:
            raise ValueError()
    except ValueError:
        raise HTTPException(status_code=400, detail="조회 시간은 YYYYMMDDHH 형식이어야 합니다.")


def dataframe_to_records(df: pd.DataFrame) -> list[dict]:
    return json.loads(df.to_json(orient="records", force_ascii=False))


def check_seoul_api_key() -> str:
    if not SEOUL_API_KEY or "인증키" in SEOUL_API_KEY:
        raise ValueError("SEOUL_API_KEY에 실제 서울 열린데이터광장 인증키를 입력하세요.")
    return SEOUL_API_KEY


class BikeStockService:
    def request_page(self, session, service_name, response_key, start, end, station_dt=None):
        _check_shutdown()
        api_key = check_seoul_api_key()
        url = f"{SEOUL_API_BASE}/{api_key}/json/{service_name}/{start}/{end}"
        if station_dt is not None:
            url += f"/{station_dt}"

        realtime_request = station_dt is None
        attempts = 2 if realtime_request else MAX_RETRIES
        timeout = (3, 5) if realtime_request else (5, 30)
        for attempt in range(attempts):
            _check_shutdown()
            try:
                response = session.get(url, timeout=timeout)
                response.raise_for_status()
                payload = response.json()
            except (requests.RequestException, ValueError):
                if attempt == attempts - 1:
                    raise RuntimeError("서울시 보유량 API 통신 실패") from None
                _sleep_or_stop(0.5 if realtime_request else 1.5 * (attempt + 1))
                continue

            body = payload.get(response_key, payload)
            code = body.get("RESULT", {}).get("CODE")
            if code == "INFO-200":
                return []
            if code != "INFO-000":
                raise RuntimeError(f"보유량 API 응답 오류: {code}")
            return body.get("row", [])
        raise RuntimeError("보유량 API 조회 실패")

    def filter_stations(self, rows: list) -> pd.DataFrame:
        if not rows:
            return pd.DataFrame()
        df = pd.DataFrame(rows)
        df["stationNo"] = df["stationName"].str.extract(r"^\s*(\d+)\.")[0].astype("Int64")
        df = df[df["stationNo"].isin(TARGET_STATION_IDS)].copy()
        for col in ["rackTotCnt", "parkingBikeTotCnt", "shared", "stationLatitude", "stationLongitude"]:
            df[col] = pd.to_numeric(df[col], errors="raise")
        stock = df["parkingBikeTotCnt"]
        if stock.isna().any() or not stock.ge(0).all():
            raise ValueError("보유량 결측값 또는 음수 발견")
        return df

    def collect_stations(self, service_name, response_key, station_dt=None) -> pd.DataFrame:
        collected, found_stations, seen_station_ids = [], set(), set()
        with requests.Session() as session:
            for page in range(MAX_PAGES):
                _check_shutdown()
                start = page * PAGE_SIZE + 1
                end = start + PAGE_SIZE - 1
                rows = self.request_page(session, service_name, response_key, start, end, station_dt)
                if not rows:
                    break
                page_ids = [row["stationId"] for row in rows]
                if len(page_ids) != len(set(page_ids)) or seen_station_ids.intersection(page_ids):
                    raise ValueError("중복 페이지 또는 대여소 발견")
                seen_station_ids.update(page_ids)
                stations = self.filter_stations(rows)
                if not stations.empty:
                    collected.append(stations)
                    found_stations.update(stations["stationNo"].astype(int).tolist())
                if found_stations == set(TARGET_STATION_IDS) or len(rows) < PAGE_SIZE:
                    break
                _sleep_or_stop(REQUEST_DELAY)
            else:
                raise RuntimeError("최대 페이지 조회 범위 초과")
        if not collected:
            return pd.DataFrame()
        return pd.concat(collected, ignore_index=True).sort_values("stationNo").reset_index(drop=True)

    def get_hourly_stock(self, station_dt: str) -> pd.DataFrame:
        df = self.collect_stations("bikeListHist", "getStationListHist", station_dt)
        if not df.empty:
            df["stationDt"] = df["stationDt"].astype(str)
        return df

    def get_realtime_stock(self) -> pd.DataFrame:
        df = self.collect_stations("bikeList", "rentBikeStatus")
        if not df.empty:
            df["collectedAt"] = datetime.now(KST).isoformat()
        return df


class StockDBService:
    def __init__(self, stock_service: BikeStockService):
        self.stock_service = stock_service

    def get_saved_stock_stations(self, station_dt: str) -> set[int]:
        dt_str = datetime.strptime(station_dt, "%Y%m%d%H").strftime("%Y-%m-%d %H:00:00")
        placeholders = ", ".join(["%s"] * len(TARGET_STATION_IDS))
        sql = f"""
            SELECT station_id FROM bike_hourly_history
            WHERE dt = %s AND available_bikes IS NOT NULL
              AND station_id IN ({placeholders})
        """
        conn = connect()
        try:
            with conn.cursor() as cur:
                cur.execute(sql, (dt_str, *TARGET_STATION_IDS))
                return {int(row["station_id"]) for row in cur.fetchall()}
        finally:
            conn.close()

    def collect_hourly_to_db(self, station_dt: str) -> dict:
        _check_shutdown()
        df = self.stock_service.get_hourly_stock(station_dt)
        if df.empty:
            return {
                "status": "no_data",
                "station_dt": station_dt,
                "collected_count": 0,
                "missing_stations": TARGET_STATION_IDS,
            }
        dt_str = datetime.strptime(station_dt, "%Y%m%d%H").strftime("%Y-%m-%d %H:00:00")
        db_rows = [
            (int(row["stationNo"]), dt_str, int(row["parkingBikeTotCnt"]))
            for _, row in df.iterrows()
        ]
        upsert_bike_stock(db_rows)
        found = {int(row["stationNo"]) for _, row in df.iterrows()}
        missing = sorted(set(TARGET_STATION_IDS) - found)
        return {
            "status": "success" if not missing else "partial",
            "station_dt": station_dt,
            "collected_count": len(db_rows),
            "missing_stations": missing,
        }

    def get_recovery_targets(self, hours: int = STOCK_HISTORY_SLOTS) -> list[str]:
        end_time = (datetime.now(KST) - timedelta(hours=1)).replace(
            minute=0, second=0, microsecond=0, tzinfo=None
        )
        start_time = end_time - timedelta(hours=hours - 1)
        expected_times = pd.date_range(start=start_time, end=end_time, freq="h")
        placeholders = ", ".join(["%s"] * len(TARGET_STATION_IDS))
        sql = f"""
            SELECT dt, COUNT(DISTINCT station_id) AS cnt
            FROM bike_hourly_history
            WHERE dt >= %s AND dt <= %s AND available_bikes IS NOT NULL
              AND station_id IN ({placeholders})
            GROUP BY dt
        """
        conn = connect()
        try:
            with conn.cursor() as cur:
                cur.execute(
                    sql,
                    (
                        start_time.strftime("%Y-%m-%d %H:00:00"),
                        end_time.strftime("%Y-%m-%d %H:00:00"),
                        *TARGET_STATION_IDS,
                    ),
                )
                saved_counts = {row["dt"].strftime("%Y%m%d%H"): int(row["cnt"]) for row in cur.fetchall()}
        finally:
            conn.close()
        return [
            t.strftime("%Y%m%d%H")
            for t in expected_times
            if saved_counts.get(t.strftime("%Y%m%d%H"), 0) < len(TARGET_STATION_IDS)
        ]

    async def recover_history_to_db(self, hours: int = STOCK_HISTORY_SLOTS) -> dict:
        # 복구 전체가 아니라 개별 시간대만 잠금: 정기 수집이 중간에 실행 가능.
        _check_shutdown()
        targets = await asyncio.to_thread(self.get_recovery_targets, hours)
        targets = sorted(targets, reverse=True)
        success_hours, partial_hours, failed_hours = [], [], []
        for i, station_dt in enumerate(targets, start=1):
            _check_shutdown()
            try:
                async with stock_task_lock:
                    _check_shutdown()
                    saved = await asyncio.to_thread(self.get_saved_stock_stations, station_dt)
                    if set(TARGET_STATION_IDS).issubset(saved):
                        success_hours.append(station_dt)
                        continue
                    res = await asyncio.to_thread(self.collect_hourly_to_db, station_dt)
                if res["status"] == "success":
                    success_hours.append(station_dt)
                else:
                    partial_hours.append({"stationDt": station_dt, "missing_stations": res["missing_stations"]})
                logger.info("[보유량 DB 복구 %s/%s] %s | %s", i, len(targets), station_dt, res["status"])
            except (asyncio.CancelledError, ShutdownRequested):
                raise
            except Exception as e:
                logger.exception("보유량 복구 실패: %s", station_dt)
                failed_hours.append({"stationDt": station_dt, "error": str(e)})
            await asyncio.sleep(0.2)
        _check_shutdown()
        remaining = await asyncio.to_thread(self.get_recovery_targets, hours)
        return {
            "status": "skipped" if not targets else "success" if not remaining else "partial",
            "requested_hours": len(targets),
            "success_count": len(success_hours),
            "partial_count": len(partial_hours),
            "failed_count": len(failed_hours),
            "remaining_targets_count": len(remaining),
            "failed_hours": failed_hours,
        }


def request_rent_page(session, api_key, date_str, hour, start_idx, end_idx):
    url = RENT_API_URL.format(key=api_key, start=start_idx, end=end_idx, date=date_str, hour=hour)
    last_err = None
    for attempt in range(1, MAX_RETRIES + 1):
        _check_shutdown()
        try:
            resp = session.get(url, timeout=(5, 30))
            resp.raise_for_status()
            text = resp.text.strip()
            if not text:
                raise RuntimeError(f"빈 응답 수신 (HTTP {resp.status_code})")
            if text.startswith("<"):
                if "INFO-200" in text:
                    return 0, [], "INFO-200"
                raise RuntimeError(f"비JSON 응답: {text[:150]}")
            data = resp.json()
            if "rentData" in data:
                body = data["rentData"]
                code = body.get("RESULT", {}).get("CODE", "")
                if code == "INFO-000":
                    return int(body.get("list_total_count", 0)), body.get("row", []), code
                if code == "INFO-200":
                    return 0, [], code
                raise RuntimeError(f"API 오류 [{code}]: {body.get('RESULT', {}).get('MESSAGE', '')}")
            if "RESULT" in data:
                code = data["RESULT"].get("CODE", "")
                msg = data["RESULT"].get("MESSAGE", "")
                if code == "INFO-200":
                    return 0, [], code
                if code in ("INFO-100", "ERROR-300", "ERROR-301", "ERROR-310", "ERROR-331", "ERROR-332"):
                    raise FatalAPIError(f"API 요청 실패 [{code}]: {msg}")
                raise RuntimeError(f"API 오류 [{code}]: {msg}")
            raise RuntimeError(f"예상치 못한 응답 구조: {list(data.keys())}")
        except (FatalAPIError, ShutdownRequested):
            raise
        except Exception as e:
            # HTTP exceptions may include the full Seoul API URL and its key.
            last_err = str(e).replace(api_key, "[인증키]")
            if attempt < MAX_RETRIES:
                _sleep_or_stop(1.5 * attempt)
    raise RuntimeError(f"{date_str} {hour:02d}시 조회 실패: {last_err}") from None


def fetch_rent_return_counts(date_str: str, hour: int, target_id_set: set[str]) -> dict[str, tuple[int, int]]:
    _check_shutdown()
    api_key = check_seoul_api_key()
    matched_rows = []
    with requests.Session() as session:
        total_count, rows, code = request_rent_page(session, api_key, date_str, hour, 1, PAGE_SIZE)
        # 최근 시간대의 INFO-200은 집계 지연일 수 있으므로 다음 실행에서 재시도.
        # 과거의 실제 0건 처리 방식은 유지한다.
        requested_dt = datetime.strptime(date_str, "%Y-%m-%d").replace(hour=hour, tzinfo=KST)
        if code == "INFO-200" and requested_dt >= datetime.now(KST).replace(minute=0, second=0, microsecond=0) - timedelta(hours=2):
            raise RuntimeError("최근 대여/반납 데이터 미제공(INFO-200): 다음 실행에서 재시도")
        if total_count > 0 and not rows:
            raise RuntimeError("대여/반납 API 첫 페이지 누락: 다음 실행에서 재시도")
        if total_count > 0 and rows:
            for r in rows:
                rent_id = normalize_station_id(r.get("RENT_ID"))
                rtn_id = normalize_station_id(r.get("RTN_ID"))
                if (BIKE_FILTER_MODE == "rent_only" and rent_id in target_id_set) or (
                    BIKE_FILTER_MODE != "rent_only"
                    and (rent_id in target_id_set or rtn_id in target_id_set)
                ):
                    matched_rows.append(r)
            for start_idx in range(PAGE_SIZE + 1, total_count + 1, PAGE_SIZE):
                _check_shutdown()
                end_idx = min(start_idx + PAGE_SIZE - 1, total_count)
                if REQUEST_DELAY > 0:
                    _sleep_or_stop(REQUEST_DELAY)
                _, page_rows, page_code = request_rent_page(session, api_key, date_str, hour, start_idx, end_idx)
                if page_code != "INFO-000" or len(page_rows) < end_idx - start_idx + 1:
                    raise RuntimeError("대여/반납 API 페이지 누락: 다음 실행에서 재시도")
                for r in page_rows:
                    rent_id = normalize_station_id(r.get("RENT_ID"))
                    rtn_id = normalize_station_id(r.get("RTN_ID"))
                    if (BIKE_FILTER_MODE == "rent_only" and rent_id in target_id_set) or (
                        BIKE_FILTER_MODE != "rent_only"
                        and (rent_id in target_id_set or rtn_id in target_id_set)
                    ):
                        matched_rows.append(r)

    df_matched = pd.DataFrame(matched_rows)
    if not df_matched.empty:
        dedup_cols = [c for c in ["BIKE_ID", "RENT_DT", "RENT_ID", "RTN_DT", "RTN_ID"] if c in df_matched.columns]
        df_matched = df_matched.drop_duplicates(subset=dedup_cols)

    counts = {}
    for st_id in target_id_set:
        if df_matched.empty:
            counts[st_id] = (0, 0)
        else:
            rent_cnt = int((df_matched["RENT_ID"].map(normalize_station_id) == st_id).sum())
            rtn_cnt = int((df_matched["RTN_ID"].map(normalize_station_id) == st_id).sum())
            counts[st_id] = (rent_cnt, rtn_cnt)
    return counts


def sync_rent_return_to_db(
    target_dt: datetime,
    lookback_hours: int = LOOKBACK_HOURS,
    *,
    prune_history: bool = True,
) -> dict:
    _check_shutdown()
    check_seoul_api_key()
    target_id_set = {normalize_station_id(x) for x in TARGET_STATION_IDS if normalize_station_id(x)}
    expected_cnt = len(target_id_set)
    window_start = target_dt - timedelta(hours=lookback_hours)
    required_dts = [window_start + timedelta(hours=i) for i in range(lookback_hours + 1)]

    # 보유량만 적재된 행을 대여/반납 수집 완료로 오인하지 않도록 구분.
    target_ids = sorted(int(st_id) for st_id in target_id_set)
    placeholders = ", ".join(["%s"] * len(target_ids))
    sql = f"""
        SELECT dt, COUNT(DISTINCT station_id) AS cnt
        FROM bike_hourly_history
        WHERE dt >= %s AND dt <= %s
          AND station_id IN ({placeholders})
          AND rent_count IS NOT NULL AND return_count IS NOT NULL AND net_change IS NOT NULL
        GROUP BY dt
    """
    conn = connect()
    try:
        with conn.cursor() as cur:
            cur.execute(
                sql,
                (window_start.strftime("%Y-%m-%d %H:00:00"), target_dt.strftime("%Y-%m-%d %H:00:00"), *target_ids),
            )
            completed_dts = {
                row["dt"].strftime("%Y-%m-%d %H:00:00")
                for row in cur.fetchall()
                if int(row["cnt"]) >= expected_cnt
            }
    finally:
        conn.close()

    missing_dts = [dt for dt in required_dts if dt.strftime("%Y-%m-%d %H:00:00") not in completed_dts]
    fetched_count, failed_hours = 0, []

    # 최신 데이터를 먼저 복구하여 예측에 필요한 최근 이력의 지연을 줄인다.
    for idx, dt in enumerate(reversed(missing_dts), start=1):
        _check_shutdown()
        date_str, hour = dt.strftime("%Y-%m-%d"), dt.hour
        dt_str = dt.strftime("%Y-%m-%d %H:00:00")
        try:
            counts = fetch_rent_return_counts(date_str, hour, target_id_set)
            db_rows = [
                (int(st_id), dt_str, counts[st_id][0], counts[st_id][1], counts[st_id][1] - counts[st_id][0])
                for st_id in sorted(target_id_set)
            ]
            upsert_bike_rent_return(db_rows)
            fetched_count += 1
            logger.info("  [대여/반납 DB 적재 %s/%s] %s %02d시 완료", idx, len(missing_dts), date_str, hour)
        except (FatalAPIError, ShutdownRequested):
            raise
        except Exception as e:
            logger.warning("대여/반납 수집 실패 (%s): %s", dt_str, e)
            failed_hours.append({"dt": dt_str, "error": str(e)})

    _check_shutdown()
    # 수동으로 짧은 기간을 조회할 때 기존 168시간 이력을 삭제하지 않는다.
    deleted_rows = prune_old_bike_history(window_start) if prune_history else 0
    return {
        "window_start": window_start.strftime("%Y-%m-%d %H:00:00"),
        "window_end": target_dt.strftime("%Y-%m-%d %H:00:00"),
        "missing_hours_detected": len(missing_dts),
        "newly_upserted_hours": fetched_count,
        "failed_hours_count": len(failed_hours),
        "failed_hours": failed_hours,
        "pruned_old_rows": deleted_rows,
    }


# Weather codes are display metadata from the latest successful collection.
_app_weather_codes: dict[datetime, int] = {}


def sync_openmeteo_48h_to_db(now: datetime) -> dict:
    global _app_weather_codes
    _check_shutdown()
    weather_params = {
        "latitude": OPEN_METEO_LAT,
        "longitude": OPEN_METEO_LON,
        "hourly": "temperature_2m,precipitation,wind_speed_10m,relative_humidity_2m,snowfall,weather_code",
        "wind_speed_unit": "ms",
        "timezone": "Asia/Seoul",
        "forecast_days": 3,
    }
    w_resp = requests.get(OPEN_METEO_WEATHER_URL, params=weather_params, timeout=30)
    w_resp.raise_for_status()
    w_hourly = w_resp.json()["hourly"]

    df_weather = pd.DataFrame({
        "dt": pd.to_datetime(w_hourly["time"]),
        "temperature": pd.to_numeric(w_hourly["temperature_2m"], errors="coerce"),
        "precipitation": pd.to_numeric(w_hourly["precipitation"], errors="coerce"),
        "wind_speed": pd.to_numeric(w_hourly["wind_speed_10m"], errors="coerce"),
        "humidity": pd.to_numeric(w_hourly["relative_humidity_2m"], errors="coerce"),
        "snowfall": pd.to_numeric(w_hourly["snowfall"], errors="coerce"),
    }).set_index("dt")

    _check_shutdown()
    air_params = {
        "latitude": OPEN_METEO_LAT,
        "longitude": OPEN_METEO_LON,
        "hourly": "pm10,pm2_5",
        "timezone": "Asia/Seoul",
        "forecast_days": 3,
    }
    a_resp = requests.get(OPEN_METEO_AIR_URL, params=air_params, timeout=30)
    a_resp.raise_for_status()
    a_hourly = a_resp.json()["hourly"]

    df_air = pd.DataFrame({
        "dt": pd.to_datetime(a_hourly["time"]),
        "pm10": pd.to_numeric(a_hourly["pm10"], errors="coerce"),
        "pm2_5": pd.to_numeric(a_hourly["pm2_5"], errors="coerce"),
    }).set_index("dt")

    merged = df_weather.join(df_air, how="outer").sort_index()
    start_dt = now.replace(minute=0, second=0, microsecond=0, tzinfo=None)
    target_index = pd.date_range(start=start_dt, periods=48, freq="h")
    full_index = merged.index.union(target_index).sort_values()
    interpolated = merged.reindex(full_index).interpolate(method="time").ffill().bfill().reindex(target_index)

    db_rows = [
        (
            dt_idx.strftime("%Y-%m-%d %H:00:00"),
            round(_finite_or(row["temperature"], 15.0), 2),
            max(0.0, round(_finite_or(row["precipitation"], 0.0), 2)),
            max(0.0, round(_finite_or(row["wind_speed"], 2.0), 2)),
            min(100.0, max(0.0, round(_finite_or(row["humidity"], 60.0), 2))),
            max(0.0, round(_finite_or(row["snowfall"], 0.0), 2)),
            max(0.0, round(_finite_or(row["pm10"], 30.0), 2)),
            max(0.0, round(_finite_or(row["pm2_5"], 15.0), 2)),
        )
        for dt_idx, row in interpolated.iterrows()
    ]
    _check_shutdown()
    upserted = upsert_weather_air_forecast(db_rows)
    _app_weather_codes = {
        datetime.fromisoformat(hour): int(code)
        for hour, code in zip(w_hourly["time"], w_hourly.get("weather_code") or [])
        if code is not None
    }
    return {
        "upserted_rows": upserted,
        "start_time": str(target_index[0]),
        "end_time": str(target_index[-1]),
    }


# =============================================================================
# 4. 스케줄러 작업 및 Lifespan
# =============================================================================
# 스케줄러와 Lock은 lifespan에서 현재 이벤트 루프에 맞춰 초기화한다.
scheduler: Optional[Any] = None
bike_stock_service = BikeStockService()
stock_db_service = StockDBService(bike_stock_service)

main_task_lock = asyncio.Lock()
stock_task_lock = asyncio.Lock()
recovery_task_lock = asyncio.Lock()

integrated_logs: list[dict] = []
stock_logs: list[dict] = []
scheduler_events: list[dict] = []
active_tasks: dict[str, list[dict]] = {}


def begin_task(job_id: str, entry: dict):
    entry["status"] = "waiting"
    active_tasks.setdefault(job_id, []).append(entry)
    logger.info("작업 요청: %s (%s)", job_id, entry["source"])


def start_task(entry: dict):
    entry["status"] = "running"
    entry["started_at"] = datetime.now(KST).isoformat()


def finish_task(job_id: str, entry: dict, history: list[dict]):
    entry["finished_at"] = datetime.now(KST).isoformat()
    history.append(entry)
    del history[:-50]
    entries = active_tasks.get(job_id, [])
    for i, active in enumerate(entries):
        if active is entry:
            entries.pop(i)
            break
    if not entries:
        active_tasks.pop(job_id, None)
    if entry["status"] == "cancelled" and shutdown_event.is_set():
        level = logging.INFO
    elif entry["status"] in {"error", "partial", "no_data", "cancelled"}:
        level = logging.WARNING
    else:
        level = logging.INFO
    logger.log(level, "작업 종료: %s (%s) status=%s", job_id, entry["source"], entry["status"])


def scheduler_event_listener(event):
    if event.code == EVENT_JOB_ERROR and isinstance(
        getattr(event, "exception", None), (asyncio.CancelledError, ShutdownRequested)
    ):
        return
    kind = {
        EVENT_JOB_ERROR: "error",
        EVENT_JOB_MISSED: "missed",
        EVENT_JOB_MAX_INSTANCES: "max_instances",
    }.get(event.code)
    if kind is None:
        return
    record = {"executed_at": datetime.now(KST).isoformat(), "job_id": event.job_id, "event": kind}
    if getattr(event, "exception", None):
        record["error"] = str(event.exception)
    scheduler_events.append(record)
    del scheduler_events[:-50]
    logger.warning("스케줄러 이벤트: %s", record)


async def scheduled_stock_task(trigger_source: str = "scheduler", station_dt: Optional[str] = None):
    if trigger_source == "scheduler" and shutdown_event.is_set():
        return {"status": "cancelled", "source": trigger_source}

    log_entry = {
        "executed_at": datetime.now(KST).isoformat(),
        "source": trigger_source,
        "station_dt": station_dt or get_default_stock_station_dt(),
    }
    current_task = asyncio.current_task()
    if current_task is not None:
        running_job_tasks.add(current_task)
    begin_task(STOCK_JOB_ID, log_entry)
    try:
        async with stock_task_lock:
            _check_shutdown()
            start_task(log_entry)
            # Lock 대기 중 시간이 넘어갔다면 자동 조회 대상은 최신 시각으로 갱신.
            target = station_dt or get_default_stock_station_dt()
            log_entry["station_dt"] = target
            saved_stations = await asyncio.to_thread(stock_db_service.get_saved_stock_stations, target)
            if set(TARGET_STATION_IDS).issubset(saved_stations):
                log_entry["status"] = "skipped"
                log_entry["saved_count"] = len(set(TARGET_STATION_IDS) & saved_stations)
            else:
                log_entry.update(await asyncio.to_thread(stock_db_service.collect_hourly_to_db, target))
    except (asyncio.CancelledError, ShutdownRequested) as exc:
        log_entry["status"] = "cancelled"
        if isinstance(exc, asyncio.CancelledError) and not (trigger_source == "scheduler" and shutdown_event.is_set()):
            raise
    except Exception as e:
        log_entry.update(status="error", error=str(e))
        logger.exception("보유량 수집 실패")
    finally:
        if current_task is not None:
            running_job_tasks.discard(current_task)
        finish_task(STOCK_JOB_ID, log_entry, stock_logs)
    return log_entry


async def scheduled_recovery_task(trigger_source: str = "scheduler", hours: int = STOCK_HISTORY_SLOTS):
    if trigger_source == "scheduler" and shutdown_event.is_set():
        return {"status": "cancelled", "source": trigger_source}

    log_entry = {
        "executed_at": datetime.now(KST).isoformat(),
        "source": trigger_source,
        "task_type": "recovery",
        "recovery_hours": hours,
    }
    current_task = asyncio.current_task()
    if current_task is not None:
        running_job_tasks.add(current_task)
    begin_task(RECOVERY_JOB_ID, log_entry)
    try:
        # 수동/자동 복구끼리는 직렬화하되 정기 수집은 막지 않는다.
        async with recovery_task_lock:
            _check_shutdown()
            start_task(log_entry)
            log_entry.update(await stock_db_service.recover_history_to_db(hours))
    except (asyncio.CancelledError, ShutdownRequested) as exc:
        log_entry["status"] = "cancelled"
        if isinstance(exc, asyncio.CancelledError) and not (trigger_source == "scheduler" and shutdown_event.is_set()):
            raise
    except Exception as e:
        log_entry.update(status="error", error=str(e))
        logger.exception("보유량 복구 실패")
    finally:
        if current_task is not None:
            running_job_tasks.discard(current_task)
        finish_task(RECOVERY_JOB_ID, log_entry, stock_logs)
    return log_entry


async def scheduled_integrated_task(
    trigger_source: str = "scheduler",
    date_str: Optional[str] = None,
    hour: Optional[int] = None,
    lookback_hours: int = LOOKBACK_HOURS,
):
    if trigger_source == "scheduler" and shutdown_event.is_set():
        return {"status": "cancelled", "source": trigger_source}

    log_entry = {
        "executed_at": datetime.now(KST).strftime("%Y-%m-%d %H:%M:%S"),
        "source": trigger_source,
        "lookback_hours": lookback_hours,
        "results": {},
    }
    current_task = asyncio.current_task()
    if current_task is not None:
        running_job_tasks.add(current_task)
    begin_task(INTEGRATED_JOB_ID, log_entry)

    async def run_component(name, func, *args, **kwargs):
        try:
            _check_shutdown()
            result = await asyncio.to_thread(func, *args, **kwargs)
            log_entry["results"][name] = result
            if result.get("failed_hours_count", 0):
                logger.warning("%s: %s개 시간대 수집 실패", name, result["failed_hours_count"])
        except (asyncio.CancelledError, ShutdownRequested):
            log_entry["results"][name] = {"status": "cancelled"}
            raise
        except Exception as e:
            log_entry["results"][name] = {"error": str(e)}
            logger.exception("통합 수집 실패: %s", name)

    try:
        async with main_task_lock:
            _check_shutdown()
            start_task(log_entry)
            now = datetime.now(KST)
            default_dt = get_default_target_dt(now)
            if date_str:
                parsed_date = datetime.strptime(date_str, "%Y-%m-%d")
                target_bike_dt = parsed_date.replace(
                    hour=hour if hour is not None else default_dt.hour,
                    minute=0,
                    second=0,
                    microsecond=0,
                )
            elif hour is not None:
                target_bike_dt = default_dt.replace(hour=hour)
            else:
                target_bike_dt = default_dt
            log_entry["bike_window_end"] = target_bike_dt.strftime("%Y-%m-%d %H:00:00")
            # 서로 다른 테이블에 쓰는 독립 수집을 병렬 실행: 한쪽 장애가 다른 쪽을 지연시키지 않음.
            await asyncio.gather(
                run_component(
                    "bike_hourly_history",
                    sync_rent_return_to_db,
                    target_bike_dt,
                    lookback_hours,
                    prune_history=trigger_source == "scheduler",
                ),
                run_component("weather_air_forecast", sync_openmeteo_48h_to_db, now),
            )
            results = list(log_entry["results"].values())
            errors = sum("error" in result for result in results)
            incomplete = any(result.get("failed_hours_count", 0) for result in results)
            log_entry["status"] = "error" if errors == len(results) else "partial" if errors or incomplete else "success"
    except (asyncio.CancelledError, ShutdownRequested) as exc:
        log_entry["status"] = "cancelled"
        if isinstance(exc, asyncio.CancelledError) and not (trigger_source == "scheduler" and shutdown_event.is_set()):
            raise
    except Exception as e:
        log_entry.update(status="error", error=str(e))
        logger.exception("통합 작업 실패")
    finally:
        if current_task is not None:
            running_job_tasks.discard(current_task)
        finish_task(INTEGRATED_JOB_ID, log_entry, integrated_logs)
    return log_entry


@asynccontextmanager
async def lifespan(app: FastAPI):
    global scheduler, snapshot, main_task_lock, stock_task_lock, recovery_task_lock
    main_task_lock = asyncio.Lock()
    stock_task_lock = asyncio.Lock()
    recovery_task_lock = asyncio.Lock()
    # 예측 모델 프리로드 오류가 수집 서버의 시작까지 차단하지 않게 한다.
    try:
        loaded_ids = await asyncio.to_thread(predictor_registry.preload_all)
        logger.info("프리로드된 정거장 예측 모델: %s", loaded_ids)
    except Exception:
        logger.exception("예측 모델 프리로드 실패: 수집 스케줄러는 계속 시작합니다.")

    if DATA_MODE == "snapshot":
        snapshot = BikeSnapshot(DATA_DIR)
    # Predictions use many small feature batches. Keep native model pools bounded.
    with threadpool_limits(limits=2):
        if snapshot is not None:
            try:
                yield
            finally:
                snapshot.close()
                snapshot = None
            return

        async with collect_on_schedule():
            yield


@asynccontextmanager
async def collect_on_schedule():
    global scheduler
    shutdown_event.clear()
    scheduler = AsyncIOScheduler(timezone=KST, event_loop=asyncio.get_running_loop())
    scheduler.add_listener(scheduler_event_listener, EVENT_JOB_ERROR | EVENT_JOB_MISSED | EVENT_JOB_MAX_INSTANCES)

    base_start = datetime.now(KST)
    # 기동 시 동시 API/DB 버스트 방지 및 대여·반납 우선 적재를 위한 소폭 시차 배치
    job_specs = (
        (scheduled_integrated_task, INTEGRATED_JOB_ID, JOB_INTERVAL_MINUTES, 1, {"trigger_source": "scheduler"}),
        (scheduled_stock_task, STOCK_JOB_ID, JOB_INTERVAL_MINUTES, 3, {"trigger_source": "scheduler"}),
        (scheduled_recovery_task, RECOVERY_JOB_ID, RECOVERY_INTERVAL_MINUTES, 6, {"trigger_source": "scheduler", "hours": STOCK_HISTORY_SLOTS}),
    )
    for func, job_id, interval, delay_sec, kwargs in job_specs:
        scheduler.add_job(
            func,
            trigger="interval",
            minutes=interval,
            id=job_id,
            replace_existing=True,
            max_instances=1,
            coalesce=True,
            misfire_grace_time=300,
            next_run_time=base_start + timedelta(seconds=delay_sec),
            kwargs=kwargs,
        )
    scheduler.start()
    logger.info("스케줄러 시작: 통합/보유량 %s분, 복구 %s분", JOB_INTERVAL_MINUTES, RECOVERY_INTERVAL_MINUTES)
    try:
        yield
    finally:
        shutdown_event.set()
        if scheduler is not None and scheduler.running:
            scheduler.shutdown(wait=False)
        pending = [t for t in list(running_job_tasks) if not t.done()]
        for t in pending:
            t.cancel()
        if pending:
            await asyncio.gather(*pending, return_exceptions=True)
        # APScheduler 3.x의 AsyncIO shutdown 콜백이 실행될 기회를 부여.
        await asyncio.sleep(0)
        scheduler = None
        logger.info("스케줄러 종료")


app = FastAPI(title="Seoul Bike Hybrid Forecast & Scheduler Server", lifespan=lifespan)


def require_live_collection():
    if DATA_MODE == "snapshot":
        raise HTTPException(503, "기록 데이터 모드에서는 실시간 수집을 실행할 수 없습니다.")


def load_station_catalog():
    catalog = {}
    for row in sorted(stock_rows(DATA_DIR), key=lambda row: row["stationDt"]):
        station_id = int(row["stationNo"])
        if station_id in TARGET_STATION_IDS:
            catalog[station_id] = {
                "station_id": station_id,
                "name": re.sub(r"^\s*\d+\.\s*", "", row["stationName"]),
                "capacity": int(row["rackTotCnt"]),
                "latitude": float(row["stationLatitude"]),
                "longitude": float(row["stationLongitude"]),
            }
    return catalog


station_catalog = load_station_catalog()
stations_lock = Lock()
realtime_data = {}
realtime_expires_at = 0.0


def cached_realtime_stock():
    global realtime_data, realtime_expires_at
    with stations_lock:
        if time.monotonic() >= realtime_expires_at:
            try:
                records = dataframe_to_records(bike_stock_service.get_realtime_stock())
                realtime_data = {int(row["stationNo"]): row for row in records}
                realtime_expires_at = time.monotonic() + 60
            except Exception:
                logger.warning("실시간 재고 조회 실패. 최근 정시 실측 재고를 사용합니다.")
                realtime_data = {}
                realtime_expires_at = time.monotonic() + 20
        return realtime_data


def latest_station_observations(now):
    placeholders = ", ".join(["%s"] * len(TARGET_STATION_IDS))
    with closing(connect()) as connection, connection.cursor() as cursor:
        cursor.execute(
            f"""SELECT h.station_id, h.dt, h.available_bikes
                FROM bike_hourly_history h
                JOIN (
                    SELECT station_id, MAX(dt) AS dt FROM bike_hourly_history
                    WHERE station_id IN ({placeholders}) AND dt <= %s
                      AND available_bikes IS NOT NULL AND available_bikes >= 0
                    GROUP BY station_id
                ) latest ON h.station_id = latest.station_id AND h.dt = latest.dt""",
            (*TARGET_STATION_IDS, sql_time(now)),
        )
        return {int(row["station_id"]): row for row in cursor.fetchall()}


def list_app_stations():
    now = forecast_clock()
    observations = {}
    realtime = cached_realtime_stock() if DATA_MODE == "live" and SEOUL_API_KEY else {}
    if any(station_id not in realtime for station_id in station_catalog):
        try:
            observations = latest_station_observations(now)
        except Exception:
            logger.exception("앱용 최근 관측 재고 조회 실패")
    result = []
    for station_id, station in sorted(station_catalog.items()):
        if station_id in realtime:
            row = realtime[station_id]
            name = re.sub(r"^\s*\d+\.\s*", "", row["stationName"])
            result.append({
                **station,
                "name": name,
                "available_bikes": int(row["parkingBikeTotCnt"]),
                "capacity": int(row["rackTotCnt"]),
                "latitude": row.get("stationLatitude") or station["latitude"],
                "longitude": row.get("stationLongitude") or station["longitude"],
                "observed_at": row["collectedAt"],
                "stock_source": "realtime",
            })
            continue
        row = observations.get(station_id)
        result.append({
            **station,
            "available_bikes": int(row["available_bikes"]) if row else None,
            "observed_at": pd.Timestamp(row["dt"]).tz_localize(KST).isoformat() if row else None,
            "stock_source": ("snapshot" if DATA_MODE == "snapshot" else "hourly") if row else "unavailable",
        })
    return {"source": DATA_MODE, "stations": result}


def _raise_for_forecast_exception(exc: Exception, prefix: str) -> None:
    if isinstance(exc, HTTPException):
        raise exc
    if isinstance(exc, ForecastError):
        raise HTTPException(status_code=exc.status_code, detail=exc.detail) from None
    # 모듈별 자체 ForecastError 호환 처리
    status_code = getattr(exc, "status_code", None)
    if isinstance(status_code, int) and 400 <= status_code < 600:
        raise HTTPException(status_code=status_code, detail=getattr(exc, "detail", str(exc))) from None
    if isinstance(exc, ValueError):
        raise HTTPException(status_code=400, detail=f"잘못된 입력 형식: {exc}") from None
    raise HTTPException(status_code=500, detail=f"{prefix}: {exc}") from None


@app.get("/app/stations", tags=["앱"])
def get_app_stations():
    return list_app_stations()


@app.get("/admin/hourly-demand", tags=["관리자 앱"])
def get_admin_hourly_demand():
    """최근 7일의 실측 대여·반납을 대여소·평일/주말·이용 시간별로 요약합니다."""
    end = forecast_clock().replace(minute=0, second=0, microsecond=0, tzinfo=None)
    start = end - timedelta(days=7)
    station_ids = tuple(station_catalog)
    if not station_ids:
        return {"profiles": []}
    placeholders = ", ".join(["%s"] * len(station_ids))
    with closing(connect()) as connection, connection.cursor() as cursor:
        cursor.execute(
            f"""
            SELECT station_id, dt, rent_count, return_count
            FROM bike_hourly_history
            WHERE station_id IN ({placeholders}) AND dt >= %s AND dt < %s
              AND rent_count >= 0 AND return_count >= 0
            """,
            (*station_ids, start.isoformat(sep=" "), end.isoformat(sep=" ")),
        )
        rows = cursor.fetchall()

    buckets = {}
    for row in rows:
        dt = pd.Timestamp(row["dt"])
        key = int(row["station_id"]), dt.dayofweek >= 5, dt.hour
        totals = buckets.setdefault(key, [0, 0, 0])
        totals[0] += int(row["rent_count"])
        totals[1] += int(row["return_count"])
        totals[2] += 1
    return {"profiles": [
        {
            "station_id": station_id,
            "weekend": weekend,
            "hour": hour,
            "average_rentals": rentals / samples,
            "average_returns": returns / samples,
            "samples": samples,
        }
        for (station_id, weekend, hour), (rentals, returns, samples) in sorted(buckets.items())
    ]}


@app.get("/app/weather", tags=["앱"])
def get_app_weather():
    """송파 지역의 저장된 시간별 예보와 표시용 날씨 코드를 반환합니다."""
    start = forecast_clock().replace(minute=0, second=0, microsecond=0, tzinfo=None)
    end = start + timedelta(hours=48)
    with closing(connect()) as connection, connection.cursor() as cursor:
        cursor.execute(
            """
            SELECT dt, temperature, precipitation, wind_speed, humidity, snowfall
            FROM weather_air_forecast
            WHERE dt >= %s AND dt < %s
            ORDER BY dt
            """,
            (start.isoformat(sep=" "), end.isoformat(sep=" ")),
        )
        rows = cursor.fetchall()

    codes = _app_weather_codes if snapshot is None else {}
    hours = []
    for row in rows:
        dt = pd.Timestamp(row["dt"]).to_pydatetime()
        hours.append({
            "target_at": dt.replace(tzinfo=KST).isoformat(),
            "weather_code": codes.get(dt),
            **{
                field: float(row[field]) if row[field] is not None else None
                for field in ("temperature", "precipitation", "wind_speed", "humidity", "snowfall")
            },
        })
    return {"hours": hours}


@app.get("/app/stations/{station_id}/predictions", tags=["앱"])
def get_app_predictions(
    station_id: int,
    hours: int = Query(48, ge=1, le=48),
    hour: int | None = Query(None, ge=1, le=48),
):
    if station_id not in station_catalog:
        raise HTTPException(404, "등록되지 않은 대여소입니다.")
    try:
        predictor = predictor_registry.get_predictor(station_id)
        return build_predictions(predictor, connect, forecast_clock(), hours, hour, DATA_MODE)
    except HTTPException:
        raise
    except Exception as error:
        status_code = getattr(error, "status_code", None)
        if isinstance(status_code, int) and 400 <= status_code < 600:
            raise HTTPException(status_code, getattr(error, "detail", str(error))) from None
        logger.exception("정거장 %s 예측 추론 실패", station_id)
        raise HTTPException(503, "예측 모델 또는 입력 데이터를 사용할 수 없습니다.") from None


# =============================================================================
# 5. 하이브리드 예측 API 엔드포인트
# =============================================================================
@app.get(
    "/predict/{station_id}",
    tags=["따릉이 수요/재고 예측"],
    summary="정거장별 전용 모델을 이용한 이용가능대수 예측 (최대 48h)",
)
async def predict_station_bikes(
    station_id: int,
    target_dt: str = Query(
        ...,
        description="예측 대상 시각 (예: 2026-12-10 18:00:00 또는 ISO-8601 형식)",
        examples=["2026-12-10 18:00:00"],
    ),
):
    predictor = await asyncio.to_thread(predictor_registry.get_predictor, station_id)
    try:
        now = forecast_clock() if snapshot is not None else None
        return await asyncio.to_thread(predictor.predict, target_dt, connect, now)
    except Exception as e:
        _raise_for_forecast_exception(e, "예측 추론 중 오류 발생")


@app.get(
    "/stations/{station_id}/forecast",
    tags=["따릉이 수요/재고 예측"],
    summary="1297 명세 기반 예측 (strict=true 시 원점 실측 기상·72h 이력 필수)",
)
async def forecast_station_1297(
    station_id: int,
    target_at: str = Query(
        ...,
        description="시간대 오프셋 포함 ISO 8601 정시 (예: 2026-12-10T18:00:00+09:00)",
        examples=["2026-12-10T18:00:00+09:00"],
    ),
    strict: bool = Query(
        True,
        description="True: 명세 엄격 모드(관측 기상 미존재 시 503), False: 2-테이블 DB 호환 폴백 모드",
    ),
):
    if station_id != 1297:
        raise HTTPException(
            status_code=404,
            detail="이 명세 전용 경로는 1297만 지원합니다. 다른 정거장은 /predict/{station_id} 사용",
        )
    try:
        ts = pd.Timestamp(target_at)
        if pd.isna(ts) or ts.tzinfo is None:
            raise ValueError("시간대 오프셋 필요")
    except (ValueError, TypeError, OverflowError):
        raise HTTPException(
            status_code=422,
            detail="target_at은 시간대 오프셋 포함 ISO 8601 정시여야 합니다.",
        ) from None

    predictor = await asyncio.to_thread(predictor_registry.get_predictor, station_id)
    try:
        now = forecast_clock() if snapshot is not None else None
        result = await asyncio.to_thread(call_predict_with_strict, predictor, target_at, connect, strict, now)
        fields = (
            "station_id",
            "target_at",
            "origin_at",
            "as_of_at",
            "horizon_hours",
            "predicted_available_bikes",
            "model_version",
            "input_status",
        )
        return {key: result[key] for key in fields}
    except Exception as e:
        _raise_for_forecast_exception(e, "1297 예측 추론 중 오류")


@app.get(
    "/models/status",
    tags=["따릉이 수요/재고 예측"],
    summary="로드된 정거장 모델 및 models/ 디렉토리 내 가용 정거장 확인",
)
async def get_models_status():
    return {
        "models_dir": str(MODELS_DIR),
        "available_stations_on_disk": predictor_registry.discover_available_stations(),
        "loaded_stations_in_memory": predictor_registry.loaded_stations(),
        "load_errors": predictor_registry.load_errors(),
    }


# =============================================================================
# 6. 기존 DB 수집 / 보유량 관리 엔드포인트
# =============================================================================
@app.post("/tasks/run-now", tags=["통합 DB 수집"], summary="대여/반납(168h) + Open-Meteo(48h) DB 수동 적재")
async def trigger_integrated_manually(
    date_str: Optional[str] = Query(None, description="기준 날짜 (YYYY-MM-DD)"),
    hour: Optional[int] = Query(None, ge=0, le=23, description="기준 시간 (0~23)"),
    lookback_hours: int = Query(LOOKBACK_HOURS, ge=0, le=168),
):
    require_live_collection()
    if date_str is not None:
        try:
            if datetime.strptime(date_str, "%Y-%m-%d").strftime("%Y-%m-%d") != date_str:
                raise ValueError()
        except ValueError:
            raise HTTPException(status_code=400, detail="날짜는 YYYY-MM-DD 형식이어야 합니다.") from None
    result = await scheduled_integrated_task("manual", date_str, hour, lookback_hours)
    return {"message": "수동 DB 적재 완료", "result": result}


@app.get("/tasks/status", tags=["통합 DB 수집"], summary="전체 스케줄러 상태 및 최근 실행 이력 조회")
async def get_integrated_status():
    def job_info(job_id: str):
        job = scheduler.get_job(job_id) if scheduler is not None else None
        entries = active_tasks.get(job_id, [])
        return {
            "job_id": job_id,
            "registered": job is not None,
            "next_run_time": job.next_run_time.isoformat() if job and getattr(job, "next_run_time", None) else None,
            "active_count": len(entries),
            "active_tasks": entries,
        }

    return {
        "scheduler_running": bool(scheduler is not None and scheduler.running),
        "jobs": {
            "integrated": job_info(INTEGRATED_JOB_ID),
            "stock": job_info(STOCK_JOB_ID),
            "recovery": job_info(RECOVERY_JOB_ID),
        },
        "recent_integrated_logs": integrated_logs[::-1],
        "recent_stock_logs": stock_logs[::-1],
        "recent_scheduler_events": scheduler_events[::-1],
    }


@app.post("/stock-tasks/run-now", tags=["보유량 DB 관리"], summary="실제 보유량 DB 수집 수동 실행")
async def run_stock_task_manually(station_dt: Optional[str] = Query(None, description="YYYYMMDDHH")):
    require_live_collection()
    if station_dt is not None:
        validate_station_dt(station_dt)
    result = await scheduled_stock_task("manual", station_dt)
    if result["status"] == "error":
        raise HTTPException(status_code=502, detail=result)
    return result


@app.post("/stock-tasks/recover-now", tags=["보유량 DB 관리"], summary="DB 내 누락 보유량 수동 복구")
async def recover_stock_history_manually(hours: int = Query(STOCK_HISTORY_SLOTS, ge=1, le=STOCK_HISTORY_SLOTS)):
    require_live_collection()
    result = await scheduled_recovery_task("manual", hours)
    if result["status"] == "error":
        raise HTTPException(status_code=502, detail=result)
    return result


@app.get("/bike-stock/hourly", tags=["따릉이 보유량 조회"], summary="전체 담당 대여소 시간별 보유량 API 조회")
async def get_hourly_stock(station_dt: Optional[str] = Query(None, description="YYYYMMDDHH")):
    require_live_collection()
    query_time = station_dt or get_default_stock_station_dt()
    validate_station_dt(query_time)
    try:
        df = await asyncio.to_thread(bike_stock_service.get_hourly_stock, query_time)
    except Exception:
        raise HTTPException(status_code=502, detail="시간별 보유량 API 조회 실패") from None
    records = dataframe_to_records(df)
    found_stations = {row["stationNo"] for row in records}
    missing_stations = sorted(set(TARGET_STATION_IDS) - found_stations)
    return {
        "status": "success" if not missing_stations else "partial" if records else "no_data",
        "station_dt": query_time,
        "count": len(records),
        "missing_stations": missing_stations,
        "data": records,
    }


@app.get("/bike-stock/realtime", tags=["따릉이 보유량 조회"], summary="전체 담당 대여소 실시간 보유량 API 조회")
async def get_realtime_stock():
    require_live_collection()
    try:
        df = await asyncio.to_thread(bike_stock_service.get_realtime_stock)
    except Exception:
        raise HTTPException(status_code=502, detail="실시간 보유량 API 조회 실패") from None
    records = dataframe_to_records(df)
    found_stations = {row["stationNo"] for row in records}
    missing_stations = sorted(set(TARGET_STATION_IDS) - found_stations)
    return {
        "status": "success" if not missing_stations else "partial" if records else "no_data",
        "count": len(records),
        "missing_stations": missing_stations,
        "data": records,
    }
