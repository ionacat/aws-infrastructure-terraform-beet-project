"""포화 시점 예측 테스트 — 가짜 데이터 시뮬레이션
실행: cd monitoring/analyzer && python3 -m unittest -v

조건: 메모리 50%에서 분당 0.4% 증가, 노이즈 ±1.5%, 스파이크 4회 → 100분 뒤 90% 도달
"""
import unittest

import numpy as np

from saturation import hampel, lead_time_slack, time_to_threshold

THRESHOLD, LEAD, SAFETY = 90.0, 6.0, 5.0
WINDOW = 80                      # 최근 80포인트 = 40분치 (30초 간격)
SAT_AT = 100.0                   # 실제로 90%에 닿는 시각 (분)


def make_series(seed=42):
    rng = np.random.default_rng(seed)
    t = np.arange(0, SAT_AT + 0.5, 0.5)                  # 30초 간격
    y = 50 + 0.4 * t + rng.uniform(-1.5, 1.5, len(t))
    for i in rng.choice(np.arange(20, len(t) - 2), 4, replace=False):
        y[i] += 15                                        # 일시적 스파이크
    return t, y


def analyze_at(t, y, now, despike=True):
    mask = t <= now
    tt, yy = t[mask][-WINDOW:], y[mask][-WINDOW:]
    if despike:
        yy, _ = hampel(yy)
    return time_to_threshold(tt, yy, THRESHOLD, confidence=0.90, mode="trend")


def width(sat):
    if sat is None or sat["earliest"] is None or sat["latest"] is None:
        return float("inf")
    return sat["latest"] - sat["earliest"]


class SaturationTest(unittest.TestCase):
    def setUp(self):
        self.t, self.y = make_series()

    def test_스파이크를_찾아냄(self):
        _, spikes = hampel(self.y)
        self.assertGreaterEqual(len(spikes), 4)

    def test_포화에_가까워질수록_범위가_좁아짐(self):
        w40 = width(analyze_at(self.t, self.y, SAT_AT - 40))
        w20 = width(analyze_at(self.t, self.y, SAT_AT - 20))
        w10 = width(analyze_at(self.t, self.y, SAT_AT - 10))
        self.assertGreater(w40, w20)
        self.assertGreater(w20, w10)

    def test_범위가_실제_포화시점을_포함함(self):
        for before in (40, 20, 10):
            sat = analyze_at(self.t, self.y, SAT_AT - before)
            self.assertLessEqual(sat["earliest"], before + 1)      # 0.5분 간격 반올림 여유
            self.assertGreaterEqual(sat["latest"], before - 1)

    def test_스파이크_필터가_범위를_좁힘(self):
        now = SAT_AT - 20
        self.assertLess(width(analyze_at(self.t, self.y, now, despike=True)),
                        width(analyze_at(self.t, self.y, now, despike=False)))

    def test_리드타임_역산으로_늦지않게_확장시작(self):
        # 시간을 30초씩 흘리면서 처음으로 "지금 시작"이 나오는 시점
        first = None
        for now in np.arange(40, SAT_AT, 0.5):
            slack = lead_time_slack(analyze_at(self.t, self.y, now), LEAD, SAFETY)
            if slack is not None and slack <= 0:
                first = now
                break
        self.assertIsNotNone(first)
        remaining = SAT_AT - first
        self.assertGreater(remaining, LEAD)                 # 확장이 포화 전에 끝남
        self.assertLess(remaining, LEAD + SAFETY + 10)      # 너무 일찍 시작하지도 않음
        print(f"\n  → 포화 {remaining:.1f}분 전에 확장 시작, 완료 후 {remaining - LEAD:.1f}분 여유")

    def test_줄거나_평평하면_포화_없음(self):
        t = np.arange(0, 40, 0.5)
        self.assertIsNone(time_to_threshold(t, 60 - 0.1 * t, THRESHOLD))
        self.assertIsNone(lead_time_slack(None, LEAD, SAFETY))


if __name__ == "__main__":
    unittest.main()
