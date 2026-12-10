from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Optional
from zoneinfo import ZoneInfo

import joblib
import numpy as np
import pandas as pd

from model_4457 import ForecastError, is_kr_holiday

KST = ZoneInfo("Asia/Seoul")

BIKE4_FLOW_COLS: list[str] = [
    "월", "요일", "시", "공휴일",
    "기온(°C)", "강수량(mm)", "습도(%)", "풍속(m/s)",
    "대여건수_1시간전", "반납건수_1시간전",
    "대여건수_2시간전", "반납건수_2시간전",
    "대여건수_3시간전", "반납건수_3시간전",
    "대여건수_24시간전", "반납건수_24시간전",
    "대여건수_168시간전", "반납건수_168시간전",
]
BIKE4_RESIDUAL_COLS: list[str] = BIKE4_FLOW_COLS + ["대여건수_예측", "반납건수_예측"]
BIKE4_STOCK_COLS: list[str] = BIKE4_RESIDUAL_COLS + [
    "현재거치수",
    "대여반납만_반영한_거치수",
    "대여건수_오차보정",
    "반납건수_오차보정",
    "대여건수_보정예측",
    "반납건수_보정예측",
]
BIKE5_CORRECTION_COLS: list[str] = [
    "bike4", "예측 거리", "목표 월", "목표 요일", "목표 시각", "시작 시각",
    "시작 거치 수", "직전 1시간 순변화", "직전 3시간 순변화",
    "직전 3시간 평균", "직전 24시간 평균",
    "시작 전날 같은 시각", "목표 전날 같은 시각", "목표 일주일 전 같은 시각",
    "목표 한 시간 순유입 예측", "시작 이후 누적 순유입 예측",
    "목표 기온", "목표 강수량",
]


def _safe_float(val: Any, default: float = np.nan) -> float:
    if val is None:
        return default
    try:
        f = float(val)
        return f if np.isfinite(f) else default
    except (TypeError, ValueError):
        return default


def _safe_non_neg(val: Any, default: float = np.nan) -> float:
    f = _safe_float(val, default)
    if np.isnan(f) or f < 0.0:
        return default
    return f


def _match_group_key(mapping: dict[Any, Any], is_weekend_or_holiday: bool) -> Any:
    """번들 dict에서 평일 / 주말·공휴일 키를 안전하게 탐색"""
    if not isinstance(mapping, dict) or not mapping:
        raise KeyError("모델 딕셔너리가 비어 있습니다.")
    if is_weekend_or_holiday:
        candidates = ("주말_공휴일", "주말·공휴일", "주말/공휴일", "주말", "휴일", "weekend_holiday", "weekend", "holiday", 1, True)
    else:
        candidates = ("평일", "weekday", "workday", 0, False)
    for c in candidates:
        if c in mapping:
            return c
    # 문자열 부분 일치 폴백
    for k in mapping.keys():
        ks = str(k)
        if is_weekend_or_holiday and any(tok in ks for tok in ("주말", "휴일", "weekend", "holiday")):
            return k
        if not is_weekend_or_holiday and any(tok in ks for tok in ("평일", "weekday", "work")):
            return k
    return next(iter(mapping.keys()))


def _get_flow_estimator(models_dict: dict[Any, Any], is_wh: bool, target_kor: str) -> Any:
    """bike4.models / bike4.error_models의 중첩 구조(group->target 또는 target->group) 자동 대응"""
    target_aliases = (target_kor, "rent" if target_kor == "대여건수" else "return", "rentals" if target_kor == "대여건수" else "returns")
    # 1) target이 바깥 키인 경우
    for t_key in target_aliases:
        if t_key in models_dict and isinstance(models_dict[t_key], dict):
            g_key = _match_group_key(models_dict[t_key], is_wh)
            return models_dict[t_key][g_key]
    # 2) group이 바깥 키인 경우
    g_key = _match_group_key(models_dict, is_wh)
    sub = models_dict[g_key]
    if isinstance(sub, dict):
        for t_key in target_aliases:
            if t_key in sub:
                return sub[t_key]
        return next(iter(sub.values()))
    return sub


