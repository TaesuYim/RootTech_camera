from datetime import datetime, timedelta

import numpy as np
import pytest

from roottech.storage import AdminAuth, HistoryRow, HistoryStore, Product, ProductStore, new_record_id


def test_products(tmp_path):
    s = ProductStore(tmp_path)
    s.put(Product(12, "토너 150ml", ref_max_od=52.5))
    s.select(12)
    s2 = ProductStore(tmp_path)
    assert s2.current.name == "토너 150ml"
    with pytest.raises(ValueError):
        s2.put(Product(12, "중복"))
    s2.put(Product(13, "토너 150ml"), old_no=12)   # 번호 바꾸기
    assert s2.current_no == 13 and 12 not in s2.products
    with pytest.raises(ValueError):
        s2.put(Product(101, "범위 밖"))


def row(t, no=1, d=52.3):
    return HistoryRow(new_record_id(t), t, no, "토너", 30.0, d, 52.8, 148.6, 18.2, "정상", 0.02)


def test_history_add_update_query(tmp_path):
    h = HistoryStore(tmp_path)
    now = datetime.now().replace(microsecond=0)
    r1, r2 = row(now - timedelta(days=10), 1), row(now, 2)
    h.add(r1)
    h.add(r2)
    r2.sent, r2.sent_value = "성공", 52.3
    h.update(r2)
    all_rows = h.query()
    assert [r.id for r in all_rows] == [r2.id, r1.id]
    assert all_rows[0].sent == "성공" and all_rows[0].guide_d == pytest.approx(52.3)
    assert [r.id for r in h.query(since=now - timedelta(days=7))] == [r2.id]
    assert [r.id for r in h.query(product_no=1)] == [r1.id]
    text = (tmp_path / "history" / f"{now:%Y-%m}.csv").read_bytes()
    assert text.startswith(b"\xef\xbb\xbf")   # 엑셀용 BOM
    assert "가이드지름" in text.decode("utf-8-sig").splitlines()[0]


def test_image_prune_and_export(tmp_path):
    h = HistoryStore(tmp_path / "d", image_keep=2)
    img = np.zeros((10, 10), np.uint8)
    names = []
    for i in range(3):
        r = row(datetime.now())
        r.image = h.save_image(r.id, img, {"a": i})
        names.append(r.image)
        h.add(r)
    assert not (h.img_dir / names[0]).exists() and (h.img_dir / names[2]).exists()
    loaded, ov = h.load_image(names[2])
    assert loaded.shape == (10, 10) and ov == {"a": 2}
    assert h.export(tmp_path / "usb", None) == 3


def test_admin(tmp_path):
    a = AdminAuth(tmp_path)
    assert not a.is_set and not a.check("1234")
    a.set_password("1234")
    assert AdminAuth(tmp_path).check("1234") and not AdminAuth(tmp_path).check("0000")
    assert "1234" not in (tmp_path / "admin.yaml").read_text()
    with pytest.raises(ValueError):
        a.set_password("12a4")


def test_alarm_store(tmp_path):
    from roottech.storage import AlarmStore
    a = AlarmStore(tmp_path, max_rows=3)
    for i in range(5):
        a.add("발생", f"알람 {i}")
    assert [r.text for r in a.recent()] == ["알람 4", "알람 3", "알람 2"]
    b = AlarmStore(tmp_path, max_rows=3)          # 다시 읽어도 같다
    assert [r.text for r in b.recent()] == ["알람 4", "알람 3", "알람 2"]
    b.clear()
    assert AlarmStore(tmp_path).rows == []
