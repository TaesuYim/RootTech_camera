"""데이터 저장 (docs/UI_설계.md 11장). 폴더는 설정 data_dir (기본 ~/roottech_data)."""

from __future__ import annotations

import csv
import hashlib
import json
import os
import secrets
import shutil
import time
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta
from pathlib import Path

import cv2
import numpy as np

from roottech.config import read_yaml, write_yaml


# ====================================================================== 품목
@dataclass
class Product:
    no: int                       # 충진기 제품 No.와 같은 번호 (1~100)
    name: str                     # 10자 이내 권장
    part_no: str = ""
    formulation: str = ""
    ref_max_od: float | None = None
    ref_height: float | None = None
    ref_neck: float | None = None
    light_level: int | None = None
    exposure_us: int | None = None
    memo: str = ""
    last_measured: str = ""       # "2026-12-10 14:32"


class ProductStore:
    def __init__(self, data_dir: Path):
        self.path = data_dir / "products.yaml"
        self.products: dict[int, Product] = {}
        self.current_no: int | None = None
        self.load()

    def load(self) -> None:
        data = read_yaml(self.path) or {}
        self.products = {}
        for p in data.get("products") or []:
            prod = Product(**{k: v for k, v in p.items() if k in Product.__dataclass_fields__})
            self.products[prod.no] = prod
        self.current_no = data.get("current")
        if self.current_no not in self.products:
            self.current_no = None

    def save(self) -> None:
        write_yaml(self.path, {
            "current": self.current_no,
            "products": [asdict(p) for p in self.sorted()],
        })

    def sorted(self) -> list[Product]:
        return [self.products[k] for k in sorted(self.products)]

    @property
    def current(self) -> Product | None:
        return self.products.get(self.current_no) if self.current_no else None

    def select(self, no: int) -> None:
        if no not in self.products:
            raise KeyError(no)
        self.current_no = no
        self.save()

    def put(self, p: Product, old_no: int | None = None) -> None:
        if not 1 <= p.no <= 100:
            raise ValueError("품목 번호는 1~100")
        if p.no != old_no and p.no in self.products:
            raise ValueError(f"{p.no}번 품목이 이미 있습니다")
        if old_no is not None and old_no != p.no:
            self.products.pop(old_no, None)
            if self.current_no == old_no:
                self.current_no = p.no
        self.products[p.no] = p
        self.save()

    def delete(self, no: int) -> None:
        self.products.pop(no, None)
        if self.current_no == no:
            self.current_no = None
        self.save()

    def free_no(self) -> int | None:
        return next((n for n in range(1, 101) if n not in self.products), None)


class ListStore:
    """제형 목록처럼 문자열 목록 하나를 저장한다."""

    def __init__(self, path: Path):
        self.path = path
        self.items: list[str] = list(read_yaml(path) or [])

    def save(self) -> None:
        write_yaml(self.path, self.items)


# ====================================================================== 이력
HISTORY_FIELDS = [
    "id", "일시", "품목번호", "품목명", "가이드높이", "가이드지름", "최대외경", "전체높이", "입구지름",
    "충진속도", "기준핀", "기준핀편차", "전송", "전송값", "전송항목", "전송시각", "이미지",
]


