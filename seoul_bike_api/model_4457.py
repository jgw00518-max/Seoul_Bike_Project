from __future__ import annotations

from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, Callable, Optional
from zoneinfo import ZoneInfo

import joblib
import numpy as np
import pandas as pd

try:
    import holidays as py_holidays
except ImportError:
    py_holidays = None

KST = ZoneInfo("Asia/Seoul")

# 2023~2027 한국 주요 공휴일 폴백 세트 (holidays 미설치 대비)
_FALLBACK_KR_HOLIDAYS: set[date] = {
    # 2023
    date(2023, 1, 1), date(2023, 1, 21), date(2023, 1, 22), date(2023, 1, 23), date(2023, 1, 24),
    date(2023, 3, 1), date(2023, 5, 5), date(2023, 5, 27), date(2023, 5, 29), date(2023, 6, 6),
    date(2023, 8, 15), date(2023, 9, 28), date(2023, 9, 29), date(2023, 9, 30), date(2023, 10, 2),
    date(2023, 10, 3), date(2023, 10, 9), date(2023, 12, 25),
    # 2024
    date(2024, 1, 1), date(2024, 2, 9), date(2024, 2, 10), date(2024, 2, 11), date(2024, 2, 12),
    date(2024, 3, 1), date(2024, 4, 10), date(2024, 5, 5), date(2024, 5, 6), date(2024, 5, 15),
    date(2024, 6, 6), date(2024, 8, 15), date(2024, 9, 16), date(2024, 9, 17), date(2024, 9, 18),
    date(2024, 10, 1), date(2024, 10, 3), date(2024, 10, 9), date(2024, 12, 25),
    # 2025
    date(2025, 1, 1), date(2025, 1, 27), date(2025, 1, 28), date(2025, 1, 29), date(2025, 1, 30),
    date(2025, 3, 1), date(2025, 3, 3), date(2025, 5, 5), date(2025, 5, 6), date(2025, 6, 3),
    date(2025, 6, 6), date(2025, 8, 15), date(2025, 10, 3), date(2025, 10, 5), date(2025, 10, 6),
    date(2025, 10, 7), date(2025, 10, 8), date(2025, 10, 9), date(2025, 12, 25),
    # 2026
    date(2026, 1, 1), date(2026, 2, 16), date(2026, 2, 17), date(2026, 2, 18), date(2026, 3, 1),
    date(2026, 3, 2), date(2026, 5, 5), date(2026, 5, 24), date(2026, 5, 25), date(2026, 6, 3),
    date(2026, 6, 6), date(2026, 8, 15), date(2026, 8, 17), date(2026, 9, 24), date(2026, 9, 25),
    date(2026, 9, 26), date(2026, 10, 3), date(2026, 10, 5), date(2026, 10, 9), date(2026, 12, 25),
    # 2027
    date(2027, 1, 1), date(2027, 2, 6), date(2027, 2, 7), date(2027, 2, 8), date(2027, 2, 9),
    date(2027, 3, 1), date(2027, 5, 5), date(2027, 5, 13), date(2027, 6, 6), date(2027, 8, 15),
    date(2027, 8, 16), date(2027, 9, 14), date(2027, 9, 15), date(2027, 9, 16), date(2027, 10, 3),
    date(2027, 10, 4), date(2027, 10, 9), date(2027, 10, 11), date(2027, 12, 25), date(2027, 12, 27),
}

# 설·추석 전후 명절 핵심 구간 (2023~2027)
_LUNAR_MAJOR_RANGES: list[tuple[date, date]] = [
    (date(2023, 1, 20), date(2023, 1, 25)), (date(2023, 9, 27), date(2023, 10, 3)),
    (date(2024, 2, 8), date(2024, 2, 13)),  (date(2024, 9, 15), date(2024, 9, 19)),
    (date(2025, 1, 26), date(2025, 1, 31)), (date(2025, 10, 4), date(2025, 10, 9)),
    (date(2026, 2, 15), date(2026, 2, 19)), (date(2026, 9, 23), date(2026, 9, 27)),
    (date(2027, 2, 5), date(2027, 2, 10)),  (date(2027, 9, 13), date(2027, 9, 17)),
]

_KR_HOLIDAY_CACHE: dict[int, set[date]] = {}


class ForecastError(Exception):
    """HTTP 상태 코드를 함께 전달하는 추론 예외"""

    def __init__(self, status_code: int, detail: str):
        super().__init__(detail)
        self.status_code = status_code
        self.detail = detail


def predict_frame(estimator, features):
    # These inference calls pass one row at a time. LightGBM sets its own
    # prediction thread count, so its default can oversubscribe the server.
    if type(estimator).__module__.startswith("lightgbm."):
        return estimator.predict(features, num_threads=1)
    return estimator.predict(features)


def get_kr_holidays_for_year(year: int) -> set[date]:
    if year not in _KR_HOLIDAY_CACHE:
        hset = {d for d in _FALLBACK_KR_HOLIDAYS if d.year == year}
        if py_holidays is not None:
            try:
                kr_cal = py_holidays.KR(years=[year])
                hset.update(kr_cal.keys())
            except Exception:
                pass
        _KR_HOLIDAY_CACHE[year] = hset
    return _KR_HOLIDAY_CACHE[year]


def is_kr_holiday(d: date) -> bool:
    return d in get_kr_holidays_for_year(d.year)


def is_major_holiday_period(d: date) -> bool:
    """설·추석·5월초·성탄절/연말연시 전후 지정 구간"""
    for start_d, end_d in _LUNAR_MAJOR_RANGES:
        if start_d <= d <= end_d:
            return True
    if (d.month == 5 and 1 <= d.day <= 6) or (d.month == 12 and 24 <= d.day <= 26):
        return True
    if (d.month == 12 and d.day >= 30) or (d.month == 1 and d.day <= 2):
        return True
    return False


