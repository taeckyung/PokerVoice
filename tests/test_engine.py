import threading
import time
import unittest

import numpy as np

import common
import engine as engine_mod
from config import Config
from fake_sd import DEFAULT_DEVICES, make_fake_sd

BLOCK = 480


def wait_until(pred, timeout=20.0):
    end = time.time() + timeout
    while time.time() < end:
        if pred():
            return True
        time.sleep(0.01)
    return False


class DeviceTests(unittest.TestCase):
    def setUp(self):
        self.sd = make_fake_sd()

    def test_picks_wasapi_devices(self):
        self.assertEqual(engine_mod.find_device(self.sd, None, True), 1)
        self.assertEqual(engine_mod.find_device(self.sd, None, False), 3)
        self.assertEqual(engine_mod.find_device(self.sd, "CABLE Input", False), 4)
        self.assertEqual(engine_mod.find_device(self.sd, "speakers", False), 3)  # not the MME entry 0

    def test_list_devices_wasapi_only(self):
        self.assertEqual(engine_mod.list_devices(self.sd, True), ["Microphone (USB Mic)", "CABLE Output (VB-Audio Virtual Cable)"])
        self.assertEqual(engine_mod.list_devices(self.sd, False), ["Speakers (Realtek)", "CABLE Input (VB-Audio Virtual Cable)"])

    def test_without_wasapi_all_host_apis(self):
        sd = make_fake_sd()
        sd.query_hostapis = lambda: [{"name": "MME", "default_input_device": 1, "default_output_device": 0}] * 2
        self.assertEqual(engine_mod.list_devices(sd, False), ["Speakers (Realtek)", "CABLE Input (VB-Audio Virtual Cable)"])
        self.assertEqual(engine_mod.find_device(sd, None, False), 0)

    def test_missing_device_message(self):
        with self.assertRaises(engine_mod.DeviceError) as cm:
            engine_mod.find_device(self.sd, "CABLE Input 2", False)
        self.assertIn("CABLE Input 2", str(cm.exception))


class EngineBase(unittest.TestCase):
    def make(self, sd, **cfg):
        e = engine_mod.Engine(common.MODEL, Config(**cfg), sd=sd)
        self.addCleanup(e.stop)
        return e