class Station4870Predictor:
    """4870번(몽촌토성역 3번 출구) bike4 기본 재귀 + bike5 평일 잔차 보정 예측기"""

    def __init__(self, models_dir: str | Path = "models", station_id: int = 4870):
        self.station_id = int(station_id)
        self.models_dir = Path(models_dir)
        self.artifact_path = self._resolve_artifact_path()
        self.bundle: dict[str, Any] = joblib.load(self.artifact_path)

        self.bike4: dict[str, Any] = self.bundle.get("bike4") or self.bundle
        self.bike5: dict[str, Any] = self.bundle.get("bike5") or {}
        self.correction_features: list[str] = list(
            self.bundle.get("correction_features")
            or self.bike5.get("correction_features")
            or BIKE5_CORRECTION_COLS
        )
        self.trip_profile: Any = self.bike4.get("trip_profile") or self.bundle.get("trip_profile")
        self.weather_profile: Any = self.bike4.get("weather_profile") or self.bundle.get("weather_profile")

    def _resolve_artifact_path(self) -> Path:
        candidates = [
            self.models_dir / f"seoul-bike_{self.station_id}_stock_hybrid_train2023-2025.joblib",
            self.models_dir / f"station_{self.station_id}_hybrid.joblib",
            self.models_dir / f"station_{self.station_id}.joblib",
        ]
        for p in candidates:
            if p.exists():
                return p
        raise FileNotFoundError(f"정거장 {self.station_id} 모델 파일을 찾을 수 없습니다: {[str(c) for c in candidates]}")

    @staticmethod
    def _horizon_weight(h: int) -> float:
        if h <= 3:
            return 0.0
        if h <= 12:
            return 0.5
        return 0.75

    def _resolve_origin_dt(self, conn_factory: Callable, current_hour: pd.Timestamp) -> Optional[pd.Timestamp]:
        sql = """
            SELECT MAX(dt) AS max_dt
            FROM bike_hourly_history
            WHERE station_id = %s AND dt <= %s
              AND available_bikes IS NOT NULL AND available_bikes >= 0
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

    def _fetch_history(self, conn_factory: Callable, origin_dt: pd.Timestamp) -> pd.DataFrame:
        start_dt = origin_dt - pd.Timedelta(hours=168)
        sql = """
            SELECT dt, rent_count, return_count, available_bikes
            FROM bike_hourly_history
            WHERE station_id = %s AND dt BETWEEN %s AND %s
            ORDER BY dt ASC
        """
        conn = conn_factory()
        try:
            with conn.cursor() as cur:
                cur.execute(sql, (self.station_id, start_dt.strftime("%Y-%m-%d %H:00:00"), origin_dt.strftime("%Y-%m-%d %H:00:00")))
                rows = cur.fetchall()
        finally:
            conn.close()
        if not rows:
            return pd.DataFrame(columns=["dt", "rent_count", "return_count", "available_bikes"])
        df = pd.DataFrame(rows)
        df["dt"] = pd.to_datetime(df["dt"]).dt.tz_localize(None).dt.floor("h")
        return df.drop_duplicates(subset=["dt"], keep="last").sort_values("dt")

    def _fetch_weather(self, conn_factory: Callable, start_dt: pd.Timestamp, end_dt: pd.Timestamp) -> dict[pd.Timestamp, dict[str, float]]:
        sql = """
            SELECT dt, temperature, precipitation, humidity, wind_speed
            FROM weather_air_forecast
            WHERE dt BETWEEN %s AND %s
            ORDER BY dt ASC
        """
        conn = conn_factory()
        try:
            with conn.cursor() as cur:
                cur.execute(sql, (start_dt.strftime("%Y-%m-%d %H:00:00"), end_dt.strftime("%Y-%m-%d %H:00:00")))
                rows = cur.fetchall()
        finally:
            conn.close()

        wmap: dict[pd.Timestamp, dict[str, float]] = {}
        for r in rows:
            ts = pd.Timestamp(r["dt"]).tz_localize(None).floor("h")
            wmap[ts] = {
                "기온(°C)": _safe_float(r.get("temperature"), 15.0),
                "강수량(mm)": _safe_non_neg(r.get("precipitation"), 0.0),
                "습도(%)": float(np.clip(_safe_float(r.get("humidity"), 60.0), 0.0, 100.0)),
                "풍속(m/s)": _safe_non_neg(r.get("wind_speed"), 2.0),
            }
        return wmap

    def _lookup_weather(self, s_dt: pd.Timestamp, wmap: dict[pd.Timestamp, dict[str, float]]) -> tuple[dict[str, float], bool]:
        if s_dt in wmap:
            return wmap[s_dt], False
        # 가장 가까운 기상 행 폴백
        if wmap:
            nearest = min(wmap.keys(), key=lambda k: abs((k - s_dt).total_seconds()))
            return wmap[nearest], True
        return {"기온(°C)": 15.0, "강수량(mm)": 0.0, "습도(%)": 60.0, "풍속(m/s)": 2.0}, True

    def _predict_df(self, estimator: Any, row_dict: dict[str, float], default_cols: list[str]) -> float:
        cols = list(getattr(estimator, "feature_names_in_", default_cols))
        df_in = pd.DataFrame([{c: _safe_float(row_dict.get(c), np.nan) for c in cols}], columns=cols)
        return _safe_float(estimator.predict(df_in)[0], 0.0)

    def predict(self, target_dt_input: datetime | str, conn_factory: Callable, now: Optional[datetime] = None) -> dict[str, Any]:
        return self._forecast(target_dt_input, conn_factory, now, series=False)[0]

    def predict_series(self, target_dt_input: datetime | str, conn_factory: Callable, now: Optional[datetime] = None) -> list[dict[str, Any]]:
        return self._forecast(target_dt_input, conn_factory, now, series=True)

    def _forecast(self, target_dt_input, conn_factory, now, *, series):
        ts = pd.Timestamp(target_dt_input)
        if ts.tzinfo is not None:
            ts = ts.tz_convert("Asia/Seoul").tz_localize(None)
        if ts.minute != 0 or ts.second != 0 or ts.microsecond != 0:
            raise ForecastError(422, f"정시(HH:00:00)만 예측 요청할 수 있습니다: {target_dt_input}")
        target_dt = ts.floor("h")

        as_of_kst = now or datetime.now(KST)
        if as_of_kst.tzinfo is None:
            as_of_kst = as_of_kst.replace(tzinfo=KST)
        current_hour = pd.Timestamp(as_of_kst).tz_convert("Asia/Seoul").tz_localize(None).floor("h")

        origin_dt = self._resolve_origin_dt(conn_factory, current_hour)
        if origin_dt is None:
            raise ForecastError(503, f"정거장 {self.station_id}의 유효한 실측 보유량이 없습니다.")

        obs_delay_hours = int((current_hour - origin_dt).total_seconds() // 3600)
        is_stale = obs_delay_hours >= 6
        horizon_h = int((target_dt - origin_dt).total_seconds() // 3600)

        df_hist = self._fetch_history(conn_factory, origin_dt)
        obs_stock: dict[pd.Timestamp, float] = {}
        rent_buf: dict[pd.Timestamp, float] = {}
        return_buf: dict[pd.Timestamp, float] = {}

        for _, row in df_hist.iterrows():
            dt = pd.Timestamp(row["dt"])
            st = _safe_non_neg(row.get("available_bikes"), np.nan)
            if np.isfinite(st):
                obs_stock[dt] = st
            if dt < origin_dt:
                rent_buf[dt] = _safe_non_neg(row.get("rent_count"), 0.0)
                return_buf[dt] = _safe_non_neg(row.get("return_count"), 0.0)

        if horizon_h <= 0:
            if target_dt in obs_stock:
                val = round(obs_stock[target_dt], 2)
                return [{
                    "station_id": self.station_id,
                    "base_dt": origin_dt.isoformat(),
                    "target_dt": target_dt.isoformat(),
                    "horizon_h": horizon_h,
                    "model_used": "observed",
                    "submodel_key": "observed",
                    "predicted_bikes": val,
                    "predicted_bikes_int": max(0, int(round(val))),
                    "is_stale": is_stale,
                    "fallback_mode": False,
                    "data_quality": "normal",
                }]
            raise ForecastError(422, f"요청 시각({target_dt})은 기준 시각({origin_dt}) 이전/동일 시점입니다.")

        if horizon_h < 1 or horizon_h > 48:
            raise ForecastError(422, f"예측 범위(1~48시간)를 벗어났습니다: horizon={horizon_h}h")

        if origin_dt not in obs_stock:
            raise ForecastError(503, f"기준 시각({origin_dt})의 실측 보유량이 없습니다.")

        wmap = self._fetch_weather(conn_factory, origin_dt, target_dt - pd.Timedelta(hours=1))
        # 시작 시점(T) 보유량 요약 통계 (bike5용)
        b_T = obs_stock[origin_dt]
        b_T_m1 = obs_stock.get(origin_dt - pd.Timedelta(hours=1), np.nan)
        b_T_m3 = obs_stock.get(origin_dt - pd.Timedelta(hours=3), np.nan)
        b_T_m24 = obs_stock.get(origin_dt - pd.Timedelta(hours=24), np.nan)

        last3_vals = [obs_stock[origin_dt - pd.Timedelta(hours=i)] for i in range(3) if (origin_dt - pd.Timedelta(hours=i)) in obs_stock]
        last24_vals = [obs_stock[origin_dt - pd.Timedelta(hours=i)] for i in range(24) if (origin_dt - pd.Timedelta(hours=i)) in obs_stock]
        mean_3h = float(np.mean(last3_vals)) if len(last3_vals) >= 2 else np.nan
        mean_24h = float(np.mean(last24_vals)) if len(last24_vals) >= 12 else np.nan

        flow_models = self.bike4["models"]
        err_models = self.bike4["error_models"]
        stock_models = self.bike4["stock_models"]

        bike5_models = self.bike5.get("models") if isinstance(self.bike5, dict) else None
        if bike5_models is None and isinstance(self.bike5, dict):
            bike5_models = self.bike5

        cur_stock = b_T
        cum_net = 0.0
        weather_fallback_used = False
        latest_used_weather = origin_dt
        predictions = []

        for step in range(1, horizon_h + 1):
            s_dt = origin_dt + pd.Timedelta(hours=step - 1)
            t_dt = origin_dt + pd.Timedelta(hours=step)
            is_hol = 1 if is_kr_holiday(s_dt.date()) else 0
            is_wh = (s_dt.dayofweek in (5, 6)) or (is_hol == 1)

            w_rec, w_fb = self._lookup_weather(s_dt, wmap)
            if w_fb:
                weather_fallback_used = True
                if series and wmap:
                    nearest = min(wmap, key=lambda dt: abs(dt - s_dt))
                    latest_used_weather = max(latest_used_weather, nearest)

            # 1) bike4 flow (18 features)
            f_row: dict[str, float] = {
                "월": float(s_dt.month),
                "요일": float(s_dt.dayofweek),
                "시": float(s_dt.hour),
                "공휴일": float(is_hol),
                "기온(°C)": w_rec["기온(°C)"],
                "강수량(mm)": w_rec["강수량(mm)"],
                "습도(%)": w_rec["습도(%)"],
                "풍속(m/s)": w_rec["풍속(m/s)"],
            }
            for lag in (1, 2, 3, 24, 168):
                lag_dt = s_dt - pd.Timedelta(hours=lag)
                f_row[f"대여건수_{lag}시간전"] = _safe_non_neg(rent_buf.get(lag_dt), 0.0)
                f_row[f"반납건수_{lag}시간전"] = _safe_non_neg(return_buf.get(lag_dt), 0.0)

            est_rent = _get_flow_estimator(flow_models, is_wh, "대여건수")
            est_ret = _get_flow_estimator(flow_models, is_wh, "반납건수")
            raw_rent = max(0.0, self._predict_df(est_rent, f_row, BIKE4_FLOW_COLS))
            raw_ret = max(0.0, self._predict_df(est_ret, f_row, BIKE4_FLOW_COLS))

            # 2) bike4 flow residual (20 features)
            f_row["대여건수_예측"] = raw_rent
            f_row["반납건수_예측"] = raw_ret
            est_err_rent = _get_flow_estimator(err_models, is_wh, "대여건수")
            est_err_ret = _get_flow_estimator(err_models, is_wh, "반납건수")
            res_rent = self._predict_df(est_err_rent, f_row, BIKE4_RESIDUAL_COLS)
            res_ret = self._predict_df(est_err_ret, f_row, BIKE4_RESIDUAL_COLS)

            corr_rent = max(0.0, raw_rent + res_rent)
            corr_ret = max(0.0, raw_ret + res_ret)
            applied_err_rent = corr_rent - raw_rent
            applied_err_ret = corr_ret - raw_ret
            net_s = corr_ret - corr_rent
            cum_net += net_s

            # 3) bike4 stock (26 features)
            f_row["현재거치수"] = cur_stock
            f_row["대여반납만_반영한_거치수"] = max(0.0, cur_stock + net_s)
            f_row["대여건수_오차보정"] = applied_err_rent
            f_row["반납건수_오차보정"] = applied_err_ret
            f_row["대여건수_보정예측"] = corr_rent
            f_row["반납건수_보정예측"] = corr_ret

            st_key = _match_group_key(stock_models, is_wh)
            bike4_stock_t = max(0.0, self._predict_df(stock_models[st_key], f_row, BIKE4_STOCK_COLS))

            # 재귀 버퍼 업데이트 (bike5 결과는 되먹임하지 않음)
            rent_buf[s_dt] = corr_rent
            return_buf[s_dt] = corr_ret
            cur_stock = bike4_stock_t

            if not series and step != horizon_h:
                continue
            if latest_used_weather > s_dt:
                # A shorter forecast could not see this later weather slot.
                predictions.append(self.predict(t_dt, conn_factory, as_of_kst))
                continue

            base_pred = bike4_stock_t
            if not is_wh and isinstance(bike5_models, dict) and bike5_models:
                selected_model = "bike5"
                applied_weight = self._horizon_weight(step)
                if applied_weight > 0.0:
                    t_m24 = t_dt - pd.Timedelta(hours=24)
                    t_m168 = t_dt - pd.Timedelta(hours=168)
                    b5_row: dict[str, float] = {
                        "bike4": bike4_stock_t,
                        "예측 거리": float(step),
                        "목표 월": float(t_dt.month),
                        "목표 요일": float(t_dt.dayofweek),
                        "목표 시각": float(t_dt.hour),
                        "시작 시각": float(origin_dt.hour),
                        "시작 거치 수": b_T,
                        "직전 1시간 순변화": (b_T - b_T_m1) if np.isfinite(b_T_m1) else np.nan,
                        "직전 3시간 순변화": (b_T - b_T_m3) if np.isfinite(b_T_m3) else np.nan,
                        "직전 3시간 평균": mean_3h,
                        "직전 24시간 평균": mean_24h,
                        "시작 전날 같은 시각": b_T_m24,
                        "목표 전날 같은 시각": obs_stock.get(t_m24, np.nan) if t_m24 <= origin_dt else np.nan,
                        "목표 일주일 전 같은 시각": obs_stock.get(t_m168, np.nan) if t_m168 <= origin_dt else np.nan,
                        "목표 한 시간 순유입 예측": net_s,
                        "시작 이후 누적 순유입 예측": cum_net,
                        "목표 기온": w_rec["기온(°C)"],
                        "목표 강수량": w_rec["강수량(mm)"],
                    }
                    b5_key = _match_group_key(bike5_models, is_weekend_or_holiday=False)
                    b5_est = bike5_models[b5_key]
                    b5_res = self._predict_df(b5_est, b5_row, self.correction_features)
                    final_pred = max(0.0, bike4_stock_t + applied_weight * b5_res)
                else:
                    final_pred = bike4_stock_t
            else:
                selected_model = "bike4"
                applied_weight = 0.0
                final_pred = bike4_stock_t

            degraded_reasons = []
            if weather_fallback_used:
                degraded_reasons.append("weather_slot_fallback")
            if len(obs_stock) < 168:
                degraded_reasons.append(f"history_rows_{len(obs_stock)}_lt_168")
            if is_stale:
                degraded_reasons.append(f"stale_origin_delay_{obs_delay_hours}h")

            clean_pred = round(max(0.0, float(final_pred)), 2)
            predictions.append({
                "station_id": self.station_id,
                "base_dt": origin_dt.isoformat(),
                "target_dt": t_dt.isoformat(),
                "horizon_h": step,
                "model_used": f"hybrid_{selected_model}",
                "submodel_key": f"{selected_model}_w{applied_weight:.2f}",
                "predicted_bikes": clean_pred,
                "predicted_bikes_int": max(0, int(round(clean_pred))),
                "is_stale": is_stale,
                "fallback_mode": weather_fallback_used,
                # 4870 명세서 확장 필드
                "issue_time": origin_dt.to_pydatetime().replace(tzinfo=KST).isoformat(),
                "target_time": t_dt.to_pydatetime().replace(tzinfo=KST).isoformat(),
                "hours_ahead": step,
                "predicted_available_bikes": clean_pred,
                "base_prediction": round(max(0.0, float(base_pred)), 2),
                "selected_model": selected_model,
                "correction_weight": applied_weight,
                "data_quality": "normal" if not degraded_reasons else "degraded",
                "degraded_reasons": degraded_reasons,
            })

        return predictions


def create_predictor(models_dir: str | Path = "models") -> Station4870Predictor:
    return Station4870Predictor(models_dir=models_dir, station_id=4870)
