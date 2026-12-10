from __future__ import annotations

from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Callable, Optional
from zoneinfo import ZoneInfo

import joblib
import numpy as np
import pandas as pd

from model_4457 import ForecastError, is_kr_holiday, predict_frame

KST = ZoneInfo("Asia/Seoul")

# 70개 피처 순서 (short: 1~6h)
DEFAULT_FLOW_COLUMNS_70: list[str] = [
    "stock_lag0", "stock_lag1", "stock_lag3", "stock_lag6", "stock_lag24",
    "stock_mean3", "stock_coverage3", "stock_mean6", "stock_coverage6",
    "stock_mean24", "stock_coverage24",
    "rent_lag0", "rent_lag1", "rent_lag2", "rent_lag5", "rent_lag23", "rent_lag167",
    "rent_mean3", "rent_mean6", "rent_mean24",
    "returns_lag0", "returns_lag1", "returns_lag2", "returns_lag5", "returns_lag23", "returns_lag167",
    "returns_mean3", "returns_mean6", "returns_mean24",
    "net_last",
    "stock_target_week1", "rent_target_week1", "return_target_week1",
    "stock_target_week2", "rent_target_week2", "return_target_week2",
    "stock_target_week3", "stock_target_week4",
    "hour_sin", "hour_cos", "day_type",
    "month_1", "month_2", "month_3", "month_4", "month_5", "month_6",
    "month_7", "month_8", "month_9", "month_10", "month_11", "month_12",
    "weekday_0", "weekday_1", "weekday_2", "weekday_3", "weekday_4", "weekday_5", "weekday_6",
    "fc_target_TMP", "fc_target_WSD", "fc_target_REH", "fc_target_PCP",
    "fc_target_POP", "fc_target_PTY", "fc_target_SNO",
    "fc_issue_age", "fc_missing", "fc_issue_age_at_virtual_step",
]

# 76개 피처 순서 (recursive & direct: 7~48h, rent/returns coverage 6개 포함)
DEFAULT_FLOW_COLUMNS_76: list[str] = [
    "stock_lag0", "stock_lag1", "stock_lag3", "stock_lag6", "stock_lag24",
    "stock_mean3", "stock_coverage3", "stock_mean6", "stock_coverage6",
    "stock_mean24", "stock_coverage24",
    "rent_lag0", "rent_lag1", "rent_lag2", "rent_lag5", "rent_lag23", "rent_lag167",
    "rent_mean3", "rent_coverage3", "rent_mean6", "rent_coverage6",
    "rent_mean24", "rent_coverage24",
    "returns_lag0", "returns_lag1", "returns_lag2", "returns_lag5", "returns_lag23", "returns_lag167",
    "returns_mean3", "returns_coverage3", "returns_mean6", "returns_coverage6",
    "returns_mean24", "returns_coverage24",
    "net_last",
    "stock_target_week1", "rent_target_week1", "return_target_week1",
    "stock_target_week2", "rent_target_week2", "return_target_week2",
    "stock_target_week3", "stock_target_week4",
    "hour_sin", "hour_cos", "day_type",
    "month_1", "month_2", "month_3", "month_4", "month_5", "month_6",
    "month_7", "month_8", "month_9", "month_10", "month_11", "month_12",
    "weekday_0", "weekday_1", "weekday_2", "weekday_3", "weekday_4", "weekday_5", "weekday_6",
    "fc_target_TMP", "fc_target_WSD", "fc_target_REH", "fc_target_PCP",
    "fc_target_POP", "fc_target_PTY", "fc_target_SNO",
    "fc_issue_age", "fc_missing", "fc_issue_age_at_virtual_step",
]

DEFAULT_RESIDUAL_EXTRA_18: list[str] = [
    "predicted_rent",
    "predicted_returns",
    "predicted_net",
    "provisional_stock",
    "rollout_step",
    "simulated_hours",
    "difference_pre_mean6h",
    "difference_pre_mean24h",
    "difference_pre_mean168h",
    "difference_pre_today",
    "difference_post_mean6h",
    "difference_post_mean24h",
    "difference_post_mean168h",
    "difference_post_today",
    "difference_post_trend6_24",
    "difference_observed_fraction24",
    "difference_available_count24",
    "last_revealed_or_simulated_signed_difference",
]


def _safe_float(val: Any, default: float = np.nan) -> float:
    if val is None:
        return default
    try:
        f = float(val)
        return f if np.isfinite(f) else default
    except (TypeError, ValueError):
        return default


def _safe_non_negative_float(val: Any) -> float:
    f = _safe_float(val, np.nan)
    if np.isnan(f) or f < 0.0:
        return np.nan
    return f


def _window_stats(
    buf: dict[pd.Timestamp, float],
    end_dt: pd.Timestamp,
    window: int,
    min_count: int,
) -> tuple[float, float]:
    """[end_dt - (window - 1)h .. end_dt] 구간 유한값 평균 및 커버리지 반환"""
    valid: list[float] = []
    for i in range(window):
        v = buf.get(end_dt - pd.Timedelta(hours=i), np.nan)
        if v is not None and np.isfinite(v):
            valid.append(float(v))
    coverage = float(len(valid)) / float(window) if window > 0 else 0.0
    mean_val = float(np.mean(valid)) if len(valid) >= min_count else np.nan
    return mean_val, coverage