def build_calendar_features(dt: pd.Timestamp) -> dict[str, Any]:
    d = dt.date()
    month = int(dt.month)
    day = int(dt.day)
    dow = int(dt.dayofweek)  # 0=월 .. 6=일
    hour = int(dt.hour)

    is_weekend = int(dow in (5, 6))
    is_hol = int(is_kr_holiday(d))
    is_offday = int(is_weekend == 1 or is_hol == 1)
    regime = "holiday_weekend" if is_offday == 1 else "weekday"

    return {
        "연": int(dt.year),
        "월": month,
        "일": day,
        "시": hour,
        "요일코드": dow,
        "시_sin": float(np.sin(2.0 * np.pi * hour / 24.0)),
        "시_cos": float(np.cos(2.0 * np.pi * hour / 24.0)),
        "월_sin": float(np.sin(2.0 * np.pi * month / 12.0)),
        "월_cos": float(np.cos(2.0 * np.pi * month / 12.0)),
        "순수주말여부": is_weekend,
        "공휴일여부": is_hol,
        "비근무일여부": is_offday,
        "regime": regime,
        "명절구간여부": int(is_major_holiday_period(d)),
    }


def compute_winter_apparent_temp(temp: pd.Series, wind_ms: pd.Series) -> pd.Series:
    v_kmh = wind_ms * 3.6
    cond = (temp <= 10.0) & (v_kmh >= 4.8)
    v_pow = np.power(np.clip(v_kmh, 0.0, None), 0.16)
    wind_chill = 13.12 + 0.6215 * temp - 11.37 * v_pow + 0.3965 * temp * v_pow
    return pd.Series(np.where(cond, wind_chill, temp), index=temp.index).round(2)


def compute_summer_apparent_temp(temp: pd.Series, rh: pd.Series) -> pd.Series:
    rh_c = np.clip(rh, 0.0, 100.0)
    tw = (
        temp * np.arctan(0.151977 * np.sqrt(rh_c + 8.313659))
        + np.arctan(temp + rh_c)
        - np.arctan(rh_c - 1.67633)
        + 0.00391838 * np.power(rh_c, 1.5) * np.arctan(0.023101 * rh_c)
        - 4.686035
    )
    summer_at = -0.2442 + 0.55399 * tw + 0.45535 * temp - 0.0022 * (tw ** 2) + 0.00278 * tw * temp + 3.0
    return pd.Series(summer_at, index=temp.index).round(2)