@dataclass
class HistoryRow:
    id: str
    time: datetime
    product_no: int | None
    product_name: str
    guide_h: float | None
    guide_d: float | None
    max_od: float | None
    height: float | None
    neck_d: float | None
    pin: str
    pin_dev: float | None
    sent: str = "안 함"             # "안 함" | "성공" | "실패: ..."
    sent_value: float | None = None  # 가이드 지름 전송값 (D2050. 2026-12-28 12:21까지는 D2100)
    sent_time: str = ""
    image: str = ""
    fill_speeds: str = ""            # 충진 속도 1·2·3차 임시 계산값 "200/100/50" (2026-12-14)
    sent_items: str = ""             # 써서 확인한 주소 "D2050 D2006 D2010 D2012"

    def to_csv(self) -> dict:
        f = lambda v: "" if v is None else f"{v:.2f}"
        return {
            "id": self.id, "일시": self.time.strftime("%Y-%m-%d %H:%M:%S"),
            "품목번호": "" if self.product_no is None else self.product_no, "품목명": self.product_name,
            "가이드높이": f(self.guide_h), "가이드지름": f(self.guide_d), "최대외경": f(self.max_od),
            "전체높이": f(self.height), "입구지름": f(self.neck_d), "충진속도": self.fill_speeds,
            "기준핀": self.pin, "기준핀편차": f(self.pin_dev), "전송": self.sent, "전송값": f(self.sent_value),
            "전송항목": self.sent_items, "전송시각": self.sent_time, "이미지": self.image,
        }

    @classmethod
    def from_csv(cls, d: dict) -> "HistoryRow":
        g = lambda k: float(d[k]) if d.get(k) not in (None, "") else None
        return cls(
            id=d["id"], time=datetime.strptime(d["일시"], "%Y-%m-%d %H:%M:%S"),
            product_no=int(d["품목번호"]) if d.get("품목번호") else None, product_name=d.get("품목명", ""),
            guide_h=g("가이드높이"), guide_d=g("가이드지름"), max_od=g("최대외경"), height=g("전체높이"),
            neck_d=g("입구지름"), pin=d.get("기준핀", ""), pin_dev=g("기준핀편차"), sent=d.get("전송", ""),
            sent_value=g("전송값"), sent_time=d.get("전송시각", ""), image=d.get("이미지", ""),
            fill_speeds=d.get("충진속도") or "", sent_items=d.get("전송항목") or "",
        )


