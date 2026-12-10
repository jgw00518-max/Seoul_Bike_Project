from __future__ import annotations

import math
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Optional
from zoneinfo import ZoneInfo

import joblib
import numpy as np
import pandas as pd

try:
    from model_4457 import ForecastError
except Exception:
    class ForecastError(Exception):
        def __init__(self, status_code: int, detail: str):
            super().__init__(detail)
            self.status_code = int(status_code)
            self.detail = str(detail)


KST = ZoneInfo("Asia/Seoul")

WINTER_MONTHS = frozenset({1, 2, 3, 4, 10, 11, 12})

PRIMARY_FEATURES: list[str] = (
    ["대상_일"]
    + [f"대상_월_{m}" for m in range(2, 13)]
    + [f"대상_시_{hr}" for hr in range(1, 24)]
    + [f"대상_요일_{wd}" for wd in range(1, 7)]
    + [
        "기준시각_기온(°C)",
        "기준시각_강수량(mm)",
        "기준시각_풍속(m/s)",
        "기준시각_습도(%)",
        "기준시각_적설(cm)",
        "기준시각_체감온도",
        "기준시각_미세먼지(PM10)",
        "기준시각_초미세먼지(PM25)",
        "현재잔여대수",
        "24시간전잔여대수",
        "3일전잔여대수",
        "최근24시간평균",
        "최근3일평균",
        "최근3일최소",
        "최근3일최대",
        "최근1시간변화량",
        "최근24시간변화량",
        "최근3일관측수",
        "대상_1주전동일시간잔여대수",
    ]
)

RESIDUAL_FEATURES: list[str] = PRIMARY_FEATURES + ["1차예측잔여대수"]


def _safe_float(val: Any, default: float = np.nan) -> float:
    if val is None or isinstance(val, bool):
        return default
    if isinstance(val, str) and not val.strip():
        return default
    try:
        f = float(val)
        return f if math.isfinite(f) else default
    except (TypeError, ValueError):
        return default


def _safe_non_neg(val: Any) -> float:
    f = _safe_float(val, np.nan)
    return f if (math.isfinite(f) and f >= 0.0) else np.nan


def _safe_humidity(val: Any) -> float:
    f = _safe_float(val, np.nan)
    return f if (math.isfinite(f) and 0.0 <= f <= 100.0) else np.nan


def _calc_winter_apparent_temp(temp_c: float, wind_mps: float) -> float:
    """10~4월 겨울 체감온도 공식 (기온 또는 풍속 결측 시 NaN 유지)"""
    if not (math.isfinite(temp_c) and math.isfinite(wind_mps)) or wind_mps < 0.0:
        return np.nan
    if temp_c <= 10.0 and wind_mps >= 1.3:
        v_kmh = wind_mps * 3.6
        val = (
            13.12
            + 0.6215 * temp_c
            - 11.37 * (v_kmh ** 0.16)
            + 0.3965 * temp_c * (v_kmh ** 0.16)
        )
    else:
        val = temp_c
    return round(float(val), 1)


def _extract_mysql_errno(exc: Exception) -> Optional[int]:
    args = getattr(exc, "args", ())
    if args and isinstance(args[0], int):
        return args[0]
    return None