class EngineTests(EngineBase):
    def test_missing_cable_sets_error_without_raising(self):
        devices = [d for d in DEFAULT_DEVICES if "CABLE Input" not in d["name"]]
        sd = make_fake_sd(devices=devices)
        e = self.make(sd)
        e.start()
        snap = e.snapshot()
        self.assertFalse(snap["running"])
        self.assertIn("CABLE Input", snap["error"])
        self.assertEqual(sd.opened, [])

    def test_open_failure_sets_error_and_closes(self):
        sd = make_fake_sd(fail_open={4})  # input opens, cable output fails
        e = self.make(sd)
        e.start()
        snap = e.snapshot()
        self.assertFalse(snap["running"])
        self.assertTrue(snap["error"])
        self.assertTrue(all(s.closed for s in sd.opened))
        sd2 = make_fake_sd(fail_open=True)
        e2 = self.make(sd2)
        e2.start()
        self.assertTrue(e2.snapshot()["error"])

    def test_audio_reaches_cable_only_without_monitor(self):
        sd = make_fake_sd(waveform=common.sine(1.0))
        e = self.make(sd)
        e.start()
        self.assertTrue(e.snapshot()["running"], e.snapshot()["error"])
        self.assertTrue(sd.input_done.wait(10))
        time.sleep(0.05)
        e.stop()
        self.assertEqual([s.device for s in sd.opened], [1, 4])
        played = sd.played[4]
        self.assertGreater(sum(bool(np.any(b)) for b in played), 80)
        self.assertEqual(e.snapshot()["mutes"], 0)

    def test_monitor_stream_gets_same_audio(self):
        sd = make_fake_sd(waveform=common.sine(1.0))
        e = self.make(sd)
        e.set_monitor(True)
        e.start()
        self.assertTrue(sd.input_done.wait(10))
        time.sleep(0.05)
        e.stop()
        self.assertEqual([s.device for s in sd.opened], [1, 4, 3])
        cable = {b.tobytes() for b in sd.played[4] if np.any(b)}
        mon = {b.tobytes() for b in sd.played[3] if np.any(b)}
        self.assertGreater(len(mon), 50)
        self.assertGreaterEqual(len(cable & mon), 0.5 * len(mon))

    def test_set_monitor_while_running_restarts_with_monitor(self):
        sd = make_fake_sd()
        e = self.make(sd)
        e.start()
        self.assertEqual([s.device for s in sd.opened], [1, 4])
        e.set_monitor(True)
        self.assertTrue(e.snapshot()["running"])
        self.assertEqual([s.device for s in sd.opened][2:], [1, 4, 3])
        e.set_monitor(False)
        self.assertEqual(len(sd.opened), 7)

    def test_set_preset_updates_live_gate(self):
        sd = make_fake_sd()
        e = self.make(sd)
        e.start()
        g = e._proc.gate
        self.assertEqual((g.on_th, g.on_frames), (0.95, 10))
        n_streams = len(sd.opened)
        e.set_preset("fast")
        self.assertEqual((g.on_th, g.off_th, g.on_frames, g.off_frames), (0.7, 0.3, 3, 8))
        self.assertEqual(e.config.preset, "fast")
        self.assertEqual(len(sd.opened), n_streams)  # no restart
        with self.assertRaises(ValueError):
            e.set_preset("nope")

    def test_stop_twice_and_restart(self):
        sd = make_fake_sd()
        e = self.make(sd)
        e.stop()
        e.start()
        e.stop()
        e.stop()
        self.assertFalse(e.snapshot()["running"])
        e.restart()
        self.assertTrue(e.snapshot()["running"])

    def test_snapshot_keys(self):
        e = self.make(make_fake_sd())
        keys = {"running", "error", "prob", "muted", "bypass", "level_db", "mutes", "muted_seconds", "drops", "underruns", "latency_ms", "events"}
        self.assertTrue(keys <= set(e.snapshot()))
        e.start()
        time.sleep(0.2)
        s = e.snapshot()
        self.assertGreater(s["latency_ms"], 0)
        self.assertGreater(s["level_db"], -120)

    def test_queue_cap_drops_oldest(self):
        sd = make_fake_sd(waveform=common.sine(1.0), realtime=False)
        e = self.make(sd)
        e.start()
        self.assertTrue(sd.input_done.wait(10))
        self.assertLessEqual(len(e._cable_q), engine_mod.QUEUE_CAP)
        self.assertGreater(e.snapshot()["drops"], 0)  # fast feed outruns the output clock


class SnapshotSafetyTests(EngineBase):
    def test_events_copy_retries_on_concurrent_append(self):
        e = self.make(make_fake_sd())
        e._events.append((1.0, 0.5))

        class Flaky:
            def __init__(self, items, failures):
                self.items, self.failures = items, failures

            def __iter__(self):
                if self.failures:
                    self.failures -= 1
                    raise RuntimeError("deque mutated during iteration")
                return iter(self.items)

        e._events = Flaky([(1.0, 0.5)], failures=2)
        self.assertEqual(e.snapshot()["events"], [(1.0, 0.5)])
        # persistent failure: fall back to the previous copy instead of raising
        e._events = Flaky([(9.0, 9.0)], failures=99)
        self.assertEqual(e.snapshot()["events"], [(1.0, 0.5)])

    def test_snapshot_while_callback_appends(self):
        e = self.make(make_fake_sd())
        stop = threading.Event()

        def writer():
            while not stop.is_set():
                e._events.append((time.time(), 0.1))

        t = threading.Thread(target=writer)
        t.start()
        try:
            for _ in range(2000):
                e.snapshot()
        finally:
            stop.set()
            t.join()


