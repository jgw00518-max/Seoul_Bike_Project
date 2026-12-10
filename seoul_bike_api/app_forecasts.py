"""Normalize station models to the series contract consumed by the Flutter apps."""
import math
from contextlib import closing
from datetime import timedelta
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

from model_4457 import ForecastError
from snapshot import sql_time

KST = ZoneInfo("Asia/Seoul")


class PredictionSession:
    """Let legacy model readers share a request's database snapshot."""

    def __init__(self, connection):
        self.cursor = connection.cursor

    def close(self):
        pass  # The series owns the connection.


def observed_history(connection, station_id, as_of):
    end = as_of.replace(tzinfo=None, minute=0, second=0, microsecond=0)
    with connection.cursor() as cursor:
        cursor.execute(
            """SELECT MAX(dt) AS origin FROM bike_hourly_history
               WHERE station_id = %s AND dt <= %s
                 AND available_bikes IS NOT NULL AND available_bikes >= 0""",
            (station_id, sql_time(end)),
        )
        value = cursor.fetchone()["origin"]
        if value is None:
            raise ForecastError(503, "이 대여소의 실측 재고 이력이 아직 없습니다.")
        origin = pd.Timestamp(value).to_pydatetime()
        cursor.execute(
            """SELECT dt, available_bikes FROM bike_hourly_history
               WHERE station_id = %s AND dt BETWEEN %s AND %s
                 AND available_bikes IS NOT NULL AND available_bikes >= 0""",
            (station_id, sql_time(origin - timedelta(hours=168)), sql_time(origin)),
        )
        history = {
            pd.Timestamp(row["dt"]).to_pydatetime(): float(row["available_bikes"])
            for row in cursor.fetchall()
        }
    return origin, history


def uncertainty(result, prediction, hour, history):
    low, high = result.get("lower_bound"), result.get("upper_bound")
    if low is not None and high is not None and math.isfinite(low) and math.isfinite(high) and low <= high:
        return {
            "lower": low,
            "upper": high,
            "method": "model_interval",
            "nominal_coverage": result.get("nominal_coverage"),
        }
    lag = timedelta(hours=hour)
    changes = [abs(stock - history[t - lag]) for t, stock in history.items() if t - lag in history]
    if len(changes) < 24:
        return None
    radius = float(np.quantile(changes, 0.9))
    return {
        "lower": round(max(0, prediction - radius), 2),
        "upper": round(prediction + radius, 2),
        "method": "historical_variation",
        "sample_count": len(changes),
    }


def build_predictions(predictor, connect, now, hours, single_hour, source):
    station_id = predictor.station_id
    requested = [single_hour] if single_hour is not None else list(range(1, hours + 1))
    supported = getattr(predictor, "supported_horizons", range(1, 49))
    if single_hour is not None and single_hour not in supported:
        raise ForecastError(422, "이 모델은 요청한 예측 간격을 지원하지 않습니다.")
    requested = [hour for hour in requested if hour in supported]

    with closing(connect()) as connection:
        session = PredictionSession(connection)
        origin, history = observed_history(session, station_id, now)
        if not requested:
            raise ForecastError(422, "이 모델은 요청한 예측 간격을 지원하지 않습니다.")
        forecasts = {}
        if single_hour is None and hasattr(predictor, "predict_series"):
            forecasts = {
                row["horizon_h"]: row
                for row in predictor.predict_series(origin + timedelta(hours=requested[-1]), lambda: session, now)
            }
        points = []
        for hour in requested:
            target = origin + timedelta(hours=hour)
            result = forecasts.get(hour)
            if result is None:
                result = predictor.predict(target, lambda: session, now)
            if pd.Timestamp(result["base_dt"]) != pd.Timestamp(origin) or result["horizon_h"] != hour:
                raise ForecastError(503, "실측 기준이 변경되었습니다. 예측을 다시 요청하세요.")
            value = float(result["predicted_bikes"])
            if not math.isfinite(value) or value < 0:
                raise ForecastError(503, "모델이 유효한 대여가능대수를 반환하지 않았습니다.")
            state = result.get("input_status")
            if isinstance(state, dict):
                state = state.get("state")
            points.append({
                "hour": hour,
                "target_at": target.replace(tzinfo=KST).isoformat(),
                "available_bikes": value,
                "interval": uncertainty(result, value, hour, history),
                "degraded": bool(
                    result.get("fallback_mode") or result.get("is_stale")
                    or result.get("data_quality") == "degraded" or state == "degraded"
                    or result.get("imputed_history_hours", 0)
                ),
            })

    return {
        "station_id": station_id,
        "origin_at": origin.replace(tzinfo=KST).isoformat(),
        "as_of_at": now.isoformat(),
        "source": source,
        "predictions": points,
    }