def _today_mean(buf: dict[pd.Timestamp, float], p_dt: pd.Timestamp) -> float:
    """
    명세서 규칙: p의 한국 시각 시가 hh이면 p-(hh-1)h .. p (01:00..hh:00) 유한값 평균.
    p가 00시이거나 유한값이 없으면 NaN.
    """
    hh = int(p_dt.hour)
    if hh <= 0:
        return np.nan
    valid: list[float] = []
    for h_offset in range(hh):
        v = buf.get(p_dt - pd.Timedelta(hours=h_offset), np.nan)
        if v is not None and np.isfinite(v):
            valid.append(float(v))
    return float(np.mean(valid)) if valid else np.nan


def _day_type_kst(dt: pd.Timestamp) -> int:
    """토·일 또는 한국 공휴일이면 1, 일반 평일이면 0"""
    d = dt.date()
    return 1 if (dt.dayofweek in (5, 6) or is_kr_holiday(d)) else 0


class Station1210Predictor:
    """
    1210번 정거장 전용 예측기
    - 1~6h: short (통합+출퇴근 LightGBM 6개 + HGBR 잔차 1개, 순차 재귀 롤아웃)
    - 7~48h: hybrid (direct LightGBM * direct_weight + recursive * (1 - direct_weight))
    - 이력 결측치 보간: 1시간 단기 재귀 모델(short)을 통한 내부 결측 구간 회귀 복원
    """

    def __init__(
        self,
        models_dir: str | Path = "models",
        station_id: int = 1210,
        shift_flow_to_end_hour: bool = True,
        strict_repro_weather: bool = False,
        max_stale_hours: Optional[int] = None,
    ):
        self.station_id = int(station_id)
        self.models_dir = Path(models_dir)
        # main.py 수집기는 [hour:00, hour+1:00) 대여/반납을 시작 시각 hour:00에 저장하므로
        # 1210 명세서([dt-1h, dt) 종료 시각 dt 배치)에 맞추기 위해 기본 +1시간 이동
        self.shift_flow_to_end_hour = bool(shift_flow_to_end_hour)
        # True로 설정하면 POP/PTY/issued_at 미보유 시 7개 기상 전부 NaN + fc_missing=1(보수 재현 모드)
        self.strict_repro_weather = bool(strict_repro_weather)
        self.max_stale_hours = max_stale_hours

        self.artifact_path = self._resolve_artifact_path()
        self.bundle: dict[str, Any] = joblib.load(self.artifact_path)

        # 번들 유형 자동 감지 (1~48h 통합 번들 vs 1~6h 단독 short 번들)
        if isinstance(self.bundle, dict) and "short" in self.bundle:
            self.short_bundle: dict[str, Any] = self.bundle["short"] or {}
            self.recursive_bundle: Optional[dict[str, Any]] = self.bundle.get("recursive")
            self.direct_bundles: dict[int, dict[str, Any]] = self.bundle.get("direct") or {}
            self.horizon_meta: dict[int, dict[str, Any]] = self.bundle.get("horizons") or {}
        elif isinstance(self.bundle, dict) and "global_flows" in self.bundle:
            self.short_bundle = self.bundle
            self.recursive_bundle = None
            self.direct_bundles = {}
            self.horizon_meta = {}
        else:
            raise ValueError(f"지원하지 않는 1210 모델 번들 구조입니다: {self.artifact_path}")

        self.short_version: str = str(self.short_bundle.get("version") or "current_short6_v1")
        self.short_flow_cols: list[str] = list(
            self.short_bundle.get("flow_columns") or DEFAULT_FLOW_COLUMNS_70
        )
        self.short_res_cols: list[str] = list(
            self.short_bundle.get("residual_columns")
            or (self.short_flow_cols + DEFAULT_RESIDUAL_EXTRA_18)
        )

        policy = self.short_bundle.get("policy") or {}
        self.commute_weight: float = _safe_float(policy.get("commute_weight"), 0.25)
        if np.isnan(self.commute_weight):
            self.commute_weight = 0.25

        self.residual_clip_min: float = -60.0
        self.residual_clip_max: float = 60.0

        # 지원 horizon 범위 계산
        short_horizons = self.short_bundle.get("horizons") or [1, 2, 3, 4, 5, 6]
        valid_horizons = {int(h) for h in short_horizons}
        if self.recursive_bundle is not None and self.direct_bundles:
            valid_horizons.update(int(h) for h in self.direct_bundles.keys())
        self.supported_horizons: set[int] = valid_horizons
        self.max_horizon: int = max(valid_horizons) if valid_horizons else 6

        # recursive active 마스크 안전 파싱
        self.rec_active_mask: Optional[np.ndarray] = None
        if self.recursive_bundle and isinstance(self.recursive_bundle.get("model"), dict):
            raw_active = self.recursive_bundle["model"].get("active")
            if raw_active is not None:
                self.rec_active_mask = np.asarray(raw_active, dtype=bool)

    def _resolve_artifact_path(self) -> Path:
        candidates = [
            self.models_dir / f"station_{self.station_id}_models_1_48h.joblib",
            self.models_dir / f"station_{self.station_id}_model_bundle.joblib",
            self.models_dir / f"station_{self.station_id}_short6.joblib",
            self.models_dir / "model_bundle.joblib",
        ]
        for path in candidates:
            if path.exists():
                return path
        raise FileNotFoundError(
            f"정거장 {self.station_id} 모델 파일을 찾을 수 없습니다. 확인 경로: {[str(c) for c in candidates]}"
        )

    # =========================================================================
    # 1. DB 조회 메서드
    # =========================================================================
    def _resolve_origin_dt(self, conn_factory: Callable, current_hour: pd.Timestamp) -> Optional[pd.Timestamp]:
        """as_of_at까지 사용 가능한 최신 정시 실제 재고(available_bikes IS NOT NULL) 기준 시각"""
        sql = """
            SELECT MAX(dt) AS max_dt
            FROM bike_hourly_history
            WHERE station_id = %s
              AND dt <= %s
              AND available_bikes IS NOT NULL
              AND available_bikes >= 0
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

    def _fetch_history(
        self,
        conn_factory: Callable,
        origin_dt: pd.Timestamp,
    ) -> pd.DataFrame:
        """최대 4주(672시간) 이력 조회 (DB 보관 정책이 168시간이면 가용 구간만 반환)"""
        # flow +1h 시프트 대비 1시간 더 이전부터 조회
        start_dt = origin_dt - pd.Timedelta(hours=673)
        sql = """
            SELECT dt, available_bikes, rent_count, return_count, updated_at
            FROM bike_hourly_history
            WHERE station_id = %s
              AND dt BETWEEN %s AND %s
            ORDER BY dt ASC
        """
        conn = conn_factory()
        try:
            with conn.cursor() as cur:
                cur.execute(
                    sql,
                    (
                        self.station_id,
                        start_dt.strftime("%Y-%m-%d %H:00:00"),
                        origin_dt.strftime("%Y-%m-%d %H:00:00"),
                    ),
                )
                rows = cur.fetchall()
        finally:
            conn.close()

        if not rows:
            return pd.DataFrame(columns=["dt", "available_bikes", "rent_count", "return_count", "updated_at"])

        df = pd.DataFrame(rows)
        df["dt"] = pd.to_datetime(df["dt"]).dt.tz_localize(None).dt.floor("h")
        return df

    def _fetch_weather(
        self,
        conn_factory: Callable,
        start_dt: pd.Timestamp,
        end_dt: pd.Timestamp,
    ) -> dict[pd.Timestamp, dict[str, float]]:
        sql = """
            SELECT dt, temperature, precipitation, wind_speed, humidity, snowfall
            FROM weather_air_forecast
            WHERE dt BETWEEN %s AND %s
            ORDER BY dt ASC
        """
        conn = conn_factory()
        try:
            with conn.cursor() as cur:
                cur.execute(
                    sql,
                    (
                        start_dt.strftime("%Y-%m-%d %H:00:00"),
                        end_dt.strftime("%Y-%m-%d %H:00:00"),
                    ),
                )
                rows = cur.fetchall()
        finally:
            conn.close()

        weather_map: dict[pd.Timestamp, dict[str, float]] = {}
        for r in rows:
            ts = pd.Timestamp(r["dt"]).tz_localize(None).floor("h")
            weather_map[ts] = {
                "TMP": _safe_float(r.get("temperature"), np.nan),
                "WSD": _safe_non_negative_float(r.get("wind_speed")),
                "REH": _safe_non_negative_float(r.get("humidity")),
                "PCP": _safe_non_negative_float(r.get("precipitation")),
                "POP": np.nan,  # 현재 DB 스키마 미보유
                "PTY": np.nan,  # 현재 DB 스키마 미보유
                "SNO": _safe_non_negative_float(r.get("snowfall")),
            }
        return weather_map

    # =========================================================================
    # 2. 피처 벡터 생성 (70개 short / 76개 recursive·direct 공용)
    # =========================================================================
    def _build_flow_feature_dict(
        self,
        p_dt: pd.Timestamp,
        u_dt: pd.Timestamp,
        origin_dt: pd.Timestamp,
        horizon_h: int,
        stock_buf: dict[pd.Timestamp, float],
        rent_buf: dict[pd.Timestamp, float],
        returns_buf: dict[pd.Timestamp, float],
        obs_stock_buf: dict[pd.Timestamp, float],
        obs_rent_buf: dict[pd.Timestamp, float],
        obs_returns_buf: dict[pd.Timestamp, float],
        weather_map: dict[pd.Timestamp, dict[str, float]],
    ) -> dict[str, float]:
        feat: dict[str, float] = {}

        # 1) Stock lags & rolling means/coverages (at p_dt)
        for lag in (0, 1, 3, 6, 24):
            feat[f"stock_lag{lag}"] = _safe_float(stock_buf.get(p_dt - pd.Timedelta(hours=lag)), np.nan)
        for w, mc in ((3, 1), (6, 3), (24, 12)):
            m_val, cov = _window_stats(stock_buf, p_dt, w, mc)
            feat[f"stock_mean{w}"] = m_val
            feat[f"stock_coverage{w}"] = cov

        # 2) Rent lags & rolling means/coverages (at p_dt)
        for lag in (0, 1, 2, 5, 23, 167):
            feat[f"rent_lag{lag}"] = _safe_float(rent_buf.get(p_dt - pd.Timedelta(hours=lag)), np.nan)
        for w, mc in ((3, 1), (6, 3), (24, 12)):
            m_val, cov = _window_stats(rent_buf, p_dt, w, mc)
            feat[f"rent_mean{w}"] = m_val
            feat[f"rent_coverage{w}"] = cov

        # 3) Returns lags & rolling means/coverages (at p_dt)
        for lag in (0, 1, 2, 5, 23, 167):
            feat[f"returns_lag{lag}"] = _safe_float(returns_buf.get(p_dt - pd.Timedelta(hours=lag)), np.nan)
        for w, mc in ((3, 1), (6, 3), (24, 12)):
            m_val, cov = _window_stats(returns_buf, p_dt, w, mc)
            feat[f"returns_mean{w}"] = m_val
            feat[f"returns_coverage{w}"] = cov

        # 4) net_last = returns_lag0 - rent_lag0
        r0, rt0 = feat["rent_lag0"], feat["returns_lag0"]
        feat["net_last"] = (rt0 - r0) if (np.isfinite(r0) and np.isfinite(rt0)) else np.nan

        # 5) 주간 동시간대 실측 피처 (원점 origin_dt 이전 조회만 허용)
        for wk in (1, 2, 3, 4):
            w_dt = u_dt - pd.Timedelta(hours=168 * wk)
            if w_dt <= origin_dt:
                feat[f"stock_target_week{wk}"] = _safe_float(obs_stock_buf.get(w_dt), np.nan)
                if wk in (1, 2):
                    feat[f"rent_target_week{wk}"] = _safe_float(obs_rent_buf.get(w_dt), np.nan)
                    feat[f"return_target_week{wk}"] = _safe_float(obs_returns_buf.get(w_dt), np.nan)
            else:
                feat[f"stock_target_week{wk}"] = np.nan
                if wk in (1, 2):
                    feat[f"rent_target_week{wk}"] = np.nan
                    feat[f"return_target_week{wk}"] = np.nan

        # 6) 목표 시각 u의 캘린더 피처 (KST)
        u_hour = int(u_dt.hour)
        u_month = int(u_dt.month)
        u_weekday = int(u_dt.dayofweek)
        feat["hour_sin"] = float(np.sin(2.0 * np.pi * u_hour / 24.0))
        feat["hour_cos"] = float(np.cos(2.0 * np.pi * u_hour / 24.0))
        feat["day_type"] = float(_day_type_kst(u_dt))

        for m in range(1, 13):
            feat[f"month_{m}"] = 1.0 if u_month == m else 0.0
        for wd in range(7):
            feat[f"weekday_{wd}"] = 1.0 if u_weekday == wd else 0.0

        # 7) 기상 예보 피처 (u 대상)
        w_rec = None if self.strict_repro_weather else weather_map.get(u_dt)
        if w_rec is None:
            for code in ("TMP", "WSD", "REH", "PCP", "POP", "PTY", "SNO"):
                feat[f"fc_target_{code}"] = np.nan
            feat["fc_issue_age"] = np.nan
            feat["fc_missing"] = 1.0
            feat["fc_issue_age_at_virtual_step"] = np.nan
        else:
            for code in ("TMP", "WSD", "REH", "PCP", "POP", "PTY", "SNO"):
                feat[f"fc_target_{code}"] = _safe_float(w_rec.get(code), np.nan)
            # 현재 스키마에는 issued_at이 없으므로 issue_age는 NaN 전파
            feat["fc_issue_age"] = np.nan
            feat["fc_missing"] = 0.0
            feat["fc_issue_age_at_virtual_step"] = np.nan

        return feat

    def _build_residual_extra_dict(
        self,
        p_dt: pd.Timestamp,
        horizon_h: int,
        stock_lag0: float,
        pred_rent: float,
        pred_returns: float,
        pre_buf: dict[pd.Timestamp, float],
        post_buf: dict[pd.Timestamp, float],
        signed_buf: dict[pd.Timestamp, float],
        obs_err_buf: dict[pd.Timestamp, float],
    ) -> dict[str, float]:
        pred_net = pred_returns - pred_rent
        provisional = max(0.0, stock_lag0 + pred_net) if np.isfinite(stock_lag0) else np.nan

        pre_m6, _ = _window_stats(pre_buf, p_dt, 6, 3)
        pre_m24, _ = _window_stats(pre_buf, p_dt, 24, 3)
        pre_m168, _ = _window_stats(pre_buf, p_dt, 168, 3)
        pre_today = _today_mean(pre_buf, p_dt)

        post_m6, _ = _window_stats(post_buf, p_dt, 6, 3)
        post_m24, _ = _window_stats(post_buf, p_dt, 24, 3)
        post_m168, _ = _window_stats(post_buf, p_dt, 168, 3)
        post_today = _today_mean(post_buf, p_dt)

        trend6_24 = (
            post_m6 - post_m24 if (np.isfinite(post_m6) and np.isfinite(post_m24)) else np.nan
        )

        # observed_error: 관측 잔차=1, 시뮬레이션 슬롯=0, 미확인=NaN
        obs_err_vals = [
            float(obs_err_buf[p_dt - pd.Timedelta(hours=i)])
            for i in range(24)
            if (p_dt - pd.Timedelta(hours=i)) in obs_err_buf
            and np.isfinite(obs_err_buf[p_dt - pd.Timedelta(hours=i)])
        ]
        obs_frac24 = float(np.mean(obs_err_vals)) if obs_err_vals else np.nan
        avail_cnt24 = float(len(obs_err_vals))

        return {
            "predicted_rent": float(pred_rent),
            "predicted_returns": float(pred_returns),
            "predicted_net": float(pred_net),
            "provisional_stock": float(provisional),
            "rollout_step": float(horizon_h),
            "simulated_hours": float(max(0, horizon_h - 1)),
            "difference_pre_mean6h": pre_m6,
            "difference_pre_mean24h": pre_m24,
            "difference_pre_mean168h": pre_m168,
            "difference_pre_today": pre_today,
            "difference_post_mean6h": post_m6,
            "difference_post_mean24h": post_m24,
            "difference_post_mean168h": post_m168,
            "difference_post_today": post_today,
            "difference_post_trend6_24": trend6_24,
            "difference_observed_fraction24": obs_frac24,
            "difference_available_count24": avail_cnt24,
            "last_revealed_or_simulated_signed_difference": _safe_float(signed_buf.get(p_dt), np.nan),
        }

    def _dict_to_float32_row(self, feat: dict[str, float], columns: list[str]) -> np.ndarray:
        return np.array([[_safe_float(feat.get(c), np.nan) for c in columns]], dtype=np.float32)

    # =========================================================================
    # 3. 단일 스텝 추론 (short 1~6h / recursive 1~48h)
    # =========================================================================
    def _predict_short_step(
        self,
        p_dt: pd.Timestamp,
        u_dt: pd.Timestamp,
        origin_dt: pd.Timestamp,
        horizon_h: int,
        stock_buf: dict[pd.Timestamp, float],
        rent_buf: dict[pd.Timestamp, float],
        returns_buf: dict[pd.Timestamp, float],
        obs_stock_buf: dict[pd.Timestamp, float],
        obs_rent_buf: dict[pd.Timestamp, float],
        obs_returns_buf: dict[pd.Timestamp, float],
        pre_buf: dict[pd.Timestamp, float],
        post_buf: dict[pd.Timestamp, float],
        signed_buf: dict[pd.Timestamp, float],
        obs_err_buf: dict[pd.Timestamp, float],
        weather_map: dict[pd.Timestamp, dict[str, float]],
    ) -> dict[str, float]:
        feat = self._build_flow_feature_dict(
            p_dt, u_dt, origin_dt, horizon_h,
            stock_buf, rent_buf, returns_buf,
            obs_stock_buf, obs_rent_buf, obs_returns_buf,
            weather_map,
        )
        X_flow = self._dict_to_float32_row(feat, self.short_flow_cols)

        global_flows = self.short_bundle["global_flows"]
        commute_experts = self.short_bundle.get("commute_experts") or {}

        g_rent = max(0.0, _safe_float(predict_frame(global_flows["rent"], X_flow)[0], 0.0))
        g_ret = max(0.0, _safe_float(predict_frame(global_flows["returns"], X_flow)[0], 0.0))

        # 평일(day_type == 0) 07~10시 출근, 17~20시 퇴근 전용 모델 0.25 블렌딩
        is_weekday = feat["day_type"] == 0.0
        u_hour = int(u_dt.hour)
        expert_slot: Optional[str] = None
        if is_weekday and 7 <= u_hour <= 10:
            expert_slot = "morning"
        elif is_weekday and 17 <= u_hour <= 20:
            expert_slot = "evening"

        if expert_slot is not None:
            e_rent_model = (commute_experts.get("rent") or {}).get(expert_slot)
            e_ret_model = (commute_experts.get("returns") or {}).get(expert_slot)
            w = self.commute_weight
            pred_rent = (
                (1.0 - w) * g_rent + w * max(0.0, _safe_float(predict_frame(e_rent_model, X_flow)[0], g_rent))
                if e_rent_model is not None else g_rent
            )
            pred_returns = (
                (1.0 - w) * g_ret + w * max(0.0, _safe_float(predict_frame(e_ret_model, X_flow)[0], g_ret))
                if e_ret_model is not None else g_ret
            )
        else:
            pred_rent, pred_returns = g_rent, g_ret

        pred_rent = max(0.0, pred_rent)
        pred_returns = max(0.0, pred_returns)

        res_extra = self._build_residual_extra_dict(
            p_dt, horizon_h, feat["stock_lag0"], pred_rent, pred_returns,
            pre_buf, post_buf, signed_buf, obs_err_buf,
        )
        feat.update(res_extra)
        X_res = self._dict_to_float32_row(feat, self.short_res_cols)

        res_model = self.short_bundle["residual_model"]
        raw_corr = _safe_float(predict_frame(res_model, X_res)[0], 0.0)
        signed_corr = float(np.clip(raw_corr, self.residual_clip_min, self.residual_clip_max))

        provisional = res_extra["provisional_stock"]
        base_prov = provisional if np.isfinite(provisional) else 0.0
        pred_stock = max(0.0, base_prov + signed_corr)

        return {
            "pred_rent": pred_rent,
            "pred_returns": pred_returns,
            "provisional_stock": base_prov,
            "signed_corr": signed_corr,
            "pred_stock": pred_stock,
        }

    def _predict_recursive48_step(
        self,
        p_dt: pd.Timestamp,
        u_dt: pd.Timestamp,
        origin_dt: pd.Timestamp,
        horizon_h: int,
        stock_buf: dict[pd.Timestamp, float],
        rent_buf: dict[pd.Timestamp, float],
        returns_buf: dict[pd.Timestamp, float],
        obs_stock_buf: dict[pd.Timestamp, float],
        obs_rent_buf: dict[pd.Timestamp, float],
        obs_returns_buf: dict[pd.Timestamp, float],
        pre_buf: dict[pd.Timestamp, float],
        post_buf: dict[pd.Timestamp, float],
        signed_buf: dict[pd.Timestamp, float],
        obs_err_buf: dict[pd.Timestamp, float],
        weather_map: dict[pd.Timestamp, dict[str, float]],
    ) -> dict[str, float]:
        assert self.recursive_bundle is not None
        feat = self._build_flow_feature_dict(
            p_dt, u_dt, origin_dt, horizon_h,
            stock_buf, rent_buf, returns_buf,
            obs_stock_buf, obs_rent_buf, obs_returns_buf,
            weather_map,
        )
        X_flow_76 = self._dict_to_float32_row(feat, DEFAULT_FLOW_COLUMNS_76)

        rec_flows = self.recursive_bundle["flows"]["models"]
        pred_rent = max(0.0, _safe_float(predict_frame(rec_flows["rent"], X_flow_76)[0], 0.0))
        pred_returns = max(0.0, _safe_float(predict_frame(rec_flows["returns"], X_flow_76)[0], 0.0))

        res_extra = self._build_residual_extra_dict(
            p_dt, horizon_h, feat["stock_lag0"], pred_rent, pred_returns,
            pre_buf, post_buf, signed_buf, obs_err_buf,
        )
        feat.update(res_extra)

        full_cols_94 = DEFAULT_FLOW_COLUMNS_76 + DEFAULT_RESIDUAL_EXTRA_18
        X_res_94 = self._dict_to_float32_row(feat, full_cols_94)
        if self.rec_active_mask is not None and len(self.rec_active_mask) == X_res_94.shape[1]:
            X_res_in = X_res_94[:, self.rec_active_mask]
        else:
            X_res_in = self._dict_to_float32_row(feat, self.short_res_cols)

        rec_res_model = self.recursive_bundle["model"]["model"]
        raw_corr = _safe_float(predict_frame(rec_res_model, X_res_in)[0], 0.0)
        signed_corr = float(np.clip(raw_corr, self.residual_clip_min, self.residual_clip_max))

        provisional = res_extra["provisional_stock"]
        base_prov = provisional if np.isfinite(provisional) else 0.0
        pred_stock = max(0.0, base_prov + signed_corr)

        return {
            "pred_rent": pred_rent,
            "pred_returns": pred_returns,
            "provisional_stock": base_prov,
            "signed_corr": signed_corr,
            "pred_stock": pred_stock,
        }

    # =========================================================================
    # 4. 이력 재구성 + 1시간 단기 재귀 모델 기반 내부 결측치 보간
    # =========================================================================
    def _prepare_history_buffers(
        self,
        df_raw: pd.DataFrame,
        origin_dt: pd.Timestamp,
        weather_map: dict[pd.Timestamp, dict[str, float]],
    ) -> tuple[
        dict[pd.Timestamp, float],
        dict[pd.Timestamp, float],
        dict[pd.Timestamp, float],
        dict[pd.Timestamp, float],
        dict[pd.Timestamp, float],
        dict[pd.Timestamp, float],
        int,
    ]:
        obs_stock: dict[pd.Timestamp, float] = {}
        obs_rent: dict[pd.Timestamp, float] = {}
        obs_returns: dict[pd.Timestamp, float] = {}

        if not df_raw.empty:
            df = df_raw.drop_duplicates(subset=["dt"], keep="last").sort_values("dt")
            for _, row in df.iterrows():
                dt = pd.Timestamp(row["dt"])
                if dt <= origin_dt:
                    st_val = _safe_non_negative_float(row.get("available_bikes"))
                    if np.isfinite(st_val):
                        obs_stock[dt] = st_val

                # 대여/반납은 구간 종료 시각 배치 규칙 적용 (+1h 시프트 시 origin_dt 초과분 제외)
                flow_dt = dt + pd.Timedelta(hours=1) if self.shift_flow_to_end_hour else dt
                if flow_dt <= origin_dt:
                    r_val = _safe_non_negative_float(row.get("rent_count"))
                    rt_val = _safe_non_negative_float(row.get("return_count"))
                    if np.isfinite(r_val):
                        obs_rent[flow_dt] = r_val
                    if np.isfinite(rt_val):
                        obs_returns[flow_dt] = rt_val

        # 작업용 버퍼 복사
        stock_buf = dict(obs_stock)
        rent_buf = dict(obs_rent)
        returns_buf = dict(obs_returns)

        # 내부 결측 구간(최초 실측 ~ origin_dt 사이 available_bikes NULL)을 1시간 재귀 모델로 보간
        imputed_count = 0
        if obs_stock:
            first_obs_dt = min(obs_stock.keys())
            if first_obs_dt < origin_dt:
                pre_tmp: dict[pd.Timestamp, float] = {}
                post_tmp: dict[pd.Timestamp, float] = {}
                signed_tmp: dict[pd.Timestamp, float] = {}
                obs_err_tmp: dict[pd.Timestamp, float] = {}

                grid = pd.date_range(first_obs_dt + pd.Timedelta(hours=1), origin_dt, freq="h")
                for u_dt in grid:
                    if u_dt in stock_buf and np.isfinite(stock_buf[u_dt]):
                        continue
                    p_dt = u_dt - pd.Timedelta(hours=1)
                    if p_dt not in stock_buf or not np.isfinite(stock_buf[p_dt]):
                        continue

                    try:
                        out = self._predict_short_step(
                            p_dt=p_dt,
                            u_dt=u_dt,
                            origin_dt=p_dt,
                            horizon_h=1,
                            stock_buf=stock_buf,
                            rent_buf=rent_buf,
                            returns_buf=returns_buf,
                            obs_stock_buf=obs_stock,
                            obs_rent_buf=obs_rent,
                            obs_returns_buf=obs_returns,
                            pre_buf=pre_tmp,
                            post_buf=post_tmp,
                            signed_buf=signed_tmp,
                            obs_err_buf=obs_err_tmp,
                            weather_map=weather_map,
                        )
                        imputed_val = float(np.round(max(0.0, out["pred_stock"])))
                        stock_buf[u_dt] = imputed_val
                        # 실측 유량이 비어있을 때만 예측 유량 보충
                        if u_dt not in rent_buf:
                            rent_buf[u_dt] = out["pred_rent"]
                        if u_dt not in returns_buf:
                            returns_buf[u_dt] = out["pred_returns"]
                        pre_tmp[u_dt] = out["signed_corr"]
                        post_tmp[u_dt] = 0.0
                        signed_tmp[u_dt] = out["signed_corr"]
                        obs_err_tmp[u_dt] = 0.0
                        imputed_count += 1
                    except Exception:
                        # 보간 중 일시 오류 시 해당 슬롯은 NaN으로 유지하고 진행
                        continue

        return stock_buf, rent_buf, returns_buf, obs_stock, obs_rent, obs_returns, imputed_count

    # =========================================================================
    # 5. 외부 호출 진입점 (main.py 공용 인터페이스 호환 + 1210 명세 필드 포함)
    # =========================================================================
    def predict(
        self,
        target_dt_input: datetime | str,
        conn_factory: Callable,
        now: Optional[datetime] = None,
    ) -> dict[str, Any]:
        return self._forecast(target_dt_input, conn_factory, now, series=False)[0]

    def predict_series(
        self,
        target_dt_input: datetime | str,
        conn_factory: Callable,
        now: Optional[datetime] = None,
    ) -> list[dict[str, Any]]:
        return self._forecast(target_dt_input, conn_factory, now, series=True)

    def _forecast(self, target_dt_input, conn_factory, now, *, series):
        # target_dt 정규화 및 정시 검증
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
            raise ForecastError(503, f"정거장 {self.station_id}의 사용 가능한 정시 실제 재고 관측이 없습니다.")

        obs_delay_hours = int((current_hour - origin_dt).total_seconds() // 3600)
        is_stale = obs_delay_hours >= 6
        if self.max_stale_hours is not None and obs_delay_hours > self.max_stale_hours:
            raise ForecastError(
                503,
                f"정거장 {self.station_id} 관측 지연({obs_delay_hours}시간)이 허용치({self.max_stale_hours}시간)를 초과했습니다.",
            )

        horizon_h = int((target_dt - origin_dt).total_seconds() // 3600)

        # 과거·현재 시점은 실측 반환 또는 422
        if horizon_h <= 0:
            df_hist_check = self._fetch_history(conn_factory, origin_dt)
            matched = df_hist_check[df_hist_check["dt"] == target_dt]
            if not matched.empty and pd.notna(matched.iloc[-1]["available_bikes"]):
                obs_val = max(0.0, float(matched.iloc[-1]["available_bikes"]))
                return [self._format_response(
                    origin_dt=origin_dt,
                    target_dt=target_dt,
                    as_of_kst=as_of_kst,
                    horizon_h=horizon_h,
                    model_used="observed",
                    submodel_key="observed",
                    model_version=self.short_version,
                    pred_val=obs_val,
                    is_stale=is_stale,
                    imputed_count=0,
                    degraded_reasons=[],
                    obs_delay_hours=obs_delay_hours,
                )]
            raise ForecastError(
                422,
                f"요청 시각({target_dt})은 기준 시각({origin_dt}) 이전/동일 시점이며 실측 재고가 없습니다.",
            )

        if horizon_h not in self.supported_horizons:
            raise ForecastError(
                422,
                f"지원 범위 밖의 예측 시각입니다 (horizon={horizon_h}h, 지원: 1~{self.max_horizon}h).",
            )

        # DB 조회 (이력 + 예보)
        df_hist_raw = self._fetch_history(conn_factory, origin_dt)
        weather_start = (
            min(df_hist_raw["dt"].min(), origin_dt)
            if not df_hist_raw.empty
            else origin_dt
        )
        weather_map = self._fetch_weather(conn_factory, weather_start, target_dt)

        # 이력 버퍼 구성 + 내부 결측치 1시간 재귀 보간
        (
            stock_buf,
            rent_buf,
            returns_buf,
            obs_stock_buf,
            obs_rent_buf,
            obs_returns_buf,
            imputed_count,
        ) = self._prepare_history_buffers(df_hist_raw, origin_dt, weather_map)

        def response(hour, model_used, model_key, version, pred_val):
            target = origin_dt + pd.Timedelta(hours=hour)
            degraded_reasons = []
            if self.strict_repro_weather:
                degraded_reasons.append("strict_repro_weather_fallback_all_nan")
            else:
                degraded_reasons.append("weather_schema_missing_POP_PTY_issued_at")
                if target not in weather_map:
                    degraded_reasons.append("missing_target_weather_row")
            if len(obs_stock_buf) < 672:
                degraded_reasons.append(f"history_rows_{len(obs_stock_buf)}_lt_672h")
            if imputed_count > 0:
                degraded_reasons.append(f"imputed_stock_hours_{imputed_count}")
            if is_stale:
                degraded_reasons.append(f"stale_origin_delay_{obs_delay_hours}h")
            degraded_reasons.append("cold_start_no_feedback_bias_table")
            return self._format_response(
                origin_dt=origin_dt,
                target_dt=target,
                as_of_kst=as_of_kst,
                horizon_h=hour,
                model_used=model_used,
                submodel_key=model_key,
                model_version=version,
                pred_val=pred_val,
                is_stale=is_stale,
                imputed_count=imputed_count,
                degraded_reasons=degraded_reasons,
                obs_delay_hours=obs_delay_hours,
            )

        def rollout(predict_step, steps):
            stock, rent, returns = dict(stock_buf), dict(rent_buf), dict(returns_buf)
            pre, post, signed, errors = {}, {}, {}, {}
            results = {}
            for step in range(1, steps + 1):
                p_dt = origin_dt + pd.Timedelta(hours=step - 1)
                u_dt = origin_dt + pd.Timedelta(hours=step)
                out = predict_step(
                    p_dt, u_dt, origin_dt, step, stock, rent, returns,
                    obs_stock_buf, obs_rent_buf, obs_returns_buf, pre, post, signed, errors, weather_map,
                )
                stock[u_dt] = out["pred_stock"]
                rent[u_dt] = out["pred_rent"]
                returns[u_dt] = out["pred_returns"]
                pre[u_dt] = out["signed_corr"]
                post[u_dt] = 0.0
                signed[u_dt] = out["signed_corr"]
                errors[u_dt] = 0.0
                results[step] = out["pred_stock"]
            return results

        hours = sorted(h for h in self.supported_horizons if h <= horizon_h) if series else [horizon_h]
        predictions = []
        short_hours = [h for h in hours if h <= 6]
        if short_hours:
            short = rollout(self._predict_short_step, short_hours[-1])
            predictions.extend(
                response(hour, "short_lgbm_hgbr_recursive", f"short_h{hour}", self.short_version, short[hour])
                for hour in short_hours
            )

        long_hours = [h for h in hours if h > 6]
        if long_hours:
            recursive = rollout(self._predict_recursive48_step, long_hours[-1])
            version = f"station_1210_1_48h_v{self.bundle.get('format_version', 1)}"
            for hour in long_hours:
                target = origin_dt + pd.Timedelta(hours=hour)
                meta = self.horizon_meta.get(hour) or {}
                direct_family = str(meta.get("direct_family") or "stock_l2")
                weight = _safe_float(meta.get("direct_weight"), 0.25)
                if np.isnan(weight):
                    weight = 0.25
                features = self._build_flow_feature_dict(
                    p_dt=origin_dt, u_dt=target, origin_dt=origin_dt, horizon_h=hour,
                    stock_buf=stock_buf, rent_buf=rent_buf, returns_buf=returns_buf,
                    obs_stock_buf=obs_stock_buf, obs_rent_buf=obs_rent_buf,
                    obs_returns_buf=obs_returns_buf, weather_map=weather_map,
                )
                direct_row = self._dict_to_float32_row(features, DEFAULT_FLOW_COLUMNS_76)
                direct_models = self.direct_bundles[hour]["models"]
                direct_model = direct_models.get(direct_family) or next(iter(direct_models.values()))
                direct_pred = max(0.0, _safe_float(predict_frame(direct_model, direct_row)[0], 0.0))
                blended = max(0.0, weight * direct_pred + (1.0 - weight) * recursive[hour])
                predictions.append(response(
                    hour, "hybrid_direct_recursive", f"hybrid_h{hour}_{direct_family}_w{weight:.2f}",
                    version, blended,
                ))

        return predictions

    def _format_response(
        self,
        origin_dt: pd.Timestamp,
        target_dt: pd.Timestamp,
        as_of_kst: datetime,
        horizon_h: int,
        model_used: str,
        submodel_key: str,
        model_version: str,
        pred_val: float,
        is_stale: bool,
        imputed_count: int,
        degraded_reasons: list[str],
        obs_delay_hours: int,
    ) -> dict[str, Any]:
        clean_pred = round(max(0.0, float(pred_val)), 2)
        origin_iso = origin_dt.to_pydatetime().replace(tzinfo=KST).isoformat()
        target_iso = target_dt.to_pydatetime().replace(tzinfo=KST).isoformat()

        return {
            # main.py 공통 응답 필드 (4457 호환)
            "station_id": self.station_id,
            "base_dt": origin_dt.isoformat(),
            "target_dt": target_dt.isoformat(),
            "horizon_h": horizon_h,
            "model_used": model_used,
            "submodel_key": submodel_key,
            "predicted_bikes": clean_pred,
            "predicted_bikes_int": max(0, int(round(clean_pred))),
            "is_stale": is_stale,
            "fallback_mode": False,
            "imputed_history_hours": imputed_count,
            # 1210 명세서 확장 필드
            "origin_at": origin_iso,
            "target_at": target_iso,
            "as_of_at": as_of_kst.isoformat(),
            "horizon_hours": horizon_h,
            "predicted_available_bikes": clean_pred,
            "model_version": model_version,
            "observation_delay_hours": obs_delay_hours,
            "input_status": "ok" if not degraded_reasons else "degraded",
            "degraded_reasons": degraded_reasons,
        }


def create_predictor(models_dir: str | Path = "models") -> Station1210Predictor:
    return Station1210Predictor(models_dir=models_dir, station_id=1210)