class CounterPersistenceTests(EngineBase):
    def test_restart_keeps_counters_and_events(self):
        sd = make_fake_sd(waveform=common.load_demo()[: 48000 * 8], realtime=False)
        e = self.make(sd, preset="fast")
        e.start()
        self.assertTrue(sd.input_done.wait(120))
        before = e.snapshot()
        self.assertGreaterEqual(before["mutes"], 1)
        e._drops_cable, e._under_cable, e._drops_mon, e._under_mon = 4, 3, 2, 1  # pretend glitches happened
        before = e.snapshot()
        self.assertEqual((before["drops"], before["underruns"]), (6, 4))
        for action in (e.restart, lambda: e.set_monitor(True), lambda: e.set_monitor(False)):
            action()
            after = e.snapshot()
            for k in ("mutes", "muted_seconds", "drops", "underruns"):
                self.assertGreaterEqual(after[k], before[k], k)
            self.assertEqual(after["events"][: len(before["events"])], before["events"])
        self.assertGreaterEqual(e.snapshot()["drops"], 6)
        self.assertGreaterEqual(e.snapshot()["underruns"], 4)
        e.stop()
        e.stop()
        self.assertEqual(e.snapshot()["mutes"], before["mutes"])

    def test_mute_open_at_stop_is_recorded(self):
        e = self.make(make_fake_sd())
        e._was_muted, e._mute_start, e._mute_start_epoch, e._blocks = True, 10, 123.0, 60
        e._mutes = 1
        e.stop()
        self.assertEqual(e.snapshot()["events"], [(123.0, 0.5)])
        self.assertEqual(e.snapshot()["mutes"], 1)


class DemoTests(EngineBase):
    def test_demo_fast_preset_mutes(self):
        demo = common.load_demo()
        sd = make_fake_sd(waveform=demo, realtime=False)
        e = self.make(sd, preset="fast")
        e.start()
        self.assertTrue(sd.input_done.wait(120))
        s = e.snapshot()
        self.assertGreaterEqual(s["mutes"], 3)
        self.assertGreaterEqual(len(s["events"]), 3)
        self.assertGreater(s["muted_seconds"], 1.0)
        start, dur = s["events"][0]
        self.assertGreater(dur, 0.1)

    def test_bypass_blocks_mutes(self):
        sd = make_fake_sd(waveform=common.load_demo()[: 48000 * 8], realtime=False)
        e = self.make(sd, preset="fast")
        e.set_bypass(True)
        e.start()
        self.assertTrue(sd.input_done.wait(120))
        self.assertEqual(e.snapshot()["mutes"], 0)


