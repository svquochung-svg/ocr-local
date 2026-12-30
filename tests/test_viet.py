"""Chạy: uv run python -m unittest discover tests   (không cần mạng, không cần mô hình)"""
import sys
import unittest
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import viet


class GhepKyHieu(unittest.TestCase):
    def ok(self, v, r, want):
        self.assertEqual(viet.merge_symbols(v, r), (want, True))

    def test_ky_hieu_bi_doc_thanh_chu_hoac_so(self):
        self.ok("Dùng thuốc khi HbA1c 2 7,5% hoặc eGFR s 45 mL/phút.",
                "Dùng thuc khi HbA1c ≥ 7,5% hoc eGFR ≤ 45 mL/phút.",
                "Dùng thuốc khi HbA1c ≥ 7,5% hoặc eGFR ≤ 45 mL/phút.")
        self.ok("Nhiệt độ 38,5 ?C, liều 25 ug, sai số 1 0,3.",
                "Nhit đ 38,5 °C, liu 25 μg, sai s ± 0,3.",
                "Nhiệt độ 38,5 °C, liều 25 µg, sai số ± 0,3.")
        self.ok("nếu kali - 5,5 mmol/L; xem lại nếu - 3,5 mmol/L.",
                "nu kali > 5,5 mmol/L; xem li nu < 3,5 mmol/L.",
                "nếu kali > 5,5 mmol/L; xem lại nếu < 3,5 mmol/L.")

    def test_ky_hieu_dinh_so(self):
        self.ok("bạch cầu >12", "bch cu ≥12", "bạch cầu ≥12")
        self.ok("HbA1c 2 7,5% hoặc", "HbA1c ≥7,5% hoc", "HbA1c ≥7,5% hoặc")
        self.ok("giảm 2 50%.", "giàm≥ 50%.", "giảm ≥ 50%.")
        self.ok("5 130", "< 130", "< 130")
        self.ok("0,05-0,5 ug/kg/phút", "0,05-0,5 μg/kg/phút", "0,05-0,5 µg/kg/phút")
        self.ok("tiêm loại 2 2 65 tuổi", "tiêm loi 2 ≥ 65 tui", "tiêm loại 2 ≥ 65 tuổi")

    def test_bo_chu_so_trong_so_thi_van_bao(self):
        for v, r, want in (("tuổi 265 và", "tui ≥65 và", "tuổi ≥65 và"),
                           ("hoặc 54 G/L", "hoc < 4 G/L", "hoặc < 4 G/L")):
            self.assertEqual(viet.merge_symbols(v, r), (want, False))

    def test_ky_hieu_bi_bo_mat(self):
        self.ok("SpO2 90% ở người lớn", "SpO2 ≥ 90%  ngi ln", "SpO2 ≥ 90% ở người lớn")

    def test_khong_co_ky_hieu_thi_giu_nguyen(self):
        self.ok("Theo dõi kali máu", "Theo dõi kali máu", "Theo dõi kali máu")

    def test_khong_chac_thi_bao(self):
        self.assertFalse(viet.merge_symbols("đường huyết", "≥7,0 ≤9,1 abc")[1])
        self.assertFalse(viet.merge_symbols("kali > 5,5", "kali 5,5")[1])


class ChiaDong(unittest.TestCase):
    def test_chi_cat_o_khoang_trang(self):
        line = np.full((40, 2000), 255, np.uint8)
        for x in range(0, 2000, 100):                   # mỗi "từ" rộng 80, cách nhau 20
            line[8:32, x:x + 80] = 0
        parts = viet.split_line(line)
        self.assertGreater(len(parts), 1)
        self.assertTrue(np.array_equal(np.hstack(parts), line))
        for p in parts:
            self.assertLessEqual(p.shape[1], 640)
            self.assertEqual(p[20, -1], 255)            # không cắt ngang chữ


if __name__ == "__main__":
    unittest.main()