class HistoryStore:
    """월별 CSV (history/2026-12.csv). 엑셀에서 한글이 깨지지 않게 UTF-8 BOM으로 쓴다.

    측정할 때 한 줄을 쓰고, 전송하면 그 줄을 고친다 (셋업용이라 파일이 작아 통째로 다시 쓴다).
    """

    def __init__(self, data_dir: Path, image_keep: int = 200):
        self.dir = data_dir / "history"
        self.img_dir = data_dir / "images"
        self.dir.mkdir(parents=True, exist_ok=True)
        self.img_dir.mkdir(parents=True, exist_ok=True)
        self.image_keep = image_keep

    def _file(self, t: datetime) -> Path:
        return self.dir / f"{t:%Y-%m}.csv"

    def _read_file(self, path: Path) -> list[HistoryRow]:
        if not path.exists():
            return []
        with open(path, encoding="utf-8-sig", newline="") as f:
            return [HistoryRow.from_csv(d) for d in csv.DictReader(f)]

    def _write_file(self, path: Path, rows: list[HistoryRow]) -> None:
        tmp = path.with_suffix(".tmp")
        with open(tmp, "w", encoding="utf-8-sig", newline="") as f:
            w = csv.DictWriter(f, fieldnames=HISTORY_FIELDS)
            w.writeheader()
            for r in rows:
                w.writerow(r.to_csv())
        os.replace(tmp, path)

    def add(self, row: HistoryRow) -> None:
        path = self._file(row.time)
        if not path.exists():
            self._write_file(path, [row])
            return
        with open(path, encoding="utf-8-sig", newline="") as f:
            header = next(csv.reader(f), [])
        if header != HISTORY_FIELDS:
            # 열이 바뀌기 전 파일: 새 열 순서로 통째로 다시 쓴다
            self._write_file(path, self._read_file(path) + [row])
            return
        with open(path, "a", encoding="utf-8", newline="") as f:
            csv.DictWriter(f, fieldnames=HISTORY_FIELDS).writerow(row.to_csv())

    def update(self, row: HistoryRow) -> None:
        path = self._file(row.time)
        rows = self._read_file(path)
        rows = [row if r.id == row.id else r for r in rows]
        self._write_file(path, rows)

    def query(self, since: datetime | None = None, product_no: int | None = None) -> list[HistoryRow]:
        out = []
        for path in sorted(self.dir.glob("*.csv"), reverse=True):
            if since and path.stem < f"{since:%Y-%m}":
                continue
            for r in self._read_file(path):
                if since and r.time < since:
                    continue
                if product_no is not None and r.product_no != product_no:
                    continue
                out.append(r)
        out.sort(key=lambda r: r.time, reverse=True)
        return out

    # ---- 이미지
    def save_image(self, rec_id: str, img: np.ndarray, overlay: dict) -> str:
        name = f"{rec_id}.png"
        cv2.imwrite(str(self.img_dir / name), img, [cv2.IMWRITE_PNG_COMPRESSION, 1])
        with open(self.img_dir / f"{rec_id}.json", "w", encoding="utf-8") as f:
            json.dump(overlay, f)
        self._prune()
        return name

    def load_image(self, name: str) -> tuple[np.ndarray | None, dict]:
        p = self.img_dir / name
        if not name or not p.exists():
            return None, {}
        img = cv2.imread(str(p), cv2.IMREAD_GRAYSCALE)
        ov = {}
        j = p.with_suffix(".json")
        if j.exists():
            ov = json.loads(j.read_text(encoding="utf-8"))
        return img, ov

    def _prune(self) -> None:
        imgs = sorted(self.img_dir.glob("*.png"), key=lambda p: p.stat().st_mtime)
        for p in imgs[:max(0, len(imgs) - self.image_keep)]:
            p.unlink(missing_ok=True)
            p.with_suffix(".json").unlink(missing_ok=True)

    def free_bytes(self) -> int:
        return shutil.disk_usage(self.dir).free

    def export(self, dest: Path, since: datetime | None) -> int:
        """고른 기간의 CSV와 이미지를 dest/roottech_YYYYmmdd_HHMM/ 에 복사. 복사한 측정 건수를 돌려준다."""
        rows = self.query(since)
        out = dest / f"roottech_{datetime.now():%Y%m%d_%H%M}"
        (out / "images").mkdir(parents=True, exist_ok=True)
        with open(out / "history.csv", "w", encoding="utf-8-sig", newline="") as f:
            w = csv.DictWriter(f, fieldnames=HISTORY_FIELDS)
            w.writeheader()
            for r in sorted(rows, key=lambda r: r.time):
                w.writerow(r.to_csv())
        for r in rows:
            if r.image and (self.img_dir / r.image).exists():
                shutil.copy2(self.img_dir / r.image, out / "images" / r.image)
                j = (self.img_dir / r.image).with_suffix(".json")
                if j.exists():
                    shutil.copy2(j, out / "images" / j.name)
        return len(rows)


def new_record_id(t: datetime | None = None) -> str:
    t = t or datetime.now()
    return f"{t:%Y%m%d_%H%M%S}_{secrets.token_hex(2)}"


def period_start(kind: str) -> datetime | None:
    now = datetime.now()
    if kind == "today":
        return now.replace(hour=0, minute=0, second=0, microsecond=0)
    if kind == "7d":
        return now - timedelta(days=7)
    return None


# ====================================================================== 보정 결과
class CalibrationStore:
    """calibration.yaml: 기준 핀 등록값 등. measure 설정 위에 덮어쓴다."""

    def __init__(self, data_dir: Path):
        self.path = data_dir / "calibration.yaml"
        data = read_yaml(self.path) or {}
        self.values: dict = data.get("values") or {}
        self.log: list[dict] = data.get("log") or []

    def set(self, kind: str, values: dict, note: str = "") -> None:
        self.values.update(values)
        self.log.append({"time": datetime.now().strftime("%Y-%m-%d %H:%M"), "kind": kind,
                         "values": {k: (round(v, 4) if isinstance(v, float) else v) for k, v in values.items()},
                         "note": note})
        write_yaml(self.path, {"values": self.values, "log": self.log[-200:]})

    def days_since_last(self) -> int | None:
        if not self.log:
            return None
        t = datetime.strptime(self.log[-1]["time"], "%Y-%m-%d %H:%M")
        return (datetime.now() - t).days