class SelfTestTests(EngineBase):
    def test_not_running_returns_false(self):
        e = self.make(make_fake_sd())
        self.assertFalse(e.start_test(1))
        self.assertEqual(e.test_state(), ("idle", 0.0))
        self.assertIsNone(e.test_result())

    def test_recorder_arrays_and_spans(self):
        demo = common.load_demo()
        sd = make_fake_sd(waveform=demo, realtime=False, hold=True)
        e = self.make(sd, preset="fast")
        e.start()
        self.assertTrue(e.start_test(seconds=10))
        self.assertEqual(e.test_state()[0], "recording")
        sd.release.set()
        self.assertTrue(wait_until(lambda: e.test_state()[0] == "ready", 60))
        self.assertEqual(e.test_state(), ("ready", 1.0))
        raw, filt, rate, spans = e.test_result()
        self.assertEqual(rate, 48000)
        self.assertEqual(len(raw), 10 * 48000)
        self.assertEqual(len(filt), 10 * 48000)
        np.testing.assert_array_equal(raw, demo[: 10 * 48000])
        self.assertGreaterEqual(len(spans), 1)
        muted_blocks = set()
        for s, en in spans:
            bs, be = round(s * 100), round(en * 100)
            muted_blocks.update(range(bs, be))
            # first muted block ramps down; blocks after it are silent up to the (ramping-up) end block
            seg = filt[(bs + 1) * BLOCK : be * BLOCK]
            self.assertGreater(len(seg), 0)
            self.assertFalse(np.any(seg), f"span {s}-{en} not silent")
        for b in range(len(raw) // BLOCK):
            if b not in muted_blocks and (b - 1) not in muted_blocks:
                sl = slice(b * BLOCK, (b + 1) * BLOCK)
                np.testing.assert_array_equal(filt[sl], raw[sl])

    def test_play_test(self):
        sd = make_fake_sd(waveform=common.sine(1.5))
        e = self.make(sd)
        e.start()
        self.assertTrue(e.start_test(seconds=0.5))
        self.assertTrue(wait_until(lambda: e.test_state()[0] == "ready", 10))
        self.assertIsNone(e.play_test("raw"))
        self.assertTrue(wait_until(lambda: not e.snapshot()["playing"], 10))
        blocks = sd.played[3]  # default output = monitor device
        self.assertGreaterEqual(len(blocks), 50)
        self.assertTrue(any(np.any(b) for b in blocks))
        with self.assertRaises(ValueError):
            e.play_test("other")
        # stop mid-playback is safe
        self.assertIsNone(e.play_test("filtered"))
        e.stop_playback()
        e.stop_playback()
        self.assertFalse(e.snapshot()["playing"])

    def test_play_without_recording(self):
        e = self.make(make_fake_sd())
        e.start()
        self.assertTrue(e.play_test("raw"))  # message string


class AutoMicTests(EngineBase):
    """VB-Cable install can make Windows default to 'CABLE Output'; it must never become the automatic mic."""

    @staticmethod
    def sd_with_default_input(idx, devices=None):
        hostapis = [dict(h) for h in __import__("fake_sd").DEFAULT_HOSTAPIS]
        hostapis[1]["default_input_device"] = idx
        return make_fake_sd(devices=devices, hostapis=hostapis)

    def test_default_cable_is_replaced_by_first_other_input(self):
        sd = self.sd_with_default_input(2)
        self.assertEqual(engine_mod.find_device(sd, None, True), 1)
        e = self.make(sd)
        e.start()
        self.assertTrue(e.snapshot()["running"])
        self.assertEqual(sd.opened[0].device, 1)  # the input stream

    def test_only_cable_inputs_keeps_error_path(self):
        devices = [d for d in DEFAULT_DEVICES if "Microphone" not in d["name"]]  # indexes shift: CABLE Output is 1
        sd = self.sd_with_default_input(1, devices=devices)
        with self.assertRaises(engine_mod.DeviceError):
            engine_mod.find_device(sd, None, True)
        e = self.make(sd)
        e.start()
        snap = e.snapshot()
        self.assertFalse(snap["running"])
        common.use_language(self, "ko")
        self.assertIn("마이크", e.snapshot()["error"])
        common.use_language(self, "en")
        self.assertIn("microphone", e.snapshot()["error"])  # the stored error re-renders in the active language
        self.assertEqual(sd.opened, [])

    def test_explicit_cable_input_is_used_as_is(self):
        sd = self.sd_with_default_input(1)
        self.assertEqual(engine_mod.find_device(sd, "CABLE Output", True), 2)
        e = self.make(sd, input_device="CABLE Output")
        e.start()
        self.assertEqual(sd.opened[0].device, 2)

    def test_normal_default_unchanged_and_outputs_unaffected(self):
        sd = self.sd_with_default_input(1)
        self.assertEqual(engine_mod.find_device(sd, None, True), 1)
        self.assertEqual(engine_mod.find_device(sd, None, False), 3)


if __name__ == "__main__":
    unittest.main()
