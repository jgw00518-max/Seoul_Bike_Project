from __future__ import annotations

import math
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Optional
from zoneinfo import ZoneInfo

import joblib
import numpy as np
import pandas as pd

from model_4457 import ForecastError, predict_frame

KST = ZoneInfo("Asia/Seoul")

AI1_MAIN_FEATURES: list[str] = [
    "시간_sin", "시간_cos", "월요일", "화요일", "수요일", "목요일", "금요일", "토요일",
    "예측시간간격", "현재보유량", "168시간전보유량", "이전날짜동일시간보유량", "일주일전동일시간보유량",
]
AI1_FALLBACK_FEATURES: list[str] = [
    "시간_sin", "시간_cos", "월요일", "화요일", "수요일", "목요일", "금요일", "토요일",
    "예측시간간격", "현재보유량",
]
AI2_FALLBACK_FEATURES: list[str] = [
    "AI1_예측값", "예측시간간격", "시간_sin", "시간_cos",
    "월요일", "화요일", "수요일", "목요일", "금요일", "토요일",
    "사용모델_LightGBM", "사용모델_XGBoost",
]


def _safe_float(val: Any, default: float = np.nan) -> float:
    if val is None:
        return default
    try:
        f = float(val)
        return f if np.isfinite(f) else default
    except (TypeError, ValueError):
        return default


def _safe_non_neg(val: Any) -> float:
    f = _safe_float(val, np.nan)
    return f if (np.isfinite(f) and f >= 0.0) else np.nan


def _find_bin_label(val: float, bins: list[Optional[float]], labels: list[str], right_closed: bool = True) -> Optional[str]:
    if not np.isfinite(val) or not bins or len(bins) != len(labels) + 1:
        return None
    for i, label in enumerate(labels):
        lo = -math.inf if bins[i] is None else float(bins[i])
        hi = math.inf if bins[i + 1] is None else float(bins[i + 1])
        if right_closed:
            if (lo < val <= hi) or (i == 0 and lo == -math.inf and val <= hi):
                return label
        else:
            if lo <= val < hi:
                return label
    return None


