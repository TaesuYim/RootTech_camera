"""충진 속도 3단계 (피스톤 1·2·3차 상승 속도, D2006·D2010·D2012) 계산. **임시 계산식**이다.

피스톤은 하강위치만큼 빨아들인 뒤 1차 상승 위치까지 1차 속도, 2차 상승 위치까지 2차 속도,
0까지 3차 속도로 내보낸다 (docs/충진기_업체_확인목록.md). 제대로 계산하려면 업체 답이 필요하다:
피스톤 위치의 ml 환산(C1), 비전이 써도 되는지와 허용 범위(C3), 속도 단위(C4), 노즐 상승과의 관계(B6).
속도 값은 충진기 화면과 같은 숫자다 (화면 20.0 = PLC 200, 맵 배율 10. 2026-12-28).
그 전까지 측정 → 화면 표시 → PLC 전송 흐름을 갖춰 두려고 아래 임시 규칙을 쓴다.

임시 규칙
- 용기 높이를 stage_split_pct(기본 60 %, 85 %)에서 나눠 아래·가운데·위 세 구간을 1·2·3차로 본다
- 구간마다 외경 지름²의 평균(단면적에 비례)을 구한다. 벽 두께는 모르므로 바깥 지름을 쓴다
- i차 속도 = 기본 속도 i × (i 구간 단면적 / 1 구간 단면적). 좁은 구간은 액면이 빨리 오르므로 천천히 넣는다
- speed_min~speed_max로 자른다. 원통 용기면 기본 속도(20.0·10.0·5.0) 그대로다
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from roottech.measure.silhouette import MeasureResult

# 맵(config/plc_map.yaml)의 피스톤 1·2·3차 상승 속도
FILL_KEYS = ("rise1_speed", "rise2_speed", "rise3_speed")


@dataclass(frozen=True)
class FillSettings:
    stage_split_pct: tuple[float, float] = (60.0, 85.0)
    base_speed: tuple[float, float, float] = (20.0, 10.0, 5.0)
    speed_min: float = 1.0
    speed_max: float = 20.0

    @classmethod
    def from_config(cls, c: dict | None) -> "FillSettings":
        c = c or {}
        d = cls()
        split = tuple(float(v) for v in c.get("stage_split_pct", d.stage_split_pct))
        base = tuple(float(v) for v in c.get("base_speed", d.base_speed))
        s = cls(split, base, float(c.get("speed_min", d.speed_min)), float(c.get("speed_max", d.speed_max)))  # type: ignore[arg-type]
        if len(split) != 2 or not 0 < split[0] < split[1] < 100:
            raise ValueError(f"fill.stage_split_pct는 0 < a < b < 100인 두 값: {list(split)}")
        if len(base) != 3 or min(base) <= 0:
            raise ValueError(f"fill.base_speed는 0보다 큰 값 세 개: {list(base)}")
        if not 0 < s.speed_min <= s.speed_max:
            raise ValueError(f"fill.speed_min·speed_max 확인: {s.speed_min}, {s.speed_max}")
        return s


@dataclass
class FillPlan:
    speeds: tuple[float, float, float]   # 충진기 화면 숫자 (소수 한 자리)
    bands: list[tuple[float, float]]     # 1·2·3차 구간 높이 (mm, 아래 → 위)
    band_d: list[float | None]           # 구간 평균 지름 (mm). 곡선 자료가 없는 구간은 None (기본 속도 그대로)

    def text(self, sep: str = " · ") -> str:
        return sep.join(f"{v:.1f}" for v in self.speeds)


def plan_fill(res: MeasureResult, s: FillSettings) -> tuple[FillPlan | None, str]:
    """측정 결과로 3단계 속도를 계산한다. (계획, 계산 못 한 이유)."""
    if not res.ok:
        return None, "측정 실패"
    if res.height is None:
        return None, "용기 윗부분이 화면 밖이라 높이를 모릅니다"
    h = np.asarray(res.profile_h, dtype=float)
    d = np.asarray(res.profile_d, dtype=float)
    if h.size == 0:
        return None, "높이별 지름 곡선이 없습니다"
    H = float(res.height)
    cuts = [0.0, H * s.stage_split_pct[0] / 100, H * s.stage_split_pct[1] / 100, H]
    bands = [(cuts[i], cuts[i + 1]) for i in range(3)]
    areas: list[float | None] = []
    band_d: list[float | None] = []
    for lo, hi in bands:
        m = (h >= lo) & (h < hi) if hi < H else (h >= lo) & (h <= hi)
        if m.any():
            a = float(np.mean(d[m] ** 2))
            areas.append(a)
            band_d.append(float(np.sqrt(a)))
        else:
            areas.append(None)
            band_d.append(None)
    ref = next((a for a in areas if a), None)       # 1 구간이 비면 처음 자료가 있는 구간
    speeds = []
    for base, a in zip(s.base_speed, areas):
        v = base * (a / ref) if a and ref else base
        speeds.append(float(min(s.speed_max, max(s.speed_min, round(v, 1)))))
    return FillPlan((speeds[0], speeds[1], speeds[2]), bands, band_d), ""