# ====================================================================== 알람 이력
ALARM_FIELDS = ["일시", "구분", "내용"]


@dataclass
class AlarmRow:
    time: datetime
    kind: str          # "발생" | "복구" | "측정" | "전송" | "핀"
    text: str


class AlarmStore:
    """alarms.csv: 장치 끊김·복구, 측정 실패, 기준 핀 실패, PLC 전송 실패를 시간순으로 남긴다.

    충진기 HMI의 알람 이력과 같은 쓰임. 줄이 max_rows를 넘으면 오래된 것부터 지운다.
    """

    def __init__(self, data_dir: Path, max_rows: int = 2000):
        self.path = data_dir / "alarms.csv"
        self.max_rows = max_rows
        self.rows: list[AlarmRow] = []
        if self.path.exists():
            with open(self.path, encoding="utf-8-sig", newline="") as f:
                for d in csv.DictReader(f):
                    try:
                        self.rows.append(AlarmRow(datetime.strptime(d["일시"], "%Y-%m-%d %H:%M:%S"), d["구분"], d["내용"]))
                    except (KeyError, ValueError):
                        continue

    def add(self, kind: str, text: str, when: datetime | None = None) -> AlarmRow:
        row = AlarmRow((when or datetime.now()).replace(microsecond=0), kind, text)
        self.rows.append(row)
        if len(self.rows) > self.max_rows:
            self.rows = self.rows[-self.max_rows:]
            self._rewrite()
        else:
            new = not self.path.exists()
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with open(self.path, "a", encoding="utf-8-sig" if new else "utf-8", newline="") as f:
                w = csv.writer(f)
                if new:
                    w.writerow(ALARM_FIELDS)
                w.writerow([row.time.strftime("%Y-%m-%d %H:%M:%S"), row.kind, row.text])
        return row

    def _rewrite(self) -> None:
        tmp = self.path.with_suffix(".tmp")
        with open(tmp, "w", encoding="utf-8-sig", newline="") as f:
            w = csv.writer(f)
            w.writerow(ALARM_FIELDS)
            for r in self.rows:
                w.writerow([r.time.strftime("%Y-%m-%d %H:%M:%S"), r.kind, r.text])
        os.replace(tmp, self.path)

    def recent(self) -> list[AlarmRow]:
        """새것부터."""
        return self.rows[::-1]

    def clear(self) -> None:
        self.rows = []
        self._rewrite()


# ====================================================================== 관리자 비밀번호
class AdminAuth:
    """숫자 4자리 비밀번호. PBKDF2 해시로 저장 (admin.yaml)."""

    ITER = 100_000

    def __init__(self, data_dir: Path):
        self.path = data_dir / "admin.yaml"
        self.data = read_yaml(self.path) or {}

    @property
    def is_set(self) -> bool:
        return bool(self.data.get("hash"))

    def _hash(self, pw: str, salt: bytes) -> str:
        return hashlib.pbkdf2_hmac("sha256", pw.encode(), salt, self.ITER).hex()

    def set_password(self, pw: str) -> None:
        if not (len(pw) == 4 and pw.isdigit()):
            raise ValueError("비밀번호는 숫자 4자리")
        salt = secrets.token_bytes(16)
        self.data = {"salt": salt.hex(), "hash": self._hash(pw, salt), "changed": time.strftime("%Y-%m-%d %H:%M")}
        write_yaml(self.path, self.data)

    def check(self, pw: str) -> bool:
        if not self.is_set:
            return False
        return secrets.compare_digest(self._hash(pw, bytes.fromhex(self.data["salt"])), self.data["hash"])
