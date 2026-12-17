"""Linux sampler regressions. Run with /usr/bin/python3 -m unittest."""
import io
import unittest
from unittest.mock import patch

from monitor_widget import CLK_TCK, PAGE_SIZE, Sampler


def stat_file(ticks=0, start=10):
    fields = ["S"] + ["0"] * 21
    fields[11], fields[19], fields[21] = str(ticks), str(start), "123"
    return io.BytesIO(("7 (my ) task) " + " ".join(fields)).encode())


class ProcessTests(unittest.TestCase):
    def setUp(self):
        self.s = Sampler()
        self.s.gpu_proc_ok = True

    def test_hidden_and_throttled_rankings(self):
        with patch("os.listdir", return_value=["7"]) as listing, \
                patch("builtins.open", return_value=stat_file()) as read:
            self.s.update_processes("mem")
            self.s.update_processes("mem")
            self.s.update_processes(None)
            listing.assert_called_once_with("/proc")
            read.assert_called_once_with("/proc/7/stat", "rb", buffering=0)
            self.assertEqual(self.s.top_mem, [("my ) task", 123 * PAGE_SIZE, 1)])

    def test_cpu_baseline_and_pid_reuse(self):
        self.s.ncpu = 2
        samples = [stat_file(), stat_file(CLK_TCK), stat_file(2 * CLK_TCK, start=99)]
        with patch("os.listdir", return_value=["7"]), \
                patch("time.monotonic", side_effect=[1, 2, 3]), \
                patch("builtins.open", side_effect=samples):
            self.s.update_processes("cpu")
            self.assertFalse(self.s.cpu_proc_ready)
            self.s.update_processes("cpu")
            self.assertEqual(self.s.top_cpu, [("my ) task", 50.0, 1)])
            self.s.update_processes("cpu")
            self.assertEqual(self.s.top_cpu, [])

    def test_gpu_refresh_deduplication_and_exit(self):
        def info(kib):
            return io.StringIO("drm-driver: amdgpu\ndrm-client-id: 1\n"
                               f"drm-memory-gtt: {kib} KiB\n")

        samples = [info(2), info(2), info(3), FileNotFoundError(), FileNotFoundError()]
        with patch.object(self.s, "_drm_fds", return_value=["4", "5"]) as discover, \
                patch("monitor_widget._read_text", return_value="app"), \
                patch("builtins.open", side_effect=samples):
            self.s._scan_gpu(["7"], True)
            self.assertEqual(self.s.top_gpu, [("app", 2048, 1)])
            self.s._scan_gpu(["7"], False)
            self.assertEqual(self.s.top_gpu, [("app", 3072, 1)])
            self.s._scan_gpu(["7"], False)
            self.assertFalse(self.s.top_gpu)
            discover.assert_called_once_with("7")
