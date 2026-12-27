"""The operator report must remain useful when one service is unavailable."""
import json
import subprocess
import unittest
from unittest.mock import patch

from scripts import exam_diagnostics as diagnostics


class ExamDiagnostics(unittest.TestCase):
    @patch.object(diagnostics, "docker")
    def test_discovers_only_the_selected_project_and_rejects_duplicates(self, docker):
        docker.return_value = "a api\nb ai_service\nc db\nd monitor"
        self.assertEqual(diagnostics.services("test"), {"api": "a", "ai_service": "b", "db": "c"})
        self.assertIn("label=com.docker.compose.project=test", docker.call_args.args)
        docker.return_value += "\ne api"
        with self.assertRaises(ValueError):
            diagnostics.services("test")

    @patch.object(diagnostics, "docker")
    def test_no_containers_never_samples_other_projects(self, docker):
        report = diagnostics.snapshot({})
        docker.assert_not_called()
        self.assertCountEqual(report["unavailable"], ["api", "ai_service", "db"])

    @patch.object(diagnostics, "docker")
    def test_inference_timeout_preserves_core_and_storage(self, docker):
        docker.side_effect = [
            "\n".join(json.dumps({"Container": name, "CPUPerc": "20%", "MemUsage": "1GiB", "PIDs": "8"})
                      for name in ("a", "b", "c")),
            '{"operations":{"answers":{"completed":7}}}',
            "/dev/vdb 4096 1024 3072 25% /app/ExamVideos",
            subprocess.TimeoutExpired("docker", 15),
        ]
        report = diagnostics.snapshot({"api": "a", "ai_service": "b", "db": "c"})
        self.assertEqual(report["unavailable"], ["inference"])
        self.assertEqual(report["core"]["operations"]["answers"]["completed"], 7)
        self.assertEqual(report["recordingFreeMiB"], 3)
        self.assertEqual(report["resources"]["db"]["cpu"], "20%")
