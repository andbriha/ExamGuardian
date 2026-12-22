import unittest
from evaluate_episodes import evaluate_episodes


class EvaluateEpisodesTests(unittest.TestCase):
    def test_metrics_report_false_rate_recall_fragmentation_and_delay(self):
        predictions = []
        for ts in range(1800):
            predicted = []
            # True phone episode at 100..120 with a 1s dropout at 110 (should stay 1 card).
            if 100 <= ts <= 120 and ts != 110:
                predicted.append("cell_phone")
            # False phone episode at 500..505 (no ground truth).
            if 500 <= ts <= 505:
                predicted.append("cell_phone")
            predictions.append({"session": "s1", "relative_ts": ts, "predicted": predicted, "sample_interval": 1})

        truth = [{"session": "s1", "start": "100", "end": "120", "type": "cell_phone"}]
        report = evaluate_episodes(predictions, truth)
        phone = report["per_type"]["cell_phone"]
        self.assertEqual(phone["true_intervals"], 1)
        self.assertEqual(phone["matched_intervals"], 1)
        self.assertEqual(phone["episode_recall"], 1.0)
        self.assertEqual(phone["cards_per_true_interval"], 1.0)
        self.assertEqual(phone["false_cards"], 1)
        self.assertAlmostEqual(phone["false_cards_per_hour"], 2.0, delta=0.05)
        self.assertEqual(phone["detection_delay_seconds"]["p50"], 2.0)
        self.assertEqual(report["overall"]["emitted_cards"], 2)


if __name__ == "__main__":
    unittest.main()
