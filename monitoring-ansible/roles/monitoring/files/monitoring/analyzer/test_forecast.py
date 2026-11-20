"""예측 모듈 테스트 — 실행: cd monitoring/analyzer && python3 -m unittest -v"""
import unittest

import numpy as np

from forecast import forecast_series, remove_steps

MB = 1024 * 1024
TS = [i * 30.0 for i in range(60)]   # 30초 간격 30분
H4 = 4 * 3600


class ForecastTest(unittest.TestCase):
    # ── 급증 필터 ──────────────────────────────────────────
    def test_한번_늘고_끝난_급증은_추세로_안봄(self):
        # 10분째에 이미지 설치로 900MB 한 번 감소, 나머지는 평평 (11/12 실제 상황)
        vs = [5000 * MB if i < 20 else 4100 * MB for i in range(60)]
        r = forecast_series(TS, vs, H4, destep=True)
        self.assertGreaterEqual(r["steps_removed"], 1)
        self.assertAlmostEqual(r["predicted"], r["current"], delta=10 * MB)   # 예측이 실측처럼 평평
        self.assertGreater(r["upper"], 0)                                     # 알림 안 감

    def test_필터를_끄면_예전처럼_쭉_떨어짐(self):
        vs = [5000 * MB if i < 20 else 4100 * MB for i in range(60)]
        r = forecast_series(TS, vs, H4, destep=False)
        self.assertLess(r["predicted"], 0)                                    # predict_linear와 같은 오탐

    def test_계속_차오르면_그대로_잡음(self):
        # 30초마다 10MB씩 꾸준히 감소 → 4시간 뒤엔 고갈
        vs = [5000 * MB - 10 * MB * i for i in range(60)]
        r = forecast_series(TS, vs, H4, destep=True)
        self.assertEqual(r["steps_removed"], 0)
        self.assertLess(r["predicted"], 0)
        self.assertLess(r["upper"], 0)                                        # 꾸준하니까 범위 상한까지 0 밑 → 알림

    def test_꾸준히_줄다가_급증이_섞여도_추세는_유지(self):
        vs = [5000 * MB - 10 * MB * i - (900 * MB if i >= 30 else 0) for i in range(60)]
        r = forecast_series(TS, vs, H4, destep=True)
        self.assertEqual(r["steps_removed"], 1)
        self.assertAlmostEqual(r["slope"], -10 * MB / 30, delta=0.05 * MB)

    def test_잡음은_계단으로_안봄(self):
        vs = [5000 * MB + (3 * MB if i % 2 else -3 * MB) for i in range(60)]
        _, removed = remove_steps(vs)
        self.assertEqual(removed, 0)

    # ── 예측 범위 ──────────────────────────────────────────
    def test_범위는_예측값을_감쌈(self):
        rng = np.random.default_rng(1)
        vs = [5000 * MB - 2 * MB * i + rng.normal(0, 20 * MB) for i in range(60)]
        r = forecast_series(TS, vs, H4, destep=True)
        self.assertLess(r["lower"], r["predicted"])
        self.assertLess(r["predicted"], r["upper"])

    def test_들쭉날쭉하면_예측이_0밑이어도_확실하지_않으면_알림안감(self):
        # 평균적으로는 거의 평평한데 크게 출렁이는 데이터 → 우연히 기울기가 음수로 나와도 범위가 넓음
        rng = np.random.default_rng(7)
        vs = [1000 * MB - 0.3 * MB * i + rng.normal(0, 150 * MB) for i in range(60)]
        r = forecast_series(TS, vs, H4, destep=False)
        self.assertGreater(r["upper"], 0)

    def test_꾸준할수록_범위가_좁음(self):
        rng = np.random.default_rng(3)
        calm = [5000 * MB - 5 * MB * i + rng.normal(0, 2 * MB) for i in range(60)]
        noisy = [5000 * MB - 5 * MB * i + rng.normal(0, 50 * MB) for i in range(60)]
        w_calm = forecast_series(TS, calm, H4, destep=False)
        w_noisy = forecast_series(TS, noisy, H4, destep=False)
        self.assertLess(w_calm["upper"] - w_calm["lower"], w_noisy["upper"] - w_noisy["lower"])

    # ── 데이터 부족 ────────────────────────────────────────
    def test_데이터_부족하면_예측안함(self):
        self.assertIsNone(forecast_series(TS[:3], [1.0, 2.0, 3.0], 600, destep=False))

    def test_보는기간의_절반도_안쌓였으면_예측안함(self):
        # 2시간을 봐야 하는데 30분치밖에 없음 → 막 시작했을 때 과한 예측 방지
        vs = [5000 * MB] * 60
        self.assertIsNone(forecast_series(TS, vs, H4, destep=True, window_sec=2 * 3600))
        self.assertIsNotNone(forecast_series(TS, vs, H4, destep=True, window_sec=30 * 60))


if __name__ == "__main__":
    unittest.main()