class Station1231Predictor:
    """1231번(잠실역 6번출구) AI1(LightGBM/XGBoost/Baseline) + AI2(LinearRegression) + D 통합결합 예측기"""

    def __init__(self, models_dir: str | Path = "models", station_id: int = 1231):
        self.station_id = int(station_id)
        self.models_dir = Path(models_dir)
        self.artifact_path = self._resolve_artifact_path()
        self.bundle: dict[str, Any] = joblib.load(self.artifact_path)

        self.model_version: str = str(self.bundle.get("model_version") or "1.0.0")
        self.ai1_models: dict[str, Any] = self.bundle["ai1_models"]
        self.ai2_models: dict[str, Any] = self.bundle["ai2_models"]
        self.baseline: dict[str, Any] = self.bundle.get("baseline") or {}

        ai1_feat_cfg = self.bundle.get("ai1_features") or {}
        ai2_feat_cfg = self.bundle.get("ai2_features") or {}
        self.ai1_main_cols: list[str] = list(ai1_feat_cfg.get("main") or AI1_MAIN_FEATURES)
        self.ai1_fb_cols: list[str] = list(ai1_feat_cfg.get("fallback") or AI1_FALLBACK_FEATURES)
        self.ai2_fb_cols: list[str] = list(ai2_feat_cfg.get("fallback") or AI2_FALLBACK_FEATURES)

        self.final_cfg: dict[str, Any] = self.bundle.get("final_config") or {}
        self.interval_cfg: dict[str, Any] = self.bundle.get("interval_config") or {}

        # group_alpha_weights 빠른 조회용 맵
        self.group_alpha_map: dict[tuple[str, str], float] = {}
        for item in self.final_cfg.get("group_alpha_weights") or []:
            sg = item.get("stock_group")
            hg = item.get("horizon_group")
            al = _safe_float(item.get("alpha"), np.nan)
            if sg and hg and np.isfinite(al):
                self.group_alpha_map[(str(sg), str(hg))] = al

        # interval_config.parameters 빠른 조회용 맵
        self.interval_map: dict[int, tuple[float, float]] = {}
        for item in self.interval_cfg.get("parameters") or []:
            h_key = item.get("예측시간간격")
            if h_key is not None:
                lo = _safe_float(item.get("하한보정값"), 0.0)
                hi = _safe_float(item.get("상한보정값"), 0.0)
                self.interval_map[int(h_key)] = (lo, hi)

    def _resolve_artifact_path(self) -> Path:
        candidates = [
            self.models_dir / f"station_{self.station_id}.joblib",
            self.models_dir / f"station_{self.station_id}_model.joblib",
        ]
        for p in candidates:
            if p.exists():
                return p
        raise FileNotFoundError(f"정거장 {self.station_id} 모델 파일을 찾을 수 없습니다: {[str(c) for c in candidates]}")

    def _resolve_origin_dt(self, conn_factory: Callable, current_hour: pd.Timestamp) -> Optional[pd.Timestamp]:
        sql = """
            SELECT MAX(dt) AS forecast_origin
            FROM bike_hourly_history
            WHERE station_id = %s AND dt <= %s AND available_bikes IS NOT NULL AND available_bikes >= 0
        """
        conn = conn_factory()
        try:
            with conn.cursor() as cur:
                cur.execute(sql, (self.station_id, current_hour.strftime("%Y-%m-%d %H:00:00")))
                row = cur.fetchone()
                if not row or row["forecast_origin"] is None:
                    return None
                return pd.Timestamp(row["forecast_origin"]).tz_localize(None).floor("h")
        finally:
            conn.close()

    def _fetch_stock_map(self, conn_factory: Callable, origin_dt: pd.Timestamp) -> dict[pd.Timestamp, float]:
        start_dt = origin_dt - pd.Timedelta(hours=168)
        sql = """
            SELECT dt, available_bikes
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

        stock_map: dict[pd.Timestamp, float] = {}
        for r in rows:
            ts = pd.Timestamp(r["dt"]).tz_localize(None).floor("h")
            val = _safe_non_neg(r.get("available_bikes"))
            if np.isfinite(val):
                stock_map[ts] = val
        return stock_map

    def _baseline_predict(self, t_dt: pd.Timestamp) -> float:
        wh_mean = self.baseline.get("weekday_hour_mean") or {}
        h_mean = self.baseline.get("hour_mean") or {}
        g_mean = _safe_float(self.baseline.get("global_mean"), 0.0)
        val = wh_mean.get((int(t_dt.dayofweek), int(t_dt.hour)))
        if val is None or not np.isfinite(val):
            val = h_mean.get(int(t_dt.hour), g_mean)
        return max(0.0, _safe_float(val, g_mean))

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

        stock_map = self._fetch_stock_map(conn_factory, origin_dt)

        if horizon_h <= 0:
            if target_dt in stock_map:
                val = round(stock_map[target_dt], 2)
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
                }]
            raise ForecastError(422, f"요청 시각({target_dt})은 기준 시각({origin_dt}) 이전/동일 시점입니다.")

        if horizon_h < 1 or horizon_h > 48:
            raise ForecastError(422, f"예측 범위(1~48시간)를 벗어났습니다: horizon={horizon_h}h")

        # 48행 전체 피처 프레임 생성 (명세서 규칙: 보간 금지, 행별 모델 선택 금지)
        cur_stock = stock_map.get(origin_dt, np.nan)
        lag168_origin = stock_map.get(origin_dt - pd.Timedelta(hours=168), np.nan)

        rows_48: list[dict[str, float]] = []
        target_dts: list[pd.Timestamp] = []
        for h in range(1, 49):
            t_dt = origin_dt + pd.Timedelta(hours=h)
            target_dts.append(t_dt)
            wd = int(t_dt.dayofweek)
            hr = int(t_dt.hour)
            prev_day_dt = t_dt - pd.Timedelta(hours=24 * math.ceil(h / 24.0))
            prev_week_dt = t_dt - pd.Timedelta(hours=168)

            rows_48.append({
                "시간_sin": float(np.sin(2.0 * np.pi * hr / 24.0)),
                "시간_cos": float(np.cos(2.0 * np.pi * hr / 24.0)),
                "월요일": 1 if wd == 0 else 0,
                "화요일": 1 if wd == 1 else 0,
                "수요일": 1 if wd == 2 else 0,
                "목요일": 1 if wd == 3 else 0,
                "금요일": 1 if wd == 4 else 0,
                "토요일": 1 if wd == 5 else 0,
                "예측시간간격": h,
                "현재보유량": cur_stock,
                "168시간전보유량": lag168_origin,
                "이전날짜동일시간보유량": stock_map.get(prev_day_dt, np.nan),
                "일주일전동일시간보유량": stock_map.get(prev_week_dt, np.nan),
            })

        df_48 = pd.DataFrame(rows_48)

        # 1) AI1 라우팅 (48행 전체 유효성 검사)
        X1_main = df_48[self.ai1_main_cols]
        X1_fb = df_48[self.ai1_fb_cols]

        if np.isfinite(X1_main.to_numpy(dtype=float)).all():
            ai1_route = "E_주력모델"
            ai1_preds = np.maximum(0.0, np.asarray(predict_frame(self.ai1_models["main"], X1_main), dtype=float))
        elif np.isfinite(X1_fb.to_numpy(dtype=float)).all():
            ai1_route = "B_대체모델"
            ai1_preds = np.maximum(0.0, np.asarray(self.ai1_models["fallback"].predict(X1_fb), dtype=float))
        else:
            ai1_route = "A_Baseline"
            ai1_preds = np.array([self._baseline_predict(t_dt) for t_dt in target_dts], dtype=float)

        # 2) AI2 라우팅 (현재 DB에 잔차 이력 테이블 미구축 -> AI2_대체 12피처 사용)
        df_ai2 = pd.DataFrame({
            "AI1_예측값": ai1_preds,
            "예측시간간격": df_48["예측시간간격"],
            "시간_sin": df_48["시간_sin"],
            "시간_cos": df_48["시간_cos"],
            "월요일": df_48["월요일"],
            "화요일": df_48["화요일"],
            "수요일": df_48["수요일"],
            "목요일": df_48["목요일"],
            "금요일": df_48["금요일"],
            "토요일": df_48["토요일"],
            "사용모델_LightGBM": 1 if ai1_route == "E_주력모델" else 0,
            "사용모델_XGBoost": 1 if ai1_route == "B_대체모델" else 0,
        })
        X2_fb = df_ai2[self.ai2_fb_cols]
        if np.isfinite(X2_fb.to_numpy(dtype=float)).all():
            ai2_route = "AI2_대체"
            ai2_res = np.asarray(self.ai2_models["fallback"].predict(X2_fb), dtype=float)
        else:
            ai2_route = "보정없음"
            ai2_res = np.zeros(48, dtype=float)

        # 3) 요청 horizon_h 행에 대해 최종 D 통합결합 + 구간 + 0대 위험 계산
        def point(hour):
            idx = hour - 1
            ai1_val = float(ai1_preds[idx])
            ai2_val = float(ai2_res[idx])

            stock_group = _find_bin_label(
                ai1_val,
                self.final_cfg.get("predicted_stock_bins") or [],
                self.final_cfg.get("predicted_stock_labels") or [],
                bool(self.final_cfg.get("bin_right_closed", True)),
            )
            horizon_group = _find_bin_label(
                float(hour),
                self.final_cfg.get("horizon_bins") or [],
                self.final_cfg.get("horizon_labels") or [],
                bool(self.final_cfg.get("bin_right_closed", True)),
            )

            alpha_weights = self.final_cfg.get("alpha_weights") or {}
            alpha = self.group_alpha_map.get(
                (stock_group or "", horizon_group or ""),
                _safe_float(alpha_weights.get(str(hour)), 1.0),
            )
            group_corrected = max(0.0, ai1_val + alpha * ai2_val)

            blend_weights = self.final_cfg.get("blend_weights") or {}
            beta_h = _safe_float(blend_weights.get(str(hour)), 0.0)
            if np.isfinite(cur_stock):
                final_d = max(0.0, beta_h * cur_stock + (1.0 - beta_h) * group_corrected)
            else:
                final_d = group_corrected

            offsets = self.interval_map.get(hour)
            lower_bound, upper_bound = (
                (round(max(0.0, final_d + offsets[0]), 2), round(max(0.0, final_d + offsets[1]), 2))
                if offsets is not None else (None, None)
            )

            zero_thresh = _safe_float((self.final_cfg.get("zero_risk_thresholds") or {}).get(str(hour)), 0.0)
            zero_risk = bool(final_d <= zero_thresh)

            clean_pred = round(max(0.0, final_d), 2)
            return {
                "station_id": self.station_id,
                "base_dt": origin_dt.isoformat(),
                "target_dt": target_dts[idx].isoformat(),
                "horizon_h": hour,
                "model_used": "D_통합결합모델",
                "submodel_key": f"{ai1_route}+{ai2_route}",
                "predicted_bikes": clean_pred,
                "predicted_bikes_int": max(0, int(round(clean_pred))),
                "is_stale": is_stale,
                "fallback_mode": ai1_route != "E_주력모델",
                # 1231 명세서 확장 필드
                "model_version": self.model_version,
                "forecast_origin": origin_dt.to_pydatetime().replace(tzinfo=KST).isoformat(),
                "target_at": target_dts[idx].to_pydatetime().replace(tzinfo=KST).isoformat(),
                "horizon": hour,
                "predicted_count": clean_pred,
                "ai1_prediction": round(ai1_val, 2),
                "ai2_residual_prediction": round(ai2_val, 2),
                "lower_bound": lower_bound,
                "upper_bound": upper_bound,
                "nominal_coverage": float(self.interval_cfg.get("nominal_coverage", 0.95)),
                "zero_risk": zero_risk,
                "ai1_route": ai1_route,
                "ai2_route": ai2_route,
                "generated_at": as_of_kst.isoformat(),
            }

        hours = range(1, horizon_h + 1) if series else (horizon_h,)
        return [point(hour) for hour in hours]


def create_predictor(models_dir: str | Path = "models") -> Station1231Predictor:
    return Station1231Predictor(models_dir=models_dir, station_id=1231)