class Station1297Predictor:
    """1297번(석촌호수교차로 동호 팔각정 앞) h=1~48 독립 1차+잔차 HGB 직접 예측기"""

    def __init__(
        self,
        models_dir: str | Path = "models",
        station_id: int = 1297,
        weather_obs_table: str = "weather_air_observation",
        strict_mode: bool = False,
        max_stale_hours: int = 6,
    ):
        self.station_id = int(station_id)
        self.models_dir = Path(models_dir)
        self.weather_obs_table = weather_obs_table
        self.strict_mode = bool(strict_mode)
        self.max_stale_hours = int(max_stale_hours)

        self.artifact_path = self._resolve_artifact_path()
        try:
            bundle = joblib.load(self.artifact_path)
        except Exception as exc:
            raise RuntimeError(f"1297번 모델 번들 로드 실패({self.artifact_path}): {exc}") from exc

        if not isinstance(bundle, dict) or not isinstance(bundle.get("models"), dict):
            raise ValueError(f"1297번 모델 번들 구조가 올바르지 않습니다: {self.artifact_path}")

        self.bundle: dict[str, Any] = bundle
        self.model_version: str = str(bundle.get("model_version") or "1297_final_v1")
        self.feature_columns: list[str] = list(bundle.get("feature_columns") or PRIMARY_FEATURES)
        self.residual_feature_columns: list[str] = list(
            bundle.get("residual_feature_columns") or RESIDUAL_FEATURES
        )

        # horizon 키를 int로 정규화하고 1~48 모델 쌍 검증
        raw_models: dict[Any, Any] = bundle["models"]
        self.models: dict[int, dict[str, Any]] = {}
        for k, v in raw_models.items():
            try:
                h_int = int(k)
            except (TypeError, ValueError):
                continue
            if isinstance(v, dict) and "primary_model" in v and "residual_model" in v:
                self.models[h_int] = v

        missing_h = [h for h in range(1, 49) if h not in self.models]
        if missing_h:
            raise ValueError(f"1297번 번들에 누락된 horizon 모델이 있습니다: {missing_h[:10]}")
        if len(self.feature_columns) != 60 or len(self.residual_feature_columns) != 61:
            raise ValueError(
                f"1297번 피처 개수 불일치: primary={len(self.feature_columns)}, "
                f"residual={len(self.residual_feature_columns)}"
            )

    def _resolve_artifact_path(self) -> Path:
        candidates = [
            self.models_dir / f"station_{self.station_id}_residual_full_23_24.joblib",
            self.models_dir / f"station_{self.station_id}_residual.joblib",
            self.models_dir / f"station_{self.station_id}.joblib",
        ]
        for p in candidates:
            if p.exists():
                return p
        raise FileNotFoundError(
            f"정거장 {self.station_id} 모델 파일을 찾을 수 없습니다: {[str(c) for c in candidates]}"
        )

    @staticmethod
    def _parse_hourly_kst(dt_input: datetime | str) -> pd.Timestamp:
        try:
            ts = pd.Timestamp(dt_input)
        except Exception as exc:
            raise ForecastError(422, f"유효하지 않은 시각 형식입니다: {dt_input}") from exc
        if pd.isna(ts):
            raise ForecastError(422, f"유효하지 않은 시각 형식입니다: {dt_input}")
        if ts.tzinfo is not None:
            ts = ts.tz_convert("Asia/Seoul").tz_localize(None)
        if ts.minute != 0 or ts.second != 0 or ts.microsecond != 0 or ts.nanosecond != 0:
            raise ForecastError(422, f"정시(HH:00:00)만 예측 요청할 수 있습니다: {dt_input}")
        return ts.floor("h")

    def _resolve_origin_dt(
        self,
        conn_factory: Callable,
        current_hour: pd.Timestamp,
        as_of_naive: pd.Timestamp,
    ) -> Optional[pd.Timestamp]:
        sql = """
            SELECT MAX(dt) AS max_dt
            FROM bike_hourly_history
            WHERE station_id = %s
              AND dt <= %s
              AND available_bikes IS NOT NULL
              AND available_bikes >= 0
        """
        conn = None
        try:
            conn = conn_factory()
            with conn.cursor() as cur:
                cur.execute(sql, (self.station_id, current_hour.strftime("%Y-%m-%d %H:00:00")))
                row = cur.fetchone()
                if not row:
                    return None
                val = row["max_dt"] if isinstance(row, dict) else row[0]
                if val is None:
                    return None
                return pd.Timestamp(val).tz_localize(None).floor("h")
        except ForecastError:
            raise
        except Exception as exc:
            raise ForecastError(503, f"DB 기준 시각 조회 오류: {exc}") from exc
        finally:
            if conn is not None:
                try:
                    conn.close()
                except Exception:
                    pass

    def _fetch_stock_history(
        self,
        conn_factory: Callable,
        origin_dt: pd.Timestamp,
    ) -> tuple[dict[pd.Timestamp, float], list[str]]:
        start_dt = origin_dt - pd.Timedelta(hours=168)
        sql = """
            SELECT dt, available_bikes, updated_at
            FROM bike_hourly_history
            WHERE station_id = %s
              AND dt BETWEEN %s AND %s
            ORDER BY dt ASC, updated_at ASC
        """
        conn = None
        try:
            conn = conn_factory()
            with conn.cursor() as cur:
                cur.execute(
                    sql,
                    (
                        self.station_id,
                        start_dt.strftime("%Y-%m-%d %H:00:00"),
                        origin_dt.strftime("%Y-%m-%d %H:00:00"),
                    ),
                )
                rows = cur.fetchall() or []
        except ForecastError:
            raise
        except Exception as exc:
            raise ForecastError(503, f"DB 재고 이력 조회 오류: {exc}") from exc
        finally:
            if conn is not None:
                try:
                    conn.close()
                except Exception:
                    pass

        stock_map: dict[pd.Timestamp, float] = {}
        reasons: list[str] = []
        had_invalid_stock = False
        had_non_hourly = False

        for r in rows:
            raw_dt = r["dt"] if isinstance(r, dict) else r[0]
            raw_bikes = r["available_bikes"] if isinstance(r, dict) else r[1]
            if raw_dt is None:
                continue
            ts = pd.Timestamp(raw_dt)
            if ts.tzinfo is not None:
                ts = ts.tz_convert("Asia/Seoul").tz_localize(None)
            if ts.minute != 0 or ts.second != 0 or ts.microsecond != 0:
                had_non_hourly = True
                continue

            if raw_bikes is None:
                stock_map[ts] = np.nan
            else:
                val = _safe_non_neg(raw_bikes)
                if not math.isfinite(val):
                    had_invalid_stock = True
                stock_map[ts] = val

        if had_invalid_stock:
            reasons.append("invalid_or_negative_stock_coerced_to_nan")
        if had_non_hourly:
            reasons.append("non_hourly_stock_rows_ignored")
        return stock_map, reasons

    def _query_weather_row(
        self,
        conn_factory: Callable,
        table_name: str,
        origin_dt: pd.Timestamp,
    ) -> Optional[dict[str, Any]]:
        """단일 테이블에서 원점 정각(dt = origin_dt) 기상 행 1건 안전 조회"""
        if not table_name or not all(ch.isalnum() or ch == "_" for ch in table_name):
            return None

        dt_str = origin_dt.strftime("%Y-%m-%d %H:00:00")
        sql_ordered = f"SELECT * FROM `{table_name}` WHERE dt = %s ORDER BY updated_at DESC LIMIT 1"
        sql_simple = f"SELECT * FROM `{table_name}` WHERE dt = %s LIMIT 1"
        conn = None
        try:
            conn = conn_factory()
            with conn.cursor() as cur:
                try:
                    cur.execute(sql_ordered, (dt_str,))
                except Exception:
                    cur.execute(sql_simple, (dt_str,))
                row = cur.fetchone()
                if not row or not isinstance(row, dict):
                    return None
                return row
        except Exception as exc:
            errno = _extract_mysql_errno(exc)
            if errno in (1146, 1054):
                return None
            return None
        finally:
            if conn is not None:
                try:
                    conn.close()
                except Exception:
                    pass

    def _fetch_origin_weather(
        self,
        conn_factory: Callable,
        origin_dt: pd.Timestamp,
    ) -> tuple[dict[str, float], list[str], bool]:
        """원점 정각(o) 기상 8개 피처 구성 (없을 시 strict_mode에 따라 503 또는 학습 중앙값 위임)"""
        reasons: list[str] = []
        used_fallback = False

        # 1) 전용 관측 테이블 우선 조회 (weather_air_observation)
        row = self._query_weather_row(conn_factory, self.weather_obs_table, origin_dt)

        # 2) 현재 2-테이블 스키마(weather_air_forecast) 호환: 동일 정각 o 행이 있을 때만 제한적 사용
        if row is None and not self.strict_mode:
            row = self._query_weather_row(conn_factory, "weather_air_forecast", origin_dt)
            if row is not None:
                used_fallback = True
                reasons.append("weather_forecast_table_used_for_origin")

        if row is None:
            if self.strict_mode:
                raise ForecastError(
                    503,
                    f"원점 시각({origin_dt})의 관측 기상 데이터가 없습니다.",
                )
            used_fallback = True
            reasons.append("missing_origin_weather_imputed_by_training_median")
            empty_weather = {
                "기준시각_기온(°C)": np.nan,
                "기준시각_강수량(mm)": np.nan,
                "기준시각_풍속(m/s)": np.nan,
                "기준시각_습도(%)": np.nan,
                "기준시각_적설(cm)": np.nan,
                "기준시각_체감온도": np.nan,
                "기준시각_미세먼지(PM10)": np.nan,
                "기준시각_초미세먼지(PM25)": np.nan,
            }
            return empty_weather, reasons, used_fallback

        temp_c = _safe_float(row.get("temperature"), np.nan)
        precip = _safe_non_neg(row.get("precipitation"))
        wind = _safe_non_neg(row.get("wind_speed"))
        humid = _safe_humidity(row.get("humidity"))
        snow = _safe_non_neg(row.get("snowfall"))
        pm10 = _safe_non_neg(row.get("pm10"))
        pm25 = _safe_non_neg(row.get("pm2_5"))

        # 명세 규칙: apparent_temperature 열이 존재하면 그대로 사용(결측 자동 재계산 금지),
        # 열이 없을 때만 겨울(10~4월) 공식 적용, 여름(5~9월)은 NaN 유지 후 학습 중앙값 대치
        if "apparent_temperature" in row:
            app_temp = _safe_float(row.get("apparent_temperature"), np.nan)
        elif origin_dt.month in WINTER_MONTHS:
            app_temp = _calc_winter_apparent_temp(temp_c, wind)
        else:
            app_temp = np.nan
            reasons.append("summer_apparent_temperature_unavailable")

        weather_feats = {
            "기준시각_기온(°C)": temp_c,
            "기준시각_강수량(mm)": precip,
            "기준시각_풍속(m/s)": wind,
            "기준시각_습도(%)": humid,
            "기준시각_적설(cm)": snow,
            "기준시각_체감온도": app_temp,
            "기준시각_미세먼지(PM10)": pm10,
            "기준시각_초미세먼지(PM25)": pm25,
        }
        return weather_feats, reasons, used_fallback

    def _build_primary_row(
        self,
        origin_dt: pd.Timestamp,
        target_dt: pd.Timestamp,
        stock_map: dict[pd.Timestamp, float],
        weather_feats: dict[str, float],
    ) -> dict[str, float]:
        row: dict[str, float] = {}

        # 1) 대상 시각 u 달력 피처 41개
        row["대상_일"] = float(target_dt.day)
        for m in range(2, 13):
            row[f"대상_월_{m}"] = 1.0 if target_dt.month == m else 0.0
        for hr in range(1, 24):
            row[f"대상_시_{hr}"] = 1.0 if target_dt.hour == hr else 0.0
        for wd in range(1, 7):
            row[f"대상_요일_{wd}"] = 1.0 if target_dt.dayofweek == wd else 0.0

        # 2) 원점 시각 o 관측 기상 피처 8개
        row.update(weather_feats)

        # 3) 원점 시각 o 재고 이력 통계 10개
        cur_stock = stock_map.get(origin_dt, np.nan)
        stock_m1 = stock_map.get(origin_dt - pd.Timedelta(hours=1), np.nan)
        stock_m24 = stock_map.get(origin_dt - pd.Timedelta(hours=24), np.nan)
        stock_m72 = stock_map.get(origin_dt - pd.Timedelta(hours=72), np.nan)

        win24 = [
            stock_map[origin_dt - pd.Timedelta(hours=i)]
            for i in range(24)
            if (origin_dt - pd.Timedelta(hours=i)) in stock_map
            and math.isfinite(stock_map[origin_dt - pd.Timedelta(hours=i)])
        ]
        win72 = [
            stock_map[origin_dt - pd.Timedelta(hours=i)]
            for i in range(72)
            if (origin_dt - pd.Timedelta(hours=i)) in stock_map
            and math.isfinite(stock_map[origin_dt - pd.Timedelta(hours=i)])
        ]

        row["현재잔여대수"] = cur_stock
        row["24시간전잔여대수"] = stock_m24
        row["3일전잔여대수"] = stock_m72
        row["최근24시간평균"] = float(np.mean(win24)) if win24 else np.nan
        row["최근3일평균"] = float(np.mean(win72)) if win72 else np.nan
        row["최근3일최소"] = float(np.min(win72)) if win72 else np.nan
        row["최근3일최대"] = float(np.max(win72)) if win72 else np.nan
        row["최근1시간변화량"] = (
            float(cur_stock - stock_m1)
            if (math.isfinite(cur_stock) and math.isfinite(stock_m1))
            else np.nan
        )
        row["최근24시간변화량"] = (
            float(cur_stock - stock_m24)
            if (math.isfinite(cur_stock) and math.isfinite(stock_m24))
            else np.nan
        )
        row["최근3일관측수"] = float(len(win72))

        # 4) 대상 시각 1주 전 동일 시각 재고 (u - 168h, 항상 o 이전 과거)
        weekly_dt = target_dt - pd.Timedelta(hours=168)
        row["대상_1주전동일시간잔여대수"] = (
            stock_map.get(weekly_dt, np.nan) if weekly_dt <= origin_dt else np.nan
        )

        return row

    def _infer_horizon(
        self,
        origin_dt: pd.Timestamp,
        horizon_h: int,
        as_of_kst: datetime,
        stock_map: dict[pd.Timestamp, float],
        weather_feats: dict[str, float],
        base_reasons: list[str],
        is_stale: bool,
        weather_fallback: bool,
    ) -> dict[str, Any]:
        target_dt = origin_dt + pd.Timedelta(hours=horizon_h)
        primary_row = self._build_primary_row(origin_dt, target_dt, stock_map, weather_feats)

        reasons = list(base_reasons)
        missing_feature_names = [
            col for col in self.feature_columns if not math.isfinite(_safe_float(primary_row.get(col)))
        ]
        if missing_feature_names and "missing_features_imputed_by_training_median" not in reasons:
            reasons.append("missing_features_imputed_by_training_median")

        model_pair = self.models.get(horizon_h)
        if model_pair is None:
            raise ForecastError(503, f"horizon={horizon_h}h 모델이 로드되지 않았습니다.")

        primary_pipe = model_pair["primary_model"]
        residual_pipe = model_pair["residual_model"]

        # 1차 예측 (60피처 -> 0 하한)
        df_primary = pd.DataFrame(
            [{c: _safe_float(primary_row.get(c), np.nan) for c in self.feature_columns}],
            columns=self.feature_columns,
            dtype=np.float64,
        )
        try:
            primary_raw = float(primary_pipe.predict(df_primary)[0])
        except Exception as exc:
            raise ForecastError(503, f"1차 모델 추론 실패(h={horizon_h}): {exc}") from exc

        if not math.isfinite(primary_raw):
            raise ForecastError(503, f"1차 모델이 비유한 값({primary_raw})을 반환했습니다.")
        primary_clipped = max(0.0, primary_raw)

        # 2차 잔차 예측 (61피처 -> 부호 있는 잔차 합산 -> 최종 0 하한)
        residual_row = dict(primary_row)
        residual_row["1차예측잔여대수"] = primary_clipped
        df_residual = pd.DataFrame(
            [{c: _safe_float(residual_row.get(c), np.nan) for c in self.residual_feature_columns}],
            columns=self.residual_feature_columns,
            dtype=np.float64,
        )
        try:
            residual_pred = float(residual_pipe.predict(df_residual)[0])
        except Exception as exc:
            raise ForecastError(503, f"잔차 모델 추론 실패(h={horizon_h}): {exc}") from exc

        if not math.isfinite(residual_pred):
            raise ForecastError(503, f"잔차 모델이 비유한 값({residual_pred})을 반환했습니다.")

        final_pred = max(0.0, primary_clipped + residual_pred)
        if not math.isfinite(final_pred):
            raise ForecastError(503, "최종 예측값이 유한한 실수가 아닙니다.")

        dedup_reasons = list(dict.fromkeys(reasons))
        state = "degraded" if (missing_feature_names or dedup_reasons) else "ok"

        origin_iso_kst = origin_dt.to_pydatetime().replace(tzinfo=KST).isoformat()
        target_iso_kst = target_dt.to_pydatetime().replace(tzinfo=KST).isoformat()
        as_of_iso_kst = as_of_kst.isoformat()

        return {
            # 공통 서버 호환 필드
            "station_id": self.station_id,
            "base_dt": origin_dt.isoformat(),
            "target_dt": target_dt.isoformat(),
            "horizon_h": horizon_h,
            "model_used": "hgb_direct_residual",
            "submodel_key": f"h{horizon_h:02d}_primary_plus_residual",
            "predicted_bikes": round(final_pred, 2),
            "predicted_bikes_int": max(0, int(round(final_pred))),
            "is_stale": is_stale,
            "fallback_mode": weather_fallback,
            # 1297 API 명세 필드
            "target_at": target_iso_kst,
            "origin_at": origin_iso_kst,
            "as_of_at": as_of_iso_kst,
            "horizon_hours": horizon_h,
            "predicted_available_bikes": float(final_pred),
            "primary_prediction": float(primary_clipped),
            "predicted_residual": float(residual_pred),
            "model_version": self.model_version,
            "input_status": {
                "state": state,
                "missing_feature_names": missing_feature_names,
                "reasons": dedup_reasons,
            },
        }

    def _prepare_context(
        self,
        target_dt_input: datetime | str,
        conn_factory: Callable,
        now: Optional[datetime] = None,
    ):
        target_dt = self._parse_hourly_kst(target_dt_input)

        as_of_kst = now or datetime.now(KST)
        if as_of_kst.tzinfo is None:
            as_of_kst = as_of_kst.replace(tzinfo=KST)
        else:
            as_of_kst = as_of_kst.astimezone(KST)
        as_of_naive = pd.Timestamp(as_of_kst).tz_convert("Asia/Seoul").tz_localize(None)
        current_hour = as_of_naive.floor("h")

        origin_dt = self._resolve_origin_dt(conn_factory, current_hour, as_of_naive)
        if origin_dt is None:
            raise ForecastError(503, f"정거장 {self.station_id}의 유효한 실측 보유량이 없습니다.")

        obs_delay_hours = int((current_hour - origin_dt).total_seconds() // 3600)
        is_stale = obs_delay_hours >= self.max_stale_hours
        if self.strict_mode and is_stale:
            raise ForecastError(
                503,
                f"관측 지연({obs_delay_hours}시간)이 허용치({self.max_stale_hours}시간)를 초과했습니다.",
            )

        diff_sec = (target_dt - origin_dt).total_seconds()
        if diff_sec % 3600 != 0:
            raise ForecastError(422, f"예측 간격이 정시 단위가 아닙니다: {target_dt_input}")
        horizon_h = int(diff_sec // 3600)
        if horizon_h < 1 or horizon_h > 48:
            raise ForecastError(422, f"예측 범위(1~48시간)를 벗어났습니다: horizon={horizon_h}h")

        stock_map, stock_reasons = self._fetch_stock_history(conn_factory, origin_dt)
        cur_stock = stock_map.get(origin_dt, np.nan)
        if not math.isfinite(cur_stock):
            raise ForecastError(503, f"기준 시각({origin_dt})의 실측 보유량이 없습니다.")

        reasons: list[str] = list(stock_reasons)
        valid_dts = [dt for dt, val in stock_map.items() if math.isfinite(val)]
        history_span_h = (
            int((origin_dt - min(valid_dts)).total_seconds() // 3600) if valid_dts else 0
        )
        if history_span_h < 72:
            if self.strict_mode:
                raise ForecastError(
                    503,
                    f"최소 이력 기간(72시간) 미달입니다: 현재 {history_span_h}시간",
                )
            reasons.append(f"history_span_{history_span_h}h_lt_72h")

        if is_stale:
            reasons.append(f"stale_origin_delay_{obs_delay_hours}h")

        weather_feats, weather_reasons, weather_fallback = self._fetch_origin_weather(
            conn_factory, origin_dt
        )
        reasons.extend(weather_reasons)

        return origin_dt, horizon_h, as_of_kst, stock_map, weather_feats, reasons, is_stale, weather_fallback

    def predict(
        self,
        target_dt_input: datetime | str,
        conn_factory: Callable,
        now: Optional[datetime] = None,
    ) -> dict[str, Any]:
        (
            origin_dt,
            horizon_h,
            as_of_kst,
            stock_map,
            weather_feats,
            reasons,
            is_stale,
            weather_fallback,
        ) = self._prepare_context(target_dt_input, conn_factory, now)
        return self._infer_horizon(
            origin_dt=origin_dt,
            horizon_h=horizon_h,
            as_of_kst=as_of_kst,
            stock_map=stock_map,
            weather_feats=weather_feats,
            base_reasons=reasons,
            is_stale=is_stale,
            weather_fallback=weather_fallback,
        )

    def predict_series(
        self,
        target_dt_input: datetime | str,
        conn_factory: Callable,
        now: Optional[datetime] = None,
    ) -> list[dict[str, Any]]:
        (
            origin_dt,
            max_horizon_h,
            as_of_kst,
            stock_map,
            weather_feats,
            reasons,
            is_stale,
            weather_fallback,
        ) = self._prepare_context(target_dt_input, conn_factory, now)
        return [
            self._infer_horizon(
                origin_dt=origin_dt,
                horizon_h=h,
                as_of_kst=as_of_kst,
                stock_map=stock_map,
                weather_feats=weather_feats,
                base_reasons=reasons,
                is_stale=is_stale,
                weather_fallback=weather_fallback,
            )
            for h in range(1, max_horizon_h + 1)
        ]


def create_predictor(models_dir: str | Path = "models") -> Station1297Predictor:
    return Station1297Predictor(models_dir=models_dir, station_id=1297)
