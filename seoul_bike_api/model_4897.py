from __future__ import annotations

from datetime import date, datetime
from pathlib import Path
from typing import Any, Callable, Optional
from zoneinfo import ZoneInfo

import joblib
import numpy as np
import pandas as pd

from model_4457 import ForecastError, is_kr_holiday

KST = ZoneInfo("Asia/Seoul")

DEFAULT_4897_FEATURES: list[str] = [
    "1시간 전 대여건수", "2시간 전 대여건수", "3시간 전 대여건수", "24시간 전 대여건수",
    "1시간 전 반납건수", "2시간 전 반납건수", "3시간 전 반납건수", "24시간 전 반납건수",
    "월",
    "1시간 전 거치대수량", "2시간 전 거치대수량", "3시간 전 거치대수량", "24시간 전 거치대수량",
    "평일", "주말",
    "48시간 전 대여건수", "48시간 전 반납건수", "48시간 전 거치대수량",
    "72시간 전 대여건수", "72시간 전 반납건수", "72시간 전 거치대수량",
    "168시간 전 대여건수", "168시간 전 반납건수", "168시간 전 거치대수량",
    "공휴일",
    "평일_새벽", "평일_출근", "평일_점심", "평일_근무", "평일_퇴근", "평일_야간",
    "주말_오전", "주말_오후",
    "대상_시간_sin", "대상_시간_cos",
    "전날 보유량 표준편차", "최근 24시간 평균 보유량", "최근 48시간 평균 보유량",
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


class Station4897Predictor:
    """4897번(잠실주공5단지1) 대여·반납 HGB 38피처 재귀 + 48h 직접 혼합 예측기"""

    def __init__(self, models_dir: str | Path = "models", station_id: int = 4897):
        self.station_id = int(station_id)
        self.models_dir = Path(models_dir)
        self.artifact_path = self._resolve_artifact_path()
        self.bundle: dict[str, Any] = joblib.load(self.artifact_path)

        self.flow_models: dict[str, Any] = self.bundle["flow_models"]
        self.direct_models: dict[int, Any] = self.bundle.get("direct_models") or {}
        raw_w48 = self.bundle.get("direct_weight_48h")
        self.direct_weight_48h: float = float(raw_w48) if raw_w48 is not None else 0.3
        self.feature_names: list[str] = list(self.bundle.get("feature_names") or DEFAULT_4897_FEATURES)

        # 번들 공휴일 + 런타임 한국 공휴일 통합
        self.bundle_holidays: set[date] = set()
        raw_hols = self.bundle.get("holiday_dates")
        if raw_hols is not None:
            for d in raw_hols:
                try:
                    self.bundle_holidays.add(pd.Timestamp(d).date())
                except Exception:
                    continue

    def _resolve_artifact_path(self) -> Path:
        candidates = [
            self.models_dir / f"jamsil{self.station_id}_hgb_walk_forward_train2023_2025_notebook40.joblib",
            self.models_dir / f"station_{self.station_id}_hgb.joblib",
            self.models_dir / f"station_{self.station_id}.joblib",
        ]
        for p in candidates:
            if p.exists():
                return p
        raise FileNotFoundError(f"정거장 {self.station_id} 모델 파일을 찾을 수 없습니다: {[str(c) for c in candidates]}")

    def _is_holiday(self, d: date) -> bool:
        return (d in self.bundle_holidays) or is_kr_holiday(d)

    def _resolve_origin_dt(self, conn_factory: Callable, current_hour: pd.Timestamp) -> Optional[pd.Timestamp]:
        sql = """
            SELECT dt FROM bike_hourly_history
            WHERE station_id = %s AND dt <= %s AND available_bikes IS NOT NULL AND available_bikes >= 0
            ORDER BY dt DESC LIMIT 1
        """
        conn = conn_factory()
        try:
            with conn.cursor() as cur:
                cur.execute(sql, (self.station_id, current_hour.strftime("%Y-%m-%d %H:00:00")))
                row = cur.fetchone()
                if not row or row["dt"] is None:
                    return None
                return pd.Timestamp(row["dt"]).tz_localize(None).floor("h")
        finally:
            conn.close()

    def _fetch_history(self, conn_factory: Callable, issue_dt: pd.Timestamp) -> pd.DataFrame:
        start_dt = issue_dt - pd.Timedelta(hours=169)
        sql = """
            SELECT dt, rent_count, return_count, available_bikes
            FROM bike_hourly_history
            WHERE station_id = %s AND dt BETWEEN %s AND %s
            ORDER BY dt ASC
        """
        conn = conn_factory()
        try:
            with conn.cursor() as cur:
                cur.execute(sql, (self.station_id, start_dt.strftime("%Y-%m-%d %H:00:00"), issue_dt.strftime("%Y-%m-%d %H:00:00")))
                rows = cur.fetchall()
        finally:
            conn.close()
        if not rows:
            return pd.DataFrame(columns=["dt", "rent_count", "return_count", "available_bikes"])
        df = pd.DataFrame(rows)
        df["dt"] = pd.to_datetime(df["dt"]).dt.tz_localize(None).dt.floor("h")
        return df.drop_duplicates(subset=["dt"], keep="last").sort_values("dt")

    def _build_38_features(
        self,
        t_dt: pd.Timestamp,
        cal_dt: pd.Timestamp,
        stock_buf: dict[pd.Timestamp, float],
        rent_buf: dict[pd.Timestamp, float],
        return_buf: dict[pd.Timestamp, float],
    ) -> dict[str, float]:
        # 전날 00~23시 보유량 표본 표준편차 (ddof=1, 최소 18개)
        prev_day_start = (t_dt - pd.Timedelta(days=1)).normalize()
        prev_day_vals = [
            stock_buf[prev_day_start + pd.Timedelta(hours=h)]
            for h in range(24)
            if (prev_day_start + pd.Timedelta(hours=h)) in stock_buf
            and np.isfinite(stock_buf[prev_day_start + pd.Timedelta(hours=h)])
        ]
        prev_day_std = float(np.std(prev_day_vals, ddof=1)) if len(prev_day_vals) >= 18 else np.nan

        # 최근 24시간 / 48시간 평균 보유량
        w24 = [stock_buf[t_dt - pd.Timedelta(hours=i)] for i in range(24) if np.isfinite(stock_buf.get(t_dt - pd.Timedelta(hours=i), np.nan))]
        w48 = [stock_buf[t_dt - pd.Timedelta(hours=i)] for i in range(48) if np.isfinite(stock_buf.get(t_dt - pd.Timedelta(hours=i), np.nan))]
        mean_24 = float(np.mean(w24)) if len(w24) >= 18 else np.nan
        mean_48 = float(np.mean(w48)) if len(w48) >= 36 else np.nan

        wd = int(cal_dt.dayofweek)
        hr = int(cal_dt.hour)
        is_wkday = 1 if wd < 5 else 0
        is_wkend = 1 if wd >= 5 else 0
        is_hol = 1 if self._is_holiday(cal_dt.date()) else 0

        return {
            "1시간 전 대여건수": _safe_float(rent_buf.get(t_dt - pd.Timedelta(hours=1))),
            "2시간 전 대여건수": _safe_float(rent_buf.get(t_dt - pd.Timedelta(hours=2))),
            "3시간 전 대여건수": _safe_float(rent_buf.get(t_dt - pd.Timedelta(hours=3))),
            "24시간 전 대여건수": _safe_float(rent_buf.get(t_dt - pd.Timedelta(hours=24))),
            "1시간 전 반납건수": _safe_float(return_buf.get(t_dt - pd.Timedelta(hours=1))),
            "2시간 전 반납건수": _safe_float(return_buf.get(t_dt - pd.Timedelta(hours=2))),
            "3시간 전 반납건수": _safe_float(return_buf.get(t_dt - pd.Timedelta(hours=3))),
            "24시간 전 반납건수": _safe_float(return_buf.get(t_dt - pd.Timedelta(hours=24))),
            "월": float(cal_dt.month),
            "1시간 전 거치대수량": _safe_float(stock_buf.get(t_dt)),
            "2시간 전 거치대수량": _safe_float(stock_buf.get(t_dt - pd.Timedelta(hours=1))),
            "3시간 전 거치대수량": _safe_float(stock_buf.get(t_dt - pd.Timedelta(hours=2))),
            "24시간 전 거치대수량": _safe_float(stock_buf.get(t_dt - pd.Timedelta(hours=23))),
            "평일": float(is_wkday),
            "주말": float(is_wkend),
            "48시간 전 대여건수": _safe_float(rent_buf.get(t_dt - pd.Timedelta(hours=49))),
            "48시간 전 반납건수": _safe_float(return_buf.get(t_dt - pd.Timedelta(hours=49))),
            "48시간 전 거치대수량": _safe_float(stock_buf.get(t_dt - pd.Timedelta(hours=48))),
            "72시간 전 대여건수": _safe_float(rent_buf.get(t_dt - pd.Timedelta(hours=73))),
            "72시간 전 반납건수": _safe_float(return_buf.get(t_dt - pd.Timedelta(hours=73))),
            "72시간 전 거치대수량": _safe_float(stock_buf.get(t_dt - pd.Timedelta(hours=72))),
            "168시간 전 대여건수": _safe_float(rent_buf.get(t_dt - pd.Timedelta(hours=169))),
            "168시간 전 반납건수": _safe_float(return_buf.get(t_dt - pd.Timedelta(hours=169))),
            "168시간 전 거치대수량": _safe_float(stock_buf.get(t_dt - pd.Timedelta(hours=168))),
            "공휴일": float(is_hol),
            "평일_새벽": float(is_wkday and 0 <= hr < 7),
            "평일_출근": float(is_wkday and 7 <= hr < 9),
            "평일_점심": float(is_wkday and 9 <= hr < 12),
            "평일_근무": float(is_wkday and 12 <= hr < 18),
            "평일_퇴근": float(is_wkday and 18 <= hr < 21),
            "평일_야간": float(is_wkday and 21 <= hr < 24),
            "주말_오전": float(is_wkend and 0 <= hr < 12),
            "주말_오후": float(is_wkend and 12 <= hr < 24),
            "대상_시간_sin": float(np.sin(2.0 * np.pi * hr / 24.0)),
            "대상_시간_cos": float(np.cos(2.0 * np.pi * hr / 24.0)),
            "전날 보유량 표준편차": prev_day_std,
            "최근 24시간 평균 보유량": mean_24,
            "최근 48시간 평균 보유량": mean_48,
        }

    def _predict_row(self, model: Any, feat: dict[str, float]) -> float:
        cols = list(getattr(model, "feature_names_in_", self.feature_names))
        df_in = pd.DataFrame([{c: _safe_float(feat.get(c), np.nan) for c in cols}], columns=cols)
        return _safe_float(model.predict(df_in)[0], 0.0)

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

        issue_dt = self._resolve_origin_dt(conn_factory, current_hour)
        if issue_dt is None:
            raise ForecastError(503, f"정거장 {self.station_id}의 유효한 실측 보유량이 없습니다.")

        obs_delay_hours = int((current_hour - issue_dt).total_seconds() // 3600)
        is_stale = obs_delay_hours >= 6
        horizon_h = int((target_dt - issue_dt).total_seconds() // 3600)

        df_hist = self._fetch_history(conn_factory, issue_dt)
        stock_buf: dict[pd.Timestamp, float] = {}
        rent_buf: dict[pd.Timestamp, float] = {}
        return_buf: dict[pd.Timestamp, float] = {}

        for _, row in df_hist.iterrows():
            dt = pd.Timestamp(row["dt"])
            st = _safe_non_neg(row.get("available_bikes"))
            if np.isfinite(st):
                stock_buf[dt] = st
            if dt < issue_dt:
                r_val = _safe_non_neg(row.get("rent_count"))
                rt_val = _safe_non_neg(row.get("return_count"))
                if np.isfinite(r_val):
                    rent_buf[dt] = r_val
                if np.isfinite(rt_val):
                    return_buf[dt] = rt_val

        if horizon_h <= 0:
            if target_dt in stock_buf:
                val = round(stock_buf[target_dt], 2)
                return [{
                    "station_id": self.station_id,
                    "base_dt": issue_dt.isoformat(),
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
            raise ForecastError(422, f"요청 시각({target_dt})은 기준 시각({issue_dt}) 이전/동일 시점입니다.")

        if horizon_h < 1 or horizon_h > 48:
            raise ForecastError(422, f"예측 범위(1~48시간)를 벗어났습니다: horizon={horizon_h}h")

        if issue_dt not in stock_buf:
            raise ForecastError(503, f"기준 시각({issue_dt})의 실측 보유량이 없습니다.")

        # 48시간 직접 예측용 초기 피처 (이력 통계는 issue_dt 기준, 달력은 issue_dt+48h 기준)
        direct_48_pred: Optional[float] = None
        if horizon_h == 48 and 48 in self.direct_models:
            feat_48 = self._build_38_features(issue_dt, target_dt, stock_buf, rent_buf, return_buf)
            direct_48_pred = max(0.0, self._predict_row(self.direct_models[48], feat_48))

        rent_model = self.flow_models["대여건수"]
        return_model = self.flow_models["반납건수"]

        cur_stock = stock_buf[issue_dt]
        missing_features: list[str] = []
        results = []

        for step in range(1, horizon_h + 1):
            t_dt = issue_dt + pd.Timedelta(hours=step - 1)
            next_dt = issue_dt + pd.Timedelta(hours=step)
            feat = self._build_38_features(t_dt, t_dt, stock_buf, rent_buf, return_buf)
            if step == 1:
                missing_features = [k for k, v in feat.items() if not np.isfinite(v)]

            pred_rent = max(0.0, self._predict_row(rent_model, feat))
            pred_return = max(0.0, self._predict_row(return_model, feat))
            next_stock = max(0.0, cur_stock - pred_rent + pred_return)

            rent_buf[t_dt] = pred_rent
            return_buf[t_dt] = pred_return
            stock_buf[next_dt] = next_stock
            cur_stock = next_stock
            if not series and step != horizon_h:
                continue

            mode = "recursive_only"
            final_pred = cur_stock
            if step == 48 and direct_48_pred is not None:
                w = self.direct_weight_48h
                final_pred = max(0.0, (1.0 - w) * cur_stock + w * direct_48_pred)
                mode = "hybrid_48h"

            clean_pred = round(max(0.0, float(final_pred)), 2)
            flow_start = next_dt - pd.Timedelta(hours=1)
            data_quality = "normal" if (not missing_features and not is_stale) else "degraded"

            results.append({
                "station_id": self.station_id,
                "base_dt": issue_dt.isoformat(),
                "target_dt": next_dt.isoformat(),
                "horizon_h": step,
                "model_used": f"hgb_{mode}",
                "submodel_key": mode,
                "predicted_bikes": clean_pred,
                "predicted_bikes_int": max(0, int(round(clean_pred))),
                "is_stale": is_stale,
                "fallback_mode": False,
                # 4897 명세서 확장 필드
                "issue_at": issue_dt.to_pydatetime().replace(tzinfo=KST).isoformat(),
                "target_at": next_dt.to_pydatetime().replace(tzinfo=KST).isoformat(),
                "horizon_hours": step,
                "mode": mode,
                "predicted_available_bikes": clean_pred,
                "predicted_rent_count": round(pred_rent, 2),
                "predicted_return_count": round(pred_return, 2),
                "flow_interval_start_at": flow_start.to_pydatetime().replace(tzinfo=KST).isoformat(),
                "flow_interval_end_at": next_dt.to_pydatetime().replace(tzinfo=KST).isoformat(),
                "model_version": "notebook40_train2023_2025",
                "missing_features": missing_features,
                "data_quality": data_quality,
            })

        return results


def create_predictor(models_dir: str | Path = "models") -> Station4897Predictor:
    return Station4897Predictor(models_dir=models_dir, station_id=4897)