class HybridStationPredictor:
    """
    모든 정거장 모델이 재사용할 수 있는 하이브리드 예측 베이스 클래스
    - 1~6h: recursive_2stage_lgbm (순차 롤아웃)
    - 7~48h: oneshot_ridge_hgbr (단발 추론)
    - 이력 결측치 보간: 1시간 재귀 모델 회귀 보간 (폴백: 양방향 물리 수지)
    """

    def __init__(self, station_id: int, models_dir: str | Path = "models"):
        self.station_id = int(station_id)
        self.models_dir = Path(models_dir)

        self.recursive_path = self.models_dir / f"station_{self.station_id}_recursive_full_23_26.joblib"
        self.oneshot_path = self.models_dir / f"station_{self.station_id}_oneshot_full_23_26.joblib"

        if not self.recursive_path.exists():
            raise FileNotFoundError(f"재귀 모델 파일이 없습니다: {self.recursive_path}")
        if not self.oneshot_path.exists():
            raise FileNotFoundError(f"원샷 모델 파일이 없습니다: {self.oneshot_path}")

        self.rec_bundle: dict[str, Any] = joblib.load(self.recursive_path)
        self.oneshot_bundle: dict[str, Any] = joblib.load(self.oneshot_path)

        # 재귀 모델 설정 로드 (키 값이 None으로 저장된 경우 대응)
        self.lags: list[int] = list(self.rec_bundle.get("lags") or [1, 3, 6, 24])
        self.roll_windows: list[int] = list(self.rec_bundle.get("roll_windows") or [3, 6])
        self.base_ts_cols: list[str] = list(
            self.rec_bundle.get("base_ts_cols")
            or ["대여건수", "반납건수", "순증감량", "거치대수량"]
        )
        self.sum_roll_cols: list[str] = list(
            self.rec_bundle.get("sum_roll_cols")
            or ["대여건수", "반납건수", "순증감량"]
        )
        self.weather_cols: list[str] = list(
            self.rec_bundle.get("weather_cols")
            or ["기온(°C)", "강수량(mm)", "풍속(m/s)", "습도(%)", "적설(cm)", "여름체감온도", "겨울체감온도"]
        )
        self.time_cols: list[str] = list(
            self.rec_bundle.get("time_cols")
            or ["월", "일", "요일코드", "시", "시_sin", "시_cos", "월_sin", "월_cos"]
        )
        self.error_target: str = str(self.rec_bundle.get("error_target") or "거치대_MAE")

        raw_max_cap = self.rec_bundle.get("max_capacity")
        self.max_capacity: Optional[float] = (
            float(raw_max_cap) if raw_max_cap is not None else None
        )

    # =========================================================================
    # 1. DB 조회 메서드
    # =========================================================================
    def _resolve_base_dt(self, conn_factory: Callable, current_hour: pd.Timestamp) -> Optional[pd.Timestamp]:
        sql = """
            SELECT COALESCE(MAX(CASE WHEN available_bikes >= 0 THEN dt END), MAX(dt)) AS max_dt
            FROM bike_hourly_history
            WHERE station_id = %s AND dt <= %s
        """
        conn = conn_factory()
        try:
            with conn.cursor() as cur:
                cur.execute(sql, (self.station_id, current_hour.strftime("%Y-%m-%d %H:00:00")))
                row = cur.fetchone()
                if not row or row["max_dt"] is None:
                    return None
                return pd.Timestamp(row["max_dt"]).tz_localize(None).floor("h")
        finally:
            conn.close()

    def _fetch_observed_row(self, conn_factory: Callable, target_dt: pd.Timestamp) -> Optional[dict]:
        sql = """
            SELECT station_id, dt, rent_count, return_count, net_change, available_bikes
            FROM bike_hourly_history
            WHERE station_id = %s AND dt = %s
        """
        conn = conn_factory()
        try:
            with conn.cursor() as cur:
                cur.execute(sql, (self.station_id, target_dt.strftime("%Y-%m-%d %H:00:00")))
                return cur.fetchone()
        finally:
            conn.close()

    def _fetch_station_history_168h(self, conn_factory: Callable, base_dt: pd.Timestamp) -> pd.DataFrame:
        sql = """
            SELECT station_id, dt, rent_count, return_count, net_change, available_bikes
            FROM bike_hourly_history
            WHERE station_id = %s
              AND dt BETWEEN %s AND %s
            ORDER BY dt ASC
        """
        conn = conn_factory()
        try:
            with conn.cursor() as cur:
                base_str = base_dt.strftime("%Y-%m-%d %H:00:00")
                start_str = (base_dt - pd.Timedelta(hours=167)).strftime("%Y-%m-%d %H:00:00")
                cur.execute(sql, (self.station_id, start_str, base_str))
                rows = cur.fetchall()
        finally:
            conn.close()

        if not rows:
            return pd.DataFrame(columns=["dt", "대여건수", "반납건수", "순증감량", "거치대수량"])

        df = pd.DataFrame(rows)
        df = df.rename(
            columns={
                "rent_count": "대여건수",
                "return_count": "반납건수",
                "net_change": "순증감량",
                "available_bikes": "거치대수량",
            }
        )
        df["dt"] = pd.to_datetime(df["dt"]).dt.tz_localize(None).dt.floor("h")
        return df[["dt", "대여건수", "반납건수", "순증감량", "거치대수량"]]

    def _fetch_weather_timeline(
        self,
        conn_factory: Callable,
        base_dt: pd.Timestamp,
        target_dt: pd.Timestamp,
    ) -> pd.DataFrame:
        sql = """
            SELECT dt, temperature, precipitation, wind_speed, humidity, snowfall
            FROM weather_air_forecast
            WHERE dt BETWEEN %s AND %s
            ORDER BY dt ASC
        """
        conn = conn_factory()
        try:
            with conn.cursor() as cur:
                start = base_dt.normalize() - pd.Timedelta(days=7)
                end = target_dt.normalize() + pd.Timedelta(days=1)
                cur.execute(sql, (start.to_pydatetime(), end.to_pydatetime()))
                rows = cur.fetchall()
        finally:
            conn.close()

        if not rows:
            return pd.DataFrame(columns=["dt", "기온(°C)", "강수량(mm)", "풍속(m/s)", "습도(%)", "적설(cm)"])

        df = pd.DataFrame(rows).rename(
            columns={
                "temperature": "기온(°C)",
                "precipitation": "강수량(mm)",
                "wind_speed": "풍속(m/s)",
                "humidity": "습도(%)",
                "snowfall": "적설(cm)",
            }
        )
        df["dt"] = pd.to_datetime(df["dt"]).dt.tz_localize(None).dt.floor("h")
        return df[["dt", "기온(°C)", "강수량(mm)", "풍속(m/s)", "습도(%)", "적설(cm)"]]

    # =========================================================================
    # 2. 공통 전처리 (기상 클리닝 + 체감온도 + 프로필 중앙값 헬퍼)
    # =========================================================================
    def _clean_weather(self, df_weather: pd.DataFrame, target_dt: pd.Timestamp) -> pd.DataFrame:
        if df_weather.empty:
            raise ForecastError(503, "weather_air_forecast 테이블에 기상 데이터가 없습니다.")

        df = df_weather.drop_duplicates(subset=["dt"], keep="last").sort_values("dt").set_index("dt")
        weather_min_dt = df.index.min()
        target_date_23h = target_dt.normalize() + pd.Timedelta(hours=23)
        end_dt = max(df.index.max(), target_date_23h)

        full_grid = pd.date_range(weather_min_dt, end_dt, freq="h")
        df = df.reindex(full_grid)

        df["강수량(mm)"] = pd.to_numeric(df["강수량(mm)"], errors="coerce").fillna(0.0).clip(lower=0.0)
        df["적설(cm)"] = pd.to_numeric(df["적설(cm)"], errors="coerce").fillna(0.0).clip(lower=0.0)
        df["기온(°C)"] = (
            pd.to_numeric(df["기온(°C)"], errors="coerce")
            .interpolate(method="linear", limit=6)
            .ffill()
            .bfill()
            .clip(-50.0, 50.0)
        )
        df["풍속(m/s)"] = (
            pd.to_numeric(df["풍속(m/s)"], errors="coerce")
            .interpolate(method="linear", limit=6)
            .ffill()
            .bfill()
            .clip(0.0, 60.0)
        )
        df["습도(%)"] = (
            pd.to_numeric(df["습도(%)"], errors="coerce")
            .interpolate(method="linear", limit=6)
            .ffill()
            .bfill()
            .clip(0.0, 100.0)
        )

        df["겨울체감온도"] = compute_winter_apparent_temp(df["기온(°C)"], df["풍속(m/s)"])
        df["여름체감온도"] = compute_summer_apparent_temp(df["기온(°C)"], df["습도(%)"])
        return df

    def _get_weather_at(self, weather_df: pd.DataFrame, dt: pd.Timestamp) -> dict[str, float]:
        """지정 시각 기상 조회 (과거 이력 구간이 weather_min_dt보다 이전이면 가장 가까운 행으로 안전 폴백)"""
        if dt in weather_df.index:
            row = weather_df.loc[dt]
        elif dt < weather_df.index[0]:
            row = weather_df.iloc[0]
        else:
            row = weather_df.iloc[-1]

        return {col: float(row[col]) for col in self.weather_cols if col in row.index}

    def _lookup_profile_median(self, regime: str, col: str, dow: int, hour: int) -> float:
        regime_dict = self.rec_bundle["models"][regime]
        prof_col = regime_dict.get("profile_medians", {}).get(col, {})
        by_wd_hr = prof_col.get("by_wd_hr") or {}

        fallback = prof_col.get("fallback")
        if fallback is None:
            fallback = prof_col.get("global_median")
        if fallback is None:
            fallback = prof_col.get("median")
        if fallback is None:
            fallback = 0.0

        val = by_wd_hr.get((dow, hour))
        if val is None or pd.isna(val):
            return float(fallback)
        return float(val)

    def _get_model_feature_names(self, model_obj: Any, explicit_list: Optional[list[str]], default_list: list[str]) -> list[str]:
        if explicit_list:
            return list(explicit_list)
        if hasattr(model_obj, "feature_name_") and model_obj.feature_name_ is not None:
            return list(model_obj.feature_name_)
        if hasattr(model_obj, "feature_names_in_") and model_obj.feature_names_in_ is not None:
            return list(model_obj.feature_names_in_)
        return list(default_list)

    # =========================================================================
    # 3. 1시간 재귀 모델 단일 스텝 추론 (미래 1~6h 예측 + 과거 결측치 보간 공용)
    # =========================================================================
    def _predict_recursive_single_step(
        self,
        t_k: pd.Timestamp,
        ts_buffers: dict[str, dict[pd.Timestamp, float]],
        weather_df: pd.DataFrame,
    ) -> dict[str, Any]:
        cal = build_calendar_features(t_k)
        regime = cal["regime"]
        regime_models = self.rec_bundle["models"][regime]
        weather_vals = self._get_weather_at(weather_df, t_k)

        feat: dict[str, float] = {}

        # (1) 시간 피처
        for col in self.time_cols:
            feat[col] = float(cal[col])

        # (2) 기상 피처
        for col in self.weather_cols:
            feat[col] = float(weather_vals.get(col, 0.0))

        # (3) 요일×시간 프로필 중앙값 피처
        for col in self.base_ts_cols:
            feat[f"{col}_wd_hr_med"] = self._lookup_profile_median(regime, col, cal["요일코드"], cal["시"])

        # (4) 시계열 Lag 피처
        for col in self.base_ts_cols:
            buf = ts_buffers[col]
            for lag in self.lags:
                lag_dt = t_k - pd.Timedelta(hours=lag)
                feat[f"{col}_lag{lag}"] = float(buf.get(lag_dt, np.nan))

        # (5) 시계열 Rolling Mean 피처: [t_k - w, t_k - 1]
        for col in self.base_ts_cols:
            buf = ts_buffers[col]
            for w in self.roll_windows:
                vals = [buf.get(t_k - pd.Timedelta(hours=i), np.nan) for i in range(1, w + 1)]
                valid = [v for v in vals if not pd.isna(v)]
                feat[f"{col}_roll_mean_{w}h"] = float(np.mean(valid)) if valid else np.nan

        # (6) 시계열 Rolling Sum 피처: [t_k - w, t_k - 1]
        for col in self.sum_roll_cols:
            buf = ts_buffers[col]
            for w in self.roll_windows:
                vals = [buf.get(t_k - pd.Timedelta(hours=i), np.nan) for i in range(1, w + 1)]
                valid = [v for v in vals if not pd.isna(v)]
                feat[f"{col}_roll_sum_{w}h"] = float(np.sum(valid)) if len(valid) == w else np.nan

        default_flow_cols = (
            list(self.time_cols)
            + list(self.weather_cols)
            + [f"{c}_wd_hr_med" for c in self.base_ts_cols]
            + [f"{c}_lag{l}" for c in self.base_ts_cols for l in self.lags]
            + [f"{c}_roll_mean_{w}h" for c in self.base_ts_cols for w in self.roll_windows]
            + [f"{c}_roll_sum_{w}h" for c in self.sum_roll_cols for w in self.roll_windows]
        )

        # Step 1: 유량 예측 (대여 / 반납 / 순증감)
        rental_model = regime_models["rental"]
        return_model = regime_models["return"]
        flow_cols = self._get_model_feature_names(
            rental_model, regime_models.get("flow_features"), default_flow_cols
        )
        X_flow = pd.DataFrame([{c: feat.get(c, np.nan) for c in flow_cols}], columns=flow_cols)

        pred_rent = max(0.0, float(predict_frame(rental_model, X_flow)[0]))
        pred_return = max(0.0, float(predict_frame(return_model, X_flow)[0]))
        pred_net = pred_return - pred_rent

        feat["pred_대여"] = pred_rent
        feat["pred_반납"] = pred_return
        feat["pred_순증감"] = pred_net

        # Step 2: 오차 시계열 피처 + 오차 예측
        err_buf = ts_buffers[self.error_target]
        for lag in self.lags:
            feat[f"{self.error_target}_lag{lag}"] = float(err_buf.get(t_k - pd.Timedelta(hours=lag), np.nan))
        for w in self.roll_windows:
            vals = [err_buf.get(t_k - pd.Timedelta(hours=i), np.nan) for i in range(1, w + 1)]
            valid = [v for v in vals if not pd.isna(v)]
            feat[f"{self.error_target}_roll_mean_{w}h"] = float(np.mean(valid)) if valid else np.nan

        default_error_cols = (
            flow_cols
            + ["pred_대여", "pred_반납", "pred_순증감"]
            + [f"{self.error_target}_lag{l}" for l in self.lags]
            + [f"{self.error_target}_roll_mean_{w}h" for w in self.roll_windows]
        )
        error_model = regime_models["error"]
        error_cols = self._get_model_feature_names(
            error_model, regime_models.get("error_features"), default_error_cols
        )
        X_error = pd.DataFrame([{c: feat.get(c, np.nan) for c in error_cols}], columns=error_cols)

        pred_error = float(predict_frame(error_model, X_error)[0])
        if self.rec_bundle.get("clip_error_non_negative", True):
            pred_error = max(0.0, pred_error)
        feat["pred_오차"] = pred_error

        # Step 3: 최종 거치대수량(이용가능대수) 예측
        dock_model = regime_models["dock_p2"]
        default_dock_cols = error_cols + ["pred_오차"]
        dock_cols = self._get_model_feature_names(
            dock_model, regime_models.get("dock_features"), default_dock_cols
        )
        X_dock = pd.DataFrame([{c: feat.get(c, np.nan) for c in dock_cols}], columns=dock_cols)

        pred_dock = float(np.clip(predict_frame(dock_model, X_dock)[0], 0.0, self.max_capacity))

        return {
            "regime": regime,
            "pred_대여": pred_rent,
            "pred_반납": pred_return,
            "pred_순증감": pred_net,
            "pred_오차": pred_error,
            "pred_거치대": pred_dock,
        }

    # =========================================================================
    # 4. 이력 그리드 정렬 및 1시간 재귀 모델 기반 결측치 보간
    # =========================================================================
    def _reconstruct_history_with_recursive_imputation(
        self,
        df_hist_raw: pd.DataFrame,
        base_dt: pd.Timestamp,
        weather_df: pd.DataFrame,
    ) -> tuple[pd.DataFrame, dict[str, dict[pd.Timestamp, float]], int, bool]:
        """
        1) [min_dt ~ base_dt] 1시간 그리드 재색인 및 유량 결측 0 보정
        2) available_bikes(거치대수량) 결측 구간을 1시간 재귀 모델 회귀 예측으로 순차 보간
           - 전체 구간이 NULL이면 fallback_mode=True 반환
        """
        if df_hist_raw.empty:
            return df_hist_raw, {}, 0, True

        df = df_hist_raw.drop_duplicates(subset=["dt"], keep="last").sort_values("dt").set_index("dt")
        full_grid = pd.date_range(df.index.min(), base_dt, freq="h")
        df = df.reindex(full_grid)

        df["대여건수"] = pd.to_numeric(df["대여건수"], errors="coerce").fillna(0.0).clip(lower=0.0)
        df["반납건수"] = pd.to_numeric(df["반납건수"], errors="coerce").fillna(0.0).clip(lower=0.0)
        df["순증감량"] = df["반납건수"] - df["대여건수"]
        df["거치대수량"] = pd.to_numeric(df["거치대수량"], errors="coerce")

        # 전체 구간 available_bikes NULL 여부 확인
        if df["거치대수량"].isna().all():
            return df, {}, 0, True

        # 시계열 버퍼 초기화 (실측 구간 오차는 NaN -> LightGBM 네이티브 결측 분기 활용)
        ts_buffers: dict[str, dict[pd.Timestamp, float]] = {
            "대여건수": {},
            "반납건수": {},
            "순증감량": {},
            "거치대수량": {},
            self.error_target: {},
        }

        imputed_count = 0
        for dt_t, row in df.iterrows():
            ts_buffers["대여건수"][dt_t] = float(row["대여건수"])
            ts_buffers["반납건수"][dt_t] = float(row["반납건수"])
            ts_buffers["순증감량"][dt_t] = float(row["순증감량"])

            if pd.isna(row["거치대수량"]):
                # 1시간 재귀 모델을 통해 결측 구간의 이용가능대수를 회귀 추론
                step_out = self._predict_recursive_single_step(dt_t, ts_buffers, weather_df)
                imputed_val = float(np.round(np.clip(step_out["pred_거치대"], 0.0, self.max_capacity)))
                ts_buffers["거치대수량"][dt_t] = imputed_val
                ts_buffers[self.error_target][dt_t] = float(step_out["pred_오차"])
                df.at[dt_t, "거치대수량"] = imputed_val
                imputed_count += 1
            else:
                ts_buffers["거치대수량"][dt_t] = float(max(0.0, row["거치대수량"]))
                ts_buffers[self.error_target][dt_t] = np.nan

        return df, ts_buffers, imputed_count, False

    # =========================================================================
    # 5. 1~6h 재귀 2단계 LightGBM 롤아웃 추론
    # =========================================================================
    def _predict_recursive_rollout(
        self,
        base_dt: pd.Timestamp,
        horizon_h: int,
        ts_buffers: dict[str, dict[pd.Timestamp, float]],
        weather_df: pd.DataFrame,
    ) -> tuple[float, str]:
        last_pred = 0.0
        last_regime = "weekday"

        for k in range(1, horizon_h + 1):
            t_k = base_dt + pd.Timedelta(hours=k)
            out = self._predict_recursive_single_step(t_k, ts_buffers, weather_df)

            # 다음 스텝(k+1)을 위해 버퍼 업데이트
            ts_buffers["대여건수"][t_k] = out["pred_대여"]
            ts_buffers["반납건수"][t_k] = out["pred_반납"]
            ts_buffers["순증감량"][t_k] = out["pred_순증감"]
            ts_buffers["거치대수량"][t_k] = out["pred_거치대"]
            ts_buffers[self.error_target][t_k] = out["pred_오차"]

            last_pred = out["pred_거치대"]
            last_regime = out["regime"]

        return last_pred, last_regime

    # =========================================================================
    # 6. 7~48h 원샷 Ridge + HGBR 추론
    # =========================================================================
    def _get_oneshot_submodel(self, bucket: str, sub_key: str) -> dict[str, Any]:
        models_map = self.oneshot_bundle["models"]
        for key in ((bucket, sub_key), f"{bucket}/{sub_key}", f"{bucket}_{sub_key}"):
            if key in models_map:
                return models_map[key]
        raise ForecastError(500, f"원샷 서브모델 키를 찾을 수 없습니다: ({bucket}, {sub_key})")

    def _find_prev_workday(self, target_date: date) -> date:
        d = target_date - timedelta(days=1)
        for _ in range(14):
            if d.weekday() < 5 and not is_kr_holiday(d):
                return d
            d -= timedelta(days=1)
        return target_date - timedelta(days=1)

    def _compute_baseline_features(
        self,
        df_hist: pd.DataFrame,
        target_cal: dict[str, Any],
    ) -> dict[str, float]:
        target_regime = target_cal["regime"]
        dow = target_cal["요일코드"]
        hour = target_cal["시"]

        # 1) 동일구분시 단기/장기 중앙값 (168h 보관 정책 -> rec_bundle profile_medians 폴백)
        prof_val = self._lookup_profile_median(target_regime, "거치대수량", dow, hour)

        # 2) 기준시점_최근7일_근무일주간평균 (DB 평일 10~15시 샘플 >= 6개면 직접 산출)
        hist_cals = [build_calendar_features(ts) for ts in df_hist.index]
        workday_daytime_vals = [
            float(df_hist.iloc[i]["거치대수량"])
            for i, c in enumerate(hist_cals)
            if c["비근무일여부"] == 0 and 10 <= c["시"] <= 15
        ]
        if len(workday_daytime_vals) >= 6:
            recent_7d_workday_mean = float(np.mean(workday_daytime_vals))
        else:
            wk_prof = self.rec_bundle["models"]["weekday"]["profile_medians"]["거치대수량"]
            wk_vals = [
                float(v)
                for (d_k, h_k), v in wk_prof.get("by_wd_hr", {}).items()
                if d_k < 5 and 10 <= h_k <= 15 and not pd.isna(v)
            ]
            recent_7d_workday_mean = float(np.mean(wk_vals)) if wk_vals else float(wk_prof.get("fallback", prof_val))

        # 3) 기준시점_최근28일_비근무일평균 (holiday_weekend profile_medians 평균)
        off_prof = self.rec_bundle["models"]["holiday_weekend"]["profile_medians"]["거치대수량"]
        off_vals = [float(v) for v in off_prof.get("by_wd_hr", {}).values() if not pd.isna(v)]
        recent_28d_offday_mean = float(np.mean(off_vals)) if off_vals else float(off_prof.get("fallback", prof_val))

        return {
            "동일구분시_단기중앙값": prof_val,
            "동일구분시_장기중앙값": prof_val,
            "기준시점_최근7일_근무일주간평균": recent_7d_workday_mean,
            "기준시점_최근28일_비근무일평균": recent_28d_offday_mean,
        }

    def _predict_oneshot(
        self,
        base_dt: pd.Timestamp,
        target_dt: pd.Timestamp,
        horizon_h: int,
        df_hist: pd.DataFrame,
        weather_df: pd.DataFrame,
    ) -> tuple[float, str]:
        if 7 <= horizon_h <= 12:
            bucket = "short"
        elif 13 <= horizon_h <= 36:
            bucket = "mid"
        else:
            bucket = "long"

        base_cal = build_calendar_features(base_dt)
        target_cal = build_calendar_features(target_dt)
        base_is_offday = base_cal["비근무일여부"]
        target_is_offday = target_cal["비근무일여부"]

        carry_known = int(
            target_is_offday == 1
            and (base_is_offday == 1 or (base_is_offday == 0 and base_dt.hour >= 20))
        )

        # 서브모델 라우팅
        if bucket == "short":
            sub_key = "offday" if target_is_offday == 1 else "workday"
        elif bucket == "mid":
            if target_is_offday == 0:
                sub_key = "workday"
            else:
                sub_key = "offday_carry_known" if carry_known == 1 else "offday_carry_unknown"
        else:  # long
            sub_key = "offday_carry_unknown" if target_is_offday == 1 else "workday"

        sub_dict = self._get_oneshot_submodel(bucket, sub_key)

        # 기본 캘린더·예보거리 피처
        feat: dict[str, float] = {
            "horizon_h": float(horizon_h),
            "horizon_decay": float(np.exp(-horizon_h / 6.0)),
            "월": float(target_cal["월"]),
            "요일코드": float(target_cal["요일코드"]),
            "시": float(target_cal["시"]),
            "시_sin": float(target_cal["시_sin"]),
            "시_cos": float(target_cal["시_cos"]),
            "월_sin": float(target_cal["월_sin"]),
            "월_cos": float(target_cal["월_cos"]),
            "공휴일여부": float(target_cal["공휴일여부"]),
            "명절구간여부": float(target_cal["명절구간여부"]),
            "금요일여부": float(int(target_cal["요일코드"] == 4 and target_is_offday == 0)),
            "월요일새벽여부": float(
                int(target_cal["요일코드"] == 0 and target_is_offday == 0 and target_cal["시"] <= 5)
            ),
        }

        # target_dt 시점 기상 + 당일/출퇴근 집계
        target_w = self._get_weather_at(weather_df, target_dt)
        feat["강수량(mm)"] = float(target_w["강수량(mm)"])
        feat["적설(cm)"] = float(target_w["적설(cm)"])
        feat["겨울체감온도"] = float(target_w["겨울체감온도"])

        target_day_start = target_dt.normalize()
        target_day_end = target_day_start + pd.Timedelta(hours=23)
        day_w = weather_df.loc[(weather_df.index >= target_day_start) & (weather_df.index <= target_day_end)]
        upto_target_w = weather_df.loc[(weather_df.index >= target_day_start) & (weather_df.index <= target_dt)]
        prev3h_w = weather_df.loc[
            (weather_df.index >= target_dt - pd.Timedelta(hours=2)) & (weather_df.index <= target_dt)
        ]

        feat["당일누적_강수"] = float(upto_target_w["강수량(mm)"].sum()) if not upto_target_w.empty else 0.0
        feat["직전3시간_강수합"] = float(prev3h_w["강수량(mm)"].sum()) if not prev3h_w.empty else 0.0

        day_max_p = float(day_w["강수량(mm)"].max()) if not day_w.empty else 0.0
        day_sum_p = float(day_w["강수량(mm)"].sum()) if not day_w.empty else 0.0
        day_max_s = float(day_w["적설(cm)"].max()) if not day_w.empty else 0.0
        day_mean_wt = float(day_w["겨울체감온도"].mean()) if not day_w.empty else float(target_w["겨울체감온도"])

        am_w = day_w[(day_w.index.hour >= 6) & (day_w.index.hour <= 9)]
        pm_w = day_w[(day_w.index.hour >= 16) & (day_w.index.hour <= 20)]

        am_max_p = float(am_w["강수량(mm)"].max()) if not am_w.empty else 0.0
        am_sum_p = float(am_w["강수량(mm)"].sum()) if not am_w.empty else 0.0
        am_max_s = float(am_w["적설(cm)"].max()) if not am_w.empty else 0.0

        pm_max_p = float(pm_w["강수량(mm)"].max()) if not pm_w.empty else 0.0
        pm_sum_p = float(pm_w["강수량(mm)"].sum()) if not pm_w.empty else 0.0
        pm_max_s = float(pm_w["적설(cm)"].max()) if not pm_w.empty else 0.0

        feat["일최대_강수량"] = day_max_p
        feat["일누적_강수량"] = day_sum_p
        feat["일최대_적설"] = day_max_s
        feat["일평균_겨울체감"] = day_mean_wt
        feat["출근최대_강수"] = am_max_p
        feat["출근누적_강수"] = am_sum_p
        feat["출근최대_적설"] = am_max_s
        feat["퇴근최대_강수"] = pm_max_p
        feat["퇴근누적_강수"] = pm_sum_p
        feat["퇴근최대_적설"] = pm_max_s
        feat["출근무강수_우천이상치"] = float(
            int((day_max_p >= 5.0 or day_max_s >= 1.0) and am_max_p < 1.5 and am_max_s < 0.5)
        )

        # 직전 근무일 피처 (과거 기상 부재 시 명세서 폴백 적용)
        prev_wd_date = self._find_prev_workday(target_dt.date())
        feat["직전근무일_경과일"] = float(np.clip((target_dt.date() - prev_wd_date).days, 1, 7))

        pw_start = pd.Timestamp(prev_wd_date)
        pw_end = pw_start + pd.Timedelta(hours=23)
        pw_w = weather_df.loc[(weather_df.index >= pw_start) & (weather_df.index <= pw_end)]

        if pw_w.empty:
            feat["직전근무일_지속퇴근강수"] = 0.0
            feat["직전근무일_퇴근강수시간수"] = 0.0
            feat["직전근무일_퇴근겨울체감"] = day_mean_wt
            feat["직전근무일_퇴근한파플래그"] = 0.0
        else:
            pw_am = pw_w[(pw_w.index.hour >= 6) & (pw_w.index.hour <= 9)]
            pw_pm = pw_w[(pw_w.index.hour >= 16) & (pw_w.index.hour <= 20)]
            pw_pm_late = pw_w[(pw_w.index.hour >= 18) & (pw_w.index.hour <= 20)]

            pw_am_max_p = float(pw_am["강수량(mm)"].max()) if not pw_am.empty else 0.0
            pw_am_max_s = float(pw_am["적설(cm)"].max()) if not pw_am.empty else 0.0
            pw_pm_sum_p = float(pw_pm["강수량(mm)"].sum()) if not pw_pm.empty else 0.0
            pw_pm_late_sum = float(pw_pm_late["강수량(mm)"].sum()) if not pw_pm_late.empty else 0.0
            pw_pm_rain_hrs = int((pw_pm["강수량(mm)"] >= 0.5).sum()) if not pw_pm.empty else 0
            pw_pm_max_s = float(pw_pm["적설(cm)"].max()) if not pw_pm.empty else 0.0

            sustained_cond = (pw_am_max_p < 1.5 and pw_am_max_s < 0.5) and (
                pw_pm_late_sum >= 0.5 or pw_pm_rain_hrs >= 2 or pw_pm_max_s >= 0.5
            )
            feat["직전근무일_지속퇴근강수"] = pw_pm_sum_p if sustained_cond else 0.0
            feat["직전근무일_퇴근강수시간수"] = float(pw_pm_rain_hrs) if sustained_cond else 0.0

            pw_pm_wt = float(pw_pm["겨울체감온도"].mean()) if not pw_pm.empty else day_mean_wt
            feat["직전근무일_퇴근겨울체감"] = pw_pm_wt
            feat["직전근무일_퇴근한파플래그"] = float(int(pw_pm_wt <= 2.0))

        # 베이스라인 중앙값 / 평균 피처
        feat.update(self._compute_baseline_features(df_hist, target_cal))

        # 기준시점(base_dt) 재고·유량 및 윈도우 피처
        base_row = df_hist.loc[base_dt]
        feat["기준시점_거치대수량"] = float(base_row["거치대수량"])
        feat["기준시점_대여건수"] = float(base_row["대여건수"])
        feat["기준시점_반납건수"] = float(base_row["반납건수"])
        feat["기준시점_순증감량"] = float(base_row["순증감량"])

        dt_3h_ago = base_dt - pd.Timedelta(hours=3)
        feat["기준시점_거치대_3h변화량"] = (
            float(base_row["거치대수량"] - df_hist.loc[dt_3h_ago, "거치대수량"])
            if dt_3h_ago in df_hist.index
            else np.nan
        )

        for w in (3, 6, 12):
            w_start = base_dt - pd.Timedelta(hours=w - 1)
            win = df_hist.loc[(df_hist.index >= w_start) & (df_hist.index <= base_dt)]
            feat[f"기준시점_{w}h평균_거치대"] = float(win["거치대수량"].mean()) if not win.empty else np.nan

            # 12h 등 누적 유량은 구간이 충분히 채워지지 않으면 과소추정 방지를 위해 NaN 처리
            if len(win) >= w:
                feat[f"기준시점_{w}h누적_대여"] = float(win["대여건수"].sum())
                feat[f"기준시점_{w}h누적_반납"] = float(win["반납건수"].sum())
                feat[f"기준시점_{w}h누적_순증감"] = float(win["순증감량"].sum())
            else:
                feat[f"기준시점_{w}h누적_대여"] = np.nan
                feat[f"기준시점_{w}h누적_반납"] = np.nan
                feat[f"기준시점_{w}h누적_순증감"] = np.nan

        # 이월확정 재고 피처
        if carry_known == 1:
            feat["이월확정_기준재고"] = float(base_row["거치대수량"])
            feat["이월확정_6h평균재고"] = feat["기준시점_6h평균_거치대"]
        else:
            feat["이월확정_기준재고"] = np.nan
            feat["이월확정_6h평균재고"] = np.nan

        pw_23h = pw_start + pd.Timedelta(hours=23)
        pw_22h = pw_start + pd.Timedelta(hours=22)
        if base_dt >= pw_23h and pw_23h in df_hist.index:
            feat["직전근무일23시_실측재고"] = float(df_hist.loc[pw_23h, "거치대수량"])
        elif base_dt >= pw_22h and pw_22h in df_hist.index:
            feat["직전근무일23시_실측재고"] = float(df_hist.loc[pw_22h, "거치대수량"])
        else:
            feat["직전근무일23시_실측재고"] = np.nan

        # Critical Rule: short 버킷 교차 레짐 유량 마스킹
        if bucket == "short" and base_is_offday != target_is_offday:
            for k in list(feat.keys()):
                if k.startswith("기준시점_") and any(tok in k for tok in ("대여", "반납", "순증감")):
                    feat[k] = np.nan

        # 2-Part 추론 (Ridge 베이스 + HGBR 잔차 + 역변환)
        ridge_pipe = sub_dict.get("ridge_pipe")
        hgbr = sub_dict["hgbr"]

        feature_names_in = list(
            sub_dict.get("feature_names_in")
            or getattr(hgbr, "feature_names_in_", [])
        )
        active_linear_cols = list(sub_dict.get("active_linear_cols") or [])

        X_full = pd.DataFrame([{c: feat.get(c, np.nan) for c in feature_names_in}], columns=feature_names_in)

        if ridge_pipe is not None and active_linear_cols:
            X_lin = pd.DataFrame([{c: feat.get(c, np.nan) for c in active_linear_cols}], columns=active_linear_cols)
            for col in active_linear_cols:
                if not col.endswith(("_sin", "_cos")):
                    val = X_lin[col].astype(float)
                    X_lin[col] = np.where(val.isna(), np.nan, np.log1p(np.clip(val, 0.0, None)))
            base_pred = float(ridge_pipe.predict(X_lin)[0])
        else:
            base_pred = 0.0

        res_pred = float(hgbr.predict(X_full)[0])

        max_y_tr = sub_dict.get("max_y_tr")
        upper_bound = float(max_y_tr) + float(np.log(2.0)) if max_y_tr is not None and np.isfinite(max_y_tr) else None
        pred_tr = float(np.clip(base_pred + res_pred, 0.0, upper_bound))

        use_log_target = bool(sub_dict.get("use_log_target", True))
        y_hat = float(np.clip(np.expm1(pred_tr), 0.0, None)) if use_log_target else float(np.clip(pred_tr, 0.0, None))

        return y_hat, f"{bucket}/{sub_key}"

    # =========================================================================
    # 7. 외부 호출 진입점 (predict)
    # =========================================================================
    def predict(
        self,
        target_dt_input: datetime | str,
        conn_factory: Callable,
        now: Optional[datetime] = None,
    ) -> dict[str, Any]:
        # target_dt 정규화 (KST 기준 tz 제거 후 정시 내림)
        ts = pd.Timestamp(target_dt_input)
        if ts.tzinfo is not None:
            ts = ts.tz_convert("Asia/Seoul").tz_localize(None)
        target_dt = ts.floor("h")

        current_kst = now or datetime.now(KST)
        current_hour = pd.Timestamp(current_kst).tz_convert("Asia/Seoul").tz_localize(None).floor("h") \
            if current_kst.tzinfo is not None else pd.Timestamp(current_kst).floor("h")

        base_dt = self._resolve_base_dt(conn_factory, current_hour)
        if base_dt is None:
            raise ForecastError(503, f"정거장 {self.station_id}의 관측 이력이 DB에 존재하지 않습니다.")

        horizon_h = int((target_dt - base_dt).total_seconds() // 3600)
        is_stale = (current_hour - base_dt) >= pd.Timedelta(hours=6)

        # 라우팅 분기 1: h <= 0 (과거·현재 시점 실측 반환 또는 400)
        if horizon_h <= 0:
            obs = self._fetch_observed_row(conn_factory, target_dt)
            if obs and obs.get("available_bikes") is not None:
                obs_val = float(obs["available_bikes"])
                return {
                    "station_id": self.station_id,
                    "base_dt": base_dt.isoformat(),
                    "target_dt": target_dt.isoformat(),
                    "horizon_h": horizon_h,
                    "model_used": "observed",
                    "submodel_key": "observed",
                    "predicted_bikes": round(obs_val, 2),
                    "predicted_bikes_int": int(round(obs_val)),
                    "is_stale": is_stale,
                    "fallback_mode": False,
                    "imputed_history_hours": 0,
                }
            raise ForecastError(
                400,
                f"요청 시각({target_dt})은 기준 시각({base_dt}) 이전/동일 시점이며 실측 보유량이 없습니다.",
            )

        # 라우팅 분기 2: h > 48 거부
        if horizon_h > 48:
            raise ForecastError(
                422,
                f"예측 범위 초과 (horizon_h={horizon_h}h). 최대 48시간 이내 시각만 요청 가능합니다.",
            )

        # DB 이력 및 기상 조회
        df_hist_raw = self._fetch_station_history_168h(conn_factory, base_dt)
        df_weather_raw = self._fetch_weather_timeline(conn_factory, base_dt, target_dt)
        weather_df = self._clean_weather(df_weather_raw, target_dt)

        # 이력 재구성 + 1시간 재귀 모델 기반 결측치 보간
        df_hist, ts_buffers, imputed_count, all_null_fallback = (
            self._reconstruct_history_with_recursive_imputation(df_hist_raw, base_dt, weather_df)
        )

        # 전체 구간 available_bikes가 NULL일 때 프로필 중앙값 정적 폴백
        if all_null_fallback:
            t_cal = build_calendar_features(target_dt)
            fallback_pred = max(
                0.0,
                self._lookup_profile_median(t_cal["regime"], "거치대수량", t_cal["요일코드"], t_cal["시"]),
            )
            return {
                "station_id": self.station_id,
                "base_dt": base_dt.isoformat(),
                "target_dt": target_dt.isoformat(),
                "horizon_h": horizon_h,
                "model_used": "profile_median_fallback",
                "submodel_key": t_cal["regime"],
                "predicted_bikes": round(fallback_pred, 2),
                "predicted_bikes_int": max(0, int(round(fallback_pred))),
                "is_stale": is_stale,
                "fallback_mode": True,
                "imputed_history_hours": 0,
            }

        # 라우팅 분기 3: 1 <= h <= 6 (재귀 2단계 LightGBM)
        if 1 <= horizon_h <= 6:
            y_hat, sub_key = self._predict_recursive_rollout(base_dt, horizon_h, ts_buffers, weather_df)
            model_used = "recursive_2stage_lgbm"
        # 라우팅 분기 4: 7 <= h <= 48 (원샷 Ridge + HGBR)
        else:
            y_hat, sub_key = self._predict_oneshot(base_dt, target_dt, horizon_h, df_hist, weather_df)
            model_used = "oneshot_ridge_hgbr"

        y_hat = max(0.0, float(y_hat))
        return {
            "station_id": self.station_id,
            "base_dt": base_dt.isoformat(),
            "target_dt": target_dt.isoformat(),
            "horizon_h": horizon_h,
            "model_used": model_used,
            "submodel_key": sub_key,
            "predicted_bikes": round(y_hat, 2),
            "predicted_bikes_int": max(0, int(round(y_hat))),
            "is_stale": is_stale,
            "fallback_mode": False,
            "imputed_history_hours": imputed_count,
        }


class Station4457Predictor(HybridStationPredictor):
    """4457번 정거장 전용 예측기 (필요 시 정거장 특화 전처리 오버라이드 가능)"""

    def __init__(self, models_dir: str | Path = "models"):
        super().__init__(station_id=4457, models_dir=models_dir)


def create_predictor(models_dir: str | Path = "models") -> HybridStationPredictor:
    return Station4457Predictor(models_dir=models_dir)
