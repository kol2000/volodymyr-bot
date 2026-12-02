import unittest

from football_adaptive_calibration_v1 import calibrate


class CalibrationTests(unittest.TestCase):

    def test_empty_history(self):

        p = (.5, .25, .25)

        self.assertEqual(calibrate(p, []), p)

    def test_insufficient_history(self):

        p = (.5, .25, .25)

        history = [(p, 0)] * 39

        self.assertEqual(calibrate(p, history), p)

    def test_home_underestimated(self):

        p = (.4, .3, .3)

        history = [(p, 0)] * 120

        adjusted = calibrate(p, history)

        self.assertGreater(adjusted[0], p[0])

    def test_draw_overestimated(self):

        p = (.4, .3, .3)

        history = [(p, 0), (p, 2)] * 60

        adjusted = calibrate(p, history)

        self.assertLess(adjusted[1], p[1])

    def test_normalization(self):

        p = (.4, .3, .3)

        adjusted = calibrate(p, [(p, 2)] * 120)

        self.assertAlmostEqual(sum(adjusted), 1)

    def test_invalid_probability(self):

        with self.assertRaises(ValueError):

            calibrate((.7, .3, .3), [])

    def test_invalid_outcome(self):

        p = (.4, .3, .3)

        with self.assertRaises(ValueError):

            calibrate(p, [(p, 3)] * 120)

    def test_history_unchanged(self):

        p = (.4, .3, .3)

        history = [(p, 1)] * 120

        old = list(history)

        calibrate(p, history)

        self.assertEqual(history, old)

    def test_window(self):

        p = (.4, .3, .3)

        history = (
            [(p, 0)] * 120
            + [(p, 2)] * 60
        )

        self.assertEqual(
            calibrate(p, history, 60),
            calibrate(p, history[-60:], 60),
        )


if __name__ == "__main__":
    unittest.main()
