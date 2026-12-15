"""出杯 CLI 的干跑测试：不连蓝牙、不需要 bleak，只验证编排与帧序列。"""

import contextlib
import importlib.util
import io
import os
import json
import struct
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


proto = load("xbloom_proto", ROOT / "scripts/xbloom_proto.py")
brew = load("xbloom_brew", ROOT / "scripts/xbloom_brew.py")
EXAMPLE = ROOT / "examples/ethiopia-duwancho.recipe.json"


class DryRunTests(unittest.TestCase):
    def test_dry_run_prints_plan_without_bluetooth(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = brew.main(["brew", "--recipe", str(EXAMPLE)])
        text = out.getvalue()
        self.assertEqual(code, 0)
        self.assertIn("干跑结束", text)
        self.assertIn("克豆", text)
        self.assertIn("干跑结束", text)
        self.assertNotIn("5801", text)   # 默认不吐十六进制，普通人看不懂
        self.assertNotIn("bleak", sys.modules)

    def test_plan_matches_example_recipe(self):
        payload = json.loads(EXAMPLE.read_text())
        plan = brew.build(payload)
        labels = [label for label, _ in plan]
        self.assertTrue(labels[0].startswith("handshake"))
        self.assertEqual(labels[-1], "execute 8002")
        self.assertTrue(labels[1].startswith("back_home"))
        self.assertIn("dose", labels[3])
        self.assertEqual(struct.unpack('<H', plan[-1][1][3:5])[0], proto.CMD_EXECUTE)

    def test_current_recipe_is_valid_and_brewable(self):
        """示例配方必须合法且可编码（用户自己的 recipes/current.json 不进仓库，CI 里没有）。"""
        payload = json.loads(EXAMPLE.read_text())
        sys.path.insert(0, str(ROOT / "scripts"))
        import recipe_preview
        recipe_preview.validate(payload)
        plan = brew.build(payload)
        self.assertEqual(len(plan), 7)

    def test_invalid_recipe_exits_nonzero_before_bluetooth(self):
        import tempfile
        bad = json.loads(EXAMPLE.read_text())
        bad["recipe"]["pours"][0]["flowRate"] = 7.0
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "bad.json"
            path.write_text(json.dumps(bad))
            err = io.StringIO()
            out = io.StringIO()
            with contextlib.redirect_stderr(err), contextlib.redirect_stdout(out):
                code = brew.main(["brew", "--recipe", str(path), "--start"])
        self.assertEqual(code, 1)
        self.assertIn("flowRate", out.getvalue())
        self.assertNotIn("bleak", sys.modules)


class RunLogTests(unittest.TestCase):
    """出杯记录：没有口感也要能留下机器侧证据。"""

    def _payload(self):
        return json.loads(EXAMPLE.read_text())

    def setUp(self):
        import tempfile
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        os.environ["XBLOOM_RUNS_DIR"] = self._tmp.name
        self.addCleanup(os.environ.pop, "XBLOOM_RUNS_DIR", None)

    def test_log_written_without_taste_note(self):
        class FakeSession:
            info = {"serial": "TESTSERIAL", "firmware": "V0", "mode": "Pro"}
            initial_mode = "Auto"
        brew.write_run_log(self._payload(), "completed", 4, 171.2, FakeSession())
        folder = Path(self._tmp.name)
        files = sorted(folder.glob("*.json"))
        self.assertTrue(files, "没有写出记录")
        record = json.loads(files[-1].read_text())
        for key in ("outcome", "pours_observed", "duration_s", "fingerprint",
                    "expected_cup_g", "machine", "mode_before"):
            self.assertIn(key, record)
        self.assertEqual(record["outcome"], "completed")
        self.assertEqual(record["pours_observed"], 4)
        self.assertEqual(record["mode_before"], "Auto")
        self.assertIsNone(record["taste_note"])
        self.assertEqual(record["expected_cup_g"], 231)

    def test_human_failure_messages_avoid_jargon(self):
        for exc, must in ((Exception("没有扫到机器"), "找不到咖啡机"),
                          (Exception("缺水"), "没水"),
                          (Exception("握手没有回应"), "没回应")):
            self.assertIn(must, brew.human_failure(exc))
        self.assertNotIn("40522", brew.human_failure(Exception("缺水")))


class SuccessCriterionTests(unittest.TestCase):
    """什么算"冲好了"。

    2026-10-29 踩过一次：加了"四段齐全但收尾信号丢失"这个状态，却没把它算进成功，
    结果杯子满了、屏幕写"等太久"。这组测试守的就是这条线。
    """

    def test_both_success_states_count(self):
        self.assertTrue(brew.brew_succeeded("completed"))
        self.assertTrue(brew.brew_succeeded("completed_no_signal"))

    def test_failures_do_not_count(self):
        for outcome in ("stopped", "timeout", "fault", "no_water", "unknown"):
            self.assertFalse(brew.brew_succeeded(outcome), outcome)

    def test_success_branch_uses_the_helper(self):
        """防止有人把判定改回写死的 outcome == "completed"。"""
        source = (ROOT / "scripts/xbloom_brew.py").read_text()
        self.assertIn("brew_succeeded(outcome)", source)
        self.assertNotIn('outcome == "completed":', source)



def v60_payload():
    payload = json.loads(EXAMPLE.read_text())
    payload["cupType"] = "other"
    payload["brewer"] = {"id": "v60-01"}
    return payload


class BrewerTests(unittest.TestCase):
    """选滤杯：杯型帧跟着滤杯走；非 Omni 允许真冲，但必须多一次确认。#11"""

    def _write(self, payload):
        import tempfile
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        path = Path(temp.name) / "recipe.json"
        path.write_text(json.dumps(payload))
        return path

    def _run(self, argv):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
            code = brew.main(argv)
        return code, out.getvalue()

    def test_omni_keeps_omni_cup_frame(self):
        plan = dict(brew.build(json.loads(EXAMPLE.read_text())))
        cup = [packet for label, packet in plan.items() if label.startswith("set_cup")]
        self.assertEqual(cup[0], proto.frame(proto.CMD_SET_CUP,
                                             [proto.float_bits(110.0), proto.float_bits(90.0)]))

    def test_v60_sends_other_cup_frame_matching_capture(self):
        plan = brew.build(v60_payload())
        cup = [packet for label, packet in plan if label.startswith("set_cup")]
        self.assertEqual(cup[0].hex().upper(), proto.CAPTURES["set_cup_200_80"])

    def test_dry_run_shows_brewer_and_experimental_flag(self):
        code, text = self._run(["brew", "--recipe", str(self._write(v60_payload()))])
        self.assertEqual(code, 0)
        self.assertIn("滤杯：V60 01", text)
        self.assertIn("实验性", text)
        code, text = self._run(["brew", "--recipe", str(EXAMPLE)])
        self.assertIn("滤杯：Omni（原装）", text)
        self.assertNotIn("实验性", text)

    def test_experimental_start_needs_explicit_ok_before_bluetooth(self):
        code, text = self._run(["brew", "--recipe", str(self._write(v60_payload())), "--start"])
        self.assertEqual(code, 1)
        self.assertIn("--experimental-ok", text)
        self.assertIn("设置注水半径", text)
        self.assertIn("issues/new", text)
        self.assertNotIn("bleak", sys.modules)

    def test_other_brewer_label_and_run_log(self):
        import tempfile
        payload = json.loads(EXAMPLE.read_text())
        payload["cupType"] = "other"
        payload["brewer"] = {"id": "other", "name": "Kalita Wave 155"}

        class FakeSession:
            info = {}
            initial_mode = None
        with tempfile.TemporaryDirectory() as temp:
            os.environ["XBLOOM_RUNS_DIR"] = temp
            self.addCleanup(os.environ.pop, "XBLOOM_RUNS_DIR", None)
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                brew.write_run_log(payload, "completed", 4, 160.0, FakeSession())
            record = json.loads(next(Path(temp).glob("*.json")).read_text())
        self.assertEqual(record["brewer"], "其他滤杯：Kalita Wave 155")
        self.assertIn("issues/new", out.getvalue())



def fake_frame(code, status=0xC1, payload=b""):
    """造一条机器通知帧：58 02 07 [code][len][status][payload][crc 占位]。"""
    length = 12 + len(payload)
    return (bytes([0x58, 0x02, 0x07]) + struct.pack("<H", code) + struct.pack("<I", length)
            + bytes([status]) + payload + b"\x00\x00")


class TimelineTests(unittest.TestCase):
    """冲煮通知时间线：WAIT 和"完成"信号都靠它事后对时间。#13 #6"""

    def _timeline(self):
        clock = {"now": 100.0}
        timeline = brew.Timeline(clock=lambda: clock["now"])
        timeline.begin()
        return timeline, clock

    def test_nothing_recorded_before_brew_starts(self):
        timeline = brew.Timeline()
        timeline.add(fake_frame(40510), 40510)
        self.assertEqual(timeline.entries, [])

    def test_unknown_codes_are_all_kept_with_raw_bytes_and_time(self):
        timeline, clock = self._timeline()
        for step, code in enumerate((49991, 49991, 49992, 40555)):
            clock["now"] = 100.0 + 118.0 + step
            frame = fake_frame(code)
            timeline.add(frame, code, "update")
        self.assertEqual([e["code"] for e in timeline.entries], [49991, 49991, 49992, 40555])
        self.assertEqual(timeline.entries[0]["t"], 118.0)
        self.assertEqual(timeline.entries[0]["hex"], fake_frame(49991).hex().upper())
        self.assertEqual(timeline.summary(), {49991: 2, 49992: 1, 40555: 1})

    def test_normal_flow_codes_are_not_flagged_unknown(self):
        timeline, clock = self._timeline()
        for code in (40502, 40510, 40511, 40512, 40513, 8023):
            timeline.add(fake_frame(code), code)
        self.assertEqual(timeline.summary(), {})

    def test_telemetry_is_thinned_to_one_per_second(self):
        timeline, clock = self._timeline()
        for tick in range(100):                      # 10 秒，每 0.1 秒一条
            clock["now"] = 100.0 + tick * 0.1
            timeline.add(fake_frame(20501, payload=struct.pack("<f", 12.5)), 20501)
        self.assertLessEqual(len(timeline.entries), 11)
        self.assertGreaterEqual(len(timeline.entries), 9)
        self.assertEqual(timeline.entries[0]["value"], 12.5)
        self.assertEqual(timeline.summary(), {})     # 遥测不算"没见过"

    def test_telemetry_does_not_hide_other_events(self):
        timeline, clock = self._timeline()
        clock["now"] = 100.0
        timeline.add(fake_frame(20501, payload=struct.pack("<f", 1.0)), 20501)
        clock["now"] = 100.05
        timeline.add(fake_frame(49991), 49991)       # 紧跟在遥测后面，不能被限速吞掉
        self.assertEqual([e["code"] for e in timeline.entries], [20501, 49991])

    def test_hard_cap_counts_dropped(self):
        timeline, clock = self._timeline()
        for index in range(brew.TIMELINE_LIMIT + 5):
            timeline.add(fake_frame(49991), 49991)
        self.assertEqual(len(timeline.entries), brew.TIMELINE_LIMIT)
        self.assertEqual(timeline.dropped, 5)

    def test_session_records_before_parsing(self):
        """哪怕后面的解析把帧当成"不认识"，时间线里也要有。"""
        session = brew.Session()
        session.timeline.begin()
        session.on_notify(None, bytearray(fake_frame(40517)))
        session.on_notify(None, bytearray(b"\x58\x02\x07"))        # 残帧：不能崩
        self.assertEqual([e["code"] for e in session.timeline.entries], [40517])

    def test_run_log_contains_timeline_and_stays_valid_json(self):
        import tempfile

        class FakeSession:
            info = {}
            initial_mode = None
            timeline = brew.Timeline(clock=iter([0.0, 5.0, 118.0, 118.5]).__next__)

        session = FakeSession()
        session.timeline.begin()
        session.timeline.add(fake_frame(40510), 40510)
        session.timeline.add(fake_frame(49991), 49991, "update")
        with tempfile.TemporaryDirectory() as temp:
            os.environ["XBLOOM_RUNS_DIR"] = temp
            self.addCleanup(os.environ.pop, "XBLOOM_RUNS_DIR", None)
            with contextlib.redirect_stdout(io.StringIO()):
                brew.write_run_log(json.loads(EXAMPLE.read_text()), "completed_no_signal",
                                   4, 208.5, session)
            text = next(Path(temp).glob("*.json")).read_text()
        record = json.loads(text)
        self.assertEqual([e["code"] for e in record["timeline"]], [40510, 49991])
        self.assertEqual(record["timeline"][1]["t"], 118.0)
        self.assertEqual(record["timeline_unknown_codes"], {"49991": 1})
        self.assertEqual(text.count('"hex"'), 2)
        self.assertTrue(all("hex" in line for line in text.splitlines() if '"t":' in line),
                        "时间线每条应在同一行")

    def test_run_log_without_timeline_is_unchanged(self):
        """老路径（没有时间线）的记录字段不变。"""
        class FakeSession:
            info = {}
            initial_mode = None
        import tempfile
        with tempfile.TemporaryDirectory() as temp:
            os.environ["XBLOOM_RUNS_DIR"] = temp
            self.addCleanup(os.environ.pop, "XBLOOM_RUNS_DIR", None)
            with contextlib.redirect_stdout(io.StringIO()):
                brew.write_run_log(json.loads(EXAMPLE.read_text()), "completed", 4, 1.0, FakeSession())
            record = json.loads(next(Path(temp).glob("*.json")).read_text())
        self.assertNotIn("timeline", record)

    def test_say_flushes_immediately(self):
        """经过 | tee 这类管道时也要实时显示（2026-11-09 冲煮时输出被缓冲，看不到进度）。"""
        class Probe(io.StringIO):
            flushes = 0

            def flush(self):
                Probe.flushes += 1
        probe = Probe()
        with contextlib.redirect_stdout(probe):
            brew.say("hello")
        self.assertGreaterEqual(Probe.flushes, 1)


if __name__ == "__main__":
    unittest.main()


class PersonalRecipeTests(unittest.TestCase):
    """用户配方只留在本机：不能被 git 跟踪，否则升级（git pull）会和用户改动冲突。#7"""

    def test_personal_recipes_are_git_ignored(self):
        import shutil
        import subprocess
        if shutil.which("git") is None or not (ROOT / ".git").exists():
            self.skipTest("不在 git 仓库里（打包场景）")
        for name in ("recipes/current.json", "recipes/my-kenya.json"):
            result = subprocess.run(["git", "check-ignore", "-q", name], cwd=ROOT)
            self.assertEqual(result.returncode, 0, f"{name} 应被 .gitignore 忽略")
        tracked = subprocess.run(["git", "ls-files", "recipes"], cwd=ROOT,
                                 capture_output=True, text=True).stdout.split()
        self.assertEqual(tracked, ["recipes/README.md"])


class ListenTests(unittest.TestCase):
    """listen 监听模式：被动记录机器通知，测绘"什么情况发什么码"。#15"""

    def _session(self, entries):
        import types
        clock = {"now": 0.0}
        timeline = brew.Timeline(clock=lambda: clock["now"])
        timeline.begin()
        for at, code in entries:
            clock["now"] = at
            timeline.add(fake_frame(code), code, "update")
        return types.SimpleNamespace(info={"serial": "T"}, timeline=timeline)

    def _run_dir(self):
        import tempfile
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        os.environ["XBLOOM_RUNS_DIR"] = temp.name
        self.addCleanup(os.environ.pop, "XBLOOM_RUNS_DIR", None)
        return Path(temp.name)

    def test_listen_log_written_with_timeline_and_unknowns(self):
        folder = self._run_dir()
        session = self._session([(3.0, 49991), (9.0, 8009)])
        with contextlib.redirect_stdout(io.StringIO()):
            brew.write_listen_log(session, 61.2, note="步骤6 睡眠")
        files = list(folder.glob("*-listen.json"))
        self.assertEqual(len(files), 1)
        record = json.loads(files[0].read_text())
        self.assertEqual(record["kind"], "listen")
        self.assertEqual(record["duration_s"], 61.2)
        self.assertEqual(record["note"], "步骤6 睡眠")
        self.assertEqual([e["code"] for e in record["timeline"]], [49991, 8009])
        self.assertEqual(record["timeline_unknown_codes"], {"49991": 1})
        self.assertEqual(record["machine"], {"serial": "T"})

    def test_listen_log_written_even_when_silent(self):
        """机器一条没发也要写文件："沉默"是排查结论，不能和"没记"混淆。"""
        folder = self._run_dir()
        session = self._session([])
        with contextlib.redirect_stdout(io.StringIO()):
            brew.write_listen_log(session, 30.0)
        record = json.loads(next(folder.glob("*-listen.json")).read_text())
        self.assertEqual(record["timeline"], [])
        self.assertEqual(record["timeline_unknown_codes"], {})

    def test_listen_help_lists_seconds_and_note(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), self.assertRaises(SystemExit) as hit:
            brew.main(["listen", "--help"])
        self.assertEqual(hit.exception.code, 0)
        for flag in ("--seconds", "--note", "--verbose"):
            self.assertIn(flag, out.getvalue())


class MappedCodesTests(unittest.TestCase):
    """2026-11-09 真机测绘回来的码，不能再被标"不认识"。#17"""

    MAPPED = (9010, 9011, 40515, 40529, 40516, 40517, 40522, 50029, 50036, 65534,
              8100, 8022, 8017, 8102, 8104, 8001, 8004, 8002, 11511,
              40505, 40526, 40506, 40507, 9000, 9002, 9004, 9007, 9008, 8105, 8106)

    def test_mapped_codes_not_flagged_unknown(self):
        clock = {"now": 0.0}
        timeline = brew.Timeline(clock=lambda: clock["now"])
        timeline.begin()
        for i, code in enumerate(self.MAPPED):
            clock["now"] = float(i)
            timeline.add(fake_frame(code), code)
        self.assertEqual(timeline.summary(), {})

    def test_mapped_codes_have_names(self):
        for code in (9010, 9011, 40515, 40529, 40516, 40517):
            self.assertIn(code, brew.CODE_NAMES)

    def test_brew_wait_with_40529_does_not_warn_unknown(self):
        """实测 40515 → 40529 → 40516 长 WAIT 序列：不能在冲煮中误报"我不认识的消息"。#25"""
        import asyncio
        import tempfile
        import types
        from unittest.mock import AsyncMock, patch

        payload = json.loads(EXAMPLE.read_text())

        class FakeClient:
            async def write_gatt_char(self, *_a, **_kw):
                return None

            async def disconnect(self):
                return None

        class FakeSession:
            info = {"serial": "TEST", "firmware": "V12.0D.400", "mode": "Pro"}
            initial_mode = "Pro"
            timeline = brew.Timeline()

            def __init__(self):
                self.events = asyncio.Queue()
                for code in (40510, 40510, 40510, 40515, 40529, 40516, 40510, 40511):
                    self.events.put_nowait({"code": code})

            async def wait_for(self, code, timeout=3, allow_refusal=False):
                if code == brew.EVENT_DONE:
                    return None
                return {"code": code, "status": "ack"}

        session = FakeSession()
        with tempfile.TemporaryDirectory() as temp:
            os.environ["XBLOOM_RUNS_DIR"] = temp
            self.addCleanup(os.environ.pop, "XBLOOM_RUNS_DIR", None)
            args = types.SimpleNamespace(
                recipe=str(EXAMPLE), load=False, start=True, timeout=10.0,
                note=None, verbose=False, experimental_ok=False, force=True,
                address=None, name=None, scan_timeout=1.0,
            )
            out = io.StringIO()
            with patch.object(brew, "require_linked",
                              AsyncMock(return_value=(FakeClient(), session))), \
                 patch.object(brew, "FRAME_GAP", 0.0), \
                 patch.object(brew, "SETTLE_AFTER_SESSION", 0.0), \
                 patch("asyncio.sleep", AsyncMock(return_value=None)), \
                 contextlib.redirect_stdout(out):
                code = asyncio.run(brew.run_brew(args))
            record = json.loads(next(Path(temp).glob("*.json")).read_text())
        narration = out.getvalue()
        self.assertEqual(code, 0)
        self.assertIn("WAIT", narration)
        self.assertIn("恢复出水", narration)
        self.assertNotIn("不认识的消息", narration)
        self.assertEqual(record.get("timeline_unknown_codes", {}), {})


class IcedBrewCliTests(unittest.TestCase):
    """急冷冰手冲：干跑、体检清单、冲完话术与出杯记录均识别 iceGrams，不再说"烫"。#23"""

    def _iced_payload(self):
        return {
            "cupType": "xdripper",
            "doseGrams": 15,
            "iceGrams": 75,
            "recipe": {
                "grinderSize": 48,
                "rpm": 110,
                "grandWater": 150,
                "pours": [
                    {"volume": 45, "temperature": 95, "flowRate": 3.0, "pattern": 2,
                     "pausing": 20, "vibBefore": False, "vibAfter": True},
                    {"volume": 55, "temperature": 94, "flowRate": 3.5, "pattern": 2,
                     "pausing": 10, "vibBefore": False, "vibAfter": False},
                    {"volume": 50, "temperature": 94, "flowRate": 3.5, "pattern": 1,
                     "pausing": 0, "vibBefore": False, "vibAfter": False},
                ],
            },
        }

    def test_dry_run_displays_hot_water_plus_ice_and_combined_weight(self):
        import tempfile
        payload = self._iced_payload()
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "iced.json"
            path.write_text(json.dumps(payload))
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                code = brew.main(["brew", "--recipe", str(path)])
        text = out.getvalue()
        self.assertEqual(code, 0)
        self.assertIn("150 毫升热水 + 杯里预放 75 克冰", text)
        self.assertIn("预计杯里冰水合计约 220 克", text)
        self.assertNotIn("231", text)

    def test_checklist_includes_ice_for_iced_and_keeps_plain_for_hot(self):
        iced_text = brew.format_checklist(self._iced_payload())
        self.assertIn("75 克冰块", iced_text)
        self.assertIn("350 毫升", iced_text)
        hot_text = brew.format_checklist(json.loads(EXAMPLE.read_text()))
        self.assertNotIn("冰块", hot_text)

    def test_run_log_includes_ice_weight_only_for_iced(self):
        import tempfile

        class FakeSession:
            info = {"serial": "TESTSERIAL", "firmware": "V0", "mode": "Pro"}
            initial_mode = "Pro"

        with tempfile.TemporaryDirectory() as temp:
            os.environ["XBLOOM_RUNS_DIR"] = temp
            self.addCleanup(os.environ.pop, "XBLOOM_RUNS_DIR", None)
            with contextlib.redirect_stdout(io.StringIO()):
                brew.write_run_log(self._iced_payload(), "completed", 3, 130.0, FakeSession())
            iced_record = json.loads(next(Path(temp).glob("*.json")).read_text())
        self.assertEqual(iced_record["expected_cup_g"], 220)
        self.assertEqual(iced_record["ice_grams"], 75)

    def test_completed_iced_brew_narration_never_says_hot(self):
        import asyncio
        import tempfile
        import types
        from unittest.mock import AsyncMock, patch

        payload = self._iced_payload()

        class FakeClient:
            async def write_gatt_char(self, *_a, **_kw):
                return None

            async def disconnect(self):
                return None

        class FakeSession:
            info = {"serial": "TEST", "firmware": "V12", "mode": "Pro"}
            initial_mode = "Pro"
            timeline = brew.Timeline()

            def __init__(self):
                self.events = asyncio.Queue()
                for code in (40510, 40510, 40510, 40512):
                    self.events.put_nowait({"code": code})

            async def wait_for(self, code, timeout=3, allow_refusal=False):
                return {"code": code, "status": "ack"}

        with tempfile.TemporaryDirectory() as temp:
            os.environ["XBLOOM_RUNS_DIR"] = temp
            self.addCleanup(os.environ.pop, "XBLOOM_RUNS_DIR", None)
            path = Path(temp) / "iced.json"
            path.write_text(json.dumps(payload))
            args = types.SimpleNamespace(
                recipe=str(path), load=False, start=True, timeout=10.0,
                note=None, verbose=False, experimental_ok=False, force=True,
                address=None, name=None, scan_timeout=1.0,
            )
            out = io.StringIO()
            with patch.object(brew, "require_linked",
                              AsyncMock(return_value=(FakeClient(), FakeSession()))), \
                 patch.object(brew, "FRAME_GAP", 0.0), \
                 patch.object(brew, "SETTLE_AFTER_SESSION", 0.0), \
                 patch("asyncio.sleep", AsyncMock(return_value=None)), \
                 contextlib.redirect_stdout(out):
                code = asyncio.run(brew.run_brew(args))
        narration = out.getvalue()
        self.assertEqual(code, 0)
        self.assertIn("220 克", narration)
        self.assertIn("冰镇锁住了香气", narration)
        self.assertNotIn("先别急着喝，烫", narration)

    def test_three_pour_completed_no_signal_says_three_not_four(self):
        """3 段配方走 40511（无 40512）时，动态播报"3 段都注完了"，不再硬编码说"四段"。"""
        import asyncio
        import tempfile
        import types
        from unittest.mock import AsyncMock, patch

        payload = self._iced_payload()

        class FakeClient:
            async def write_gatt_char(self, *_a, **_kw):
                return None

            async def disconnect(self):
                return None

        class FakeSession:
            info = {"serial": "TEST", "firmware": "V12.0D.400", "mode": "Pro"}
            initial_mode = "Pro"
            timeline = brew.Timeline()

            def __init__(self):
                self.events = asyncio.Queue()
                for code in (40510, 40510, 40510, 40511):
                    self.events.put_nowait({"code": code})

            async def wait_for(self, code, timeout=3, allow_refusal=False):
                if code == brew.EVENT_DONE:
                    return None
                return {"code": code, "status": "ack"}

        with tempfile.TemporaryDirectory() as temp:
            os.environ["XBLOOM_RUNS_DIR"] = temp
            self.addCleanup(os.environ.pop, "XBLOOM_RUNS_DIR", None)
            path = Path(temp) / "iced.json"
            path.write_text(json.dumps(payload))
            args = types.SimpleNamespace(
                recipe=str(path), load=False, start=True, timeout=10.0,
                note=None, verbose=False, experimental_ok=False, force=True,
                address=None, name=None, scan_timeout=1.0,
            )
            out = io.StringIO()
            with patch.object(brew, "require_linked",
                              AsyncMock(return_value=(FakeClient(), FakeSession()))), \
                 patch.object(brew, "FRAME_GAP", 0.0), \
                 patch.object(brew, "SETTLE_AFTER_SESSION", 0.0), \
                 patch("asyncio.sleep", AsyncMock(return_value=None)), \
                 contextlib.redirect_stdout(out):
                code = asyncio.run(brew.run_brew(args))
        narration = out.getvalue()
        self.assertEqual(code, 0)
        self.assertIn("3 段都注完了", narration)
        self.assertNotIn("四段都注完了", narration)

    def test_save_slots_preview_warns_about_ice_and_preview_error_stays_offline(self):
        import tempfile
        import recipe_preview
        payload = self._iced_payload()
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "iced.json"
            path.write_text(json.dumps(payload))
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                code = brew.main(["save-slots", "--recipe", str(path)])
        self.assertEqual(code, 0)
        self.assertIn("预设里不存冰量提示", out.getvalue())
        self.assertIn("75 克冰块", out.getvalue())

        msg = brew.human_failure(recipe_preview.PreviewError("热水量与预放冰重合计不能超过 500"))
        self.assertIn("这份配方有一项参数不对", msg)
        self.assertNotIn("机器屏幕", msg)


class DrawdownScaleTests(unittest.TestCase):
    """停泵（40511）后继续监听实时秤读数（20501）直到余水滴完，并播报实测杯重。#27"""

    def test_session_unpacks_live_scale_and_volume_values(self):
        import asyncio
        session = brew.Session()
        session.timeline.begin()
        session.on_notify(None, bytearray(fake_frame(20501, payload=struct.pack("<f", 151.9))))
        session.on_notify(None, bytearray(fake_frame(40523, payload=struct.pack("<f", 240000.0))))
        ev1 = asyncio.run(session.events.get())
        ev2 = asyncio.run(session.events.get())
        self.assertEqual(ev1["value"], 151.9)
        self.assertEqual(ev2["value"], 240000.0)
        self.assertEqual(session.last_scale_g, 151.9)
        self.assertEqual(session.last_water_ul, 240000.0)

    def test_brew_waits_past_8s_until_scale_plateaus_and_logs_measured_weight(self):
        """复现真机场景：138s 停泵时秤重 138.3g，之后滴滤 34 秒到 196.5g 稳重才收尾。"""
        import asyncio
        import tempfile
        import types
        from unittest.mock import AsyncMock, patch

        # 时间轴：(t, event_dict)，模拟从第 1 段注水到 40511 停泵，再持续滴滤 34 秒稳重
        scripted = [
            (28.5, {"code": 40510}),
            (58.0, {"code": 40510}),
            (87.0, {"code": 40510}),
            (114.0, {"code": 40510}),
            (138.0, {"code": 20501, "value": 138.3}),
            (138.1, {"code": 40511}),
            # 停泵后前 18 秒快速下水（远超旧逻辑的 8 秒断连点 146s / ~152g）
            (142.0, {"code": 20501, "value": 146.7}),
            (146.0, {"code": 20501, "value": 152.4}),
            (152.0, {"code": 20501, "value": 168.0}),
            (158.0, {"code": 20501, "value": 183.5}),
            (163.0, {"code": 20501, "value": 193.2}),
            (165.0, {"code": 20501, "value": 196.4}),
            (166.0, {"code": 20501, "value": 196.4}),
            # 166.0s -> 172.5s 连续 6.5 秒波动 <= 0.2g，判定滴干稳重
            (168.0, {"code": 20501, "value": 196.5}),
            (170.0, {"code": 20501, "value": 196.4}),
            (172.5, {"code": 20501, "value": 196.5}),
        ]
        clock = {"now": 0.0}

        class TimedQueue:
            def __init__(self, items):
                self._items = list(items)

            async def get(self):
                t, ev = self._items.pop(0)
                clock["now"] = t
                return ev

        class FakeClient:
            async def write_gatt_char(self, *_a, **_kw):
                return None

            async def disconnect(self):
                return None

        class FakeSession:
            info = {"serial": "J15TEST", "firmware": "V12.0D.400", "mode": "Pro"}
            initial_mode = "Pro"
            last_scale_g = None
            timeline = brew.Timeline(clock=lambda: clock["now"])

            def __init__(self):
                self.events = TimedQueue(scripted)

            async def wait_for(self, code, timeout=3, allow_refusal=False):
                return {"code": code, "status": "ack"}

        with tempfile.TemporaryDirectory() as temp:
            os.environ["XBLOOM_RUNS_DIR"] = temp
            self.addCleanup(os.environ.pop, "XBLOOM_RUNS_DIR", None)
            args = types.SimpleNamespace(
                recipe=str(EXAMPLE), load=False, start=True, timeout=300.0,
                note=None, verbose=False, experimental_ok=False, force=True,
                address=None, name=None, scan_timeout=1.0,
            )
            out = io.StringIO()
            with patch.object(brew, "require_linked",
                              AsyncMock(return_value=(FakeClient(), FakeSession()))), \
                 patch.object(brew, "BREW_CLOCK", lambda: clock["now"]), \
                 patch.object(brew, "FRAME_GAP", 0.0), \
                 patch.object(brew, "SETTLE_AFTER_SESSION", 0.0), \
                 patch("asyncio.sleep", AsyncMock(return_value=None)), \
                 contextlib.redirect_stdout(out):
                code = asyncio.run(brew.run_brew(args))
            record = json.loads(next(Path(temp).glob("*.json")).read_text())

        narration = out.getvalue()
        self.assertEqual(code, 0)
        self.assertIn("停泵时秤读数 138.3 克", narration)
        self.assertIn("滴滤完成，秤读数稳定在 196.5 克", narration)
        self.assertIn("机器秤实测读数 196.5 克", narration)
        self.assertIn("注水+滴滤萃取 2 分 24 秒", narration)
        for jargon in ("40511", "40512", "20501", "BLE", "MTU"):
            self.assertNotIn(jargon, narration)
        self.assertEqual(record["pump_stop_scale_g"], 138.3)
        self.assertEqual(record["final_scale_g"], 196.5)
        self.assertEqual(record["drawdown_state"], "settled")
        self.assertEqual(record["drawdown_s"], 34.4)
        self.assertEqual(record["extraction_s"], 144.0)
        self.assertEqual(record["duration_s"], 172.5)

    def test_cup_removed_mid_drawdown_preserves_pre_lift_weight(self):
        """用户不等滴完就端走下壶：连续骤降帧确认端杯并立刻收尾，保留端走前的实测液重。"""
        import asyncio
        import types

        clock = {"now": 100.0}
        items = [
            (101.0, {"code": 20501, "value": 152.0}),
            (102.0, {"code": 20501, "value": 160.4}),
            (104.0, {"code": 20501, "value": 184.0}),
            (104.9, {"code": 20501, "value": 184.2}),
            (105.0, {"code": 20501, "value": 184.2}),
            (105.2, {"code": 20501, "value": 176.0}),   # 抬壶过渡帧（尚未跌满 15g，不应污染峰值）
            (105.4, {"code": 20501, "value": -212.0}),  # 端走玻璃分享壶（第 1 帧）
            (105.5, {"code": 20501, "value": -212.0}),  # 第 2 帧
            (105.6, {"code": 20501, "value": -212.0}),  # 第 3 帧确认
        ]

        class TimedQueue:
            async def get(self):
                t, ev = items.pop(0)
                clock["now"] = t
                return ev

        session = types.SimpleNamespace(events=TimedQueue())
        info = asyncio.run(brew.await_drawdown(
            session, 138.0, clock=lambda: clock["now"]
        ))
        self.assertEqual(info["drawdown_state"], "cup_removed")
        self.assertEqual(info["final_scale_g"], 184.2)
        self.assertEqual(info["pump_stop_scale_g"], 138.0)

    def test_single_frame_positive_and_negative_glitches_do_not_false_trigger_cup_removed(self):
        """真机偶发单帧正向尖峰（如 26.9→138.7→30.5）或单帧负跳变，不能误判端杯或写入假峰值。"""
        import asyncio
        import types

        clock = {"now": 50.0}
        items = [
            (51.0, {"code": 20501, "value": 150.4}),
            (51.1, {"code": 20501, "value": 248.7}),   # 单帧正向毛刺（+98g）
            (51.2, {"code": 20501, "value": 150.8}),   # 立即回落正常曲线
            (53.0, {"code": 20501, "value": 188.0}),
            (54.0, {"code": 20501, "value": 195.2}),
            (54.1, {"code": 20501, "value": 0.0}),     # 单帧负毛刺（仅 1 帧 < 3 帧确认阈值）
            (55.0, {"code": 20501, "value": 195.3}),
            (57.0, {"code": 20501, "value": 195.4}),
            (59.0, {"code": 20501, "value": 195.3}),
            (61.5, {"code": 20501, "value": 195.4}),
        ]

        class TimedQueue:
            async def get(self):
                t, ev = items.pop(0)
                clock["now"] = t
                return ev

        session = types.SimpleNamespace(events=TimedQueue())
        info = asyncio.run(brew.await_drawdown(
            session, 148.0, clock=lambda: clock["now"]
        ))
        self.assertEqual(info["drawdown_state"], "settled")
        self.assertEqual(info["final_scale_g"], 195.4)

    def test_truncated_or_nan_telemetry_frames_are_ignored_safely(self):
        """短于 16B 的截断遥测帧或 NaN/Inf 浮点帧必须丢弃载荷，不能把 CRC 解成乱值或污染 JSON。"""
        # 14B 短帧（只有 2B 载荷 + 2B CRC = 14B，不足 16B）
        short_packet = bytes([0x58, 0x02, 0x07]) + struct.pack("<H", 20501) + struct.pack("<I", 14) + b"\xC1\x00\x00\xFF\x7F"
        self.assertIsNone(brew.unpack_telemetry_value(short_packet))
        # NaN 与 +Inf 帧
        nan_packet = fake_frame(20501, payload=struct.pack("<f", float("nan")))
        inf_packet = fake_frame(20501, payload=struct.pack("<f", float("inf")))
        self.assertIsNone(brew.unpack_telemetry_value(nan_packet))
        self.assertIsNone(brew.unpack_telemetry_value(inf_packet))

        session = brew.Session()
        session.timeline.begin()
        session.on_notify(None, bytearray(nan_packet))
        session.on_notify(None, bytearray(inf_packet))
        self.assertIsNone(session.last_scale_g)
        self.assertNotIn("value", session.timeline.entries[0])

    def test_zero_scale_reading_warns_vessel_not_on_scale_instead_of_claiming_normal(self):
        """悬空/外置秤导致 20501 全程为 0.0g 时，不能胡说'0.0 克属正常范围'。"""
        import asyncio
        import tempfile
        import types
        from unittest.mock import AsyncMock, patch

        scripted = [
            (10.0, {"code": 40510}),
            (20.0, {"code": 40510}),
            (30.0, {"code": 40510}),
            (40.0, {"code": 40510}),
            (50.0, {"code": 20501, "value": 0.0}),
            (50.1, {"code": 40511}),
            (53.0, {"code": 20501, "value": 0.0}),
            (57.0, {"code": 20501, "value": 0.0}),
        ]
        clock = {"now": 0.0}

        class TimedQueue:
            async def get(self):
                t, ev = scripted.pop(0)
                clock["now"] = t
                return ev

        class FakeClient:
            async def write_gatt_char(self, *_a, **_kw):
                return None

            async def disconnect(self):
                return None

        class FakeSession:
            info = {"serial": "J15TEST", "firmware": "V12.0D.400", "mode": "Pro"}
            initial_mode = "Pro"
            last_scale_g = None
            timeline = brew.Timeline(clock=lambda: clock["now"])

            def __init__(self):
                self.events = TimedQueue()

            async def wait_for(self, code, timeout=3, allow_refusal=False):
                return {"code": code, "status": "ack"}

        with tempfile.TemporaryDirectory() as temp:
            os.environ["XBLOOM_RUNS_DIR"] = temp
            self.addCleanup(os.environ.pop, "XBLOOM_RUNS_DIR", None)
            args = types.SimpleNamespace(
                recipe=str(EXAMPLE), load=False, start=True, timeout=300.0,
                note=None, verbose=False, experimental_ok=False, force=True,
                address=None, name=None, scan_timeout=1.0,
            )
            out = io.StringIO()
            with patch.object(brew, "require_linked",
                              AsyncMock(return_value=(FakeClient(), FakeSession()))), \
                 patch.object(brew, "BREW_CLOCK", lambda: clock["now"]), \
                 patch.object(brew, "FRAME_GAP", 0.0), \
                 patch.object(brew, "SETTLE_AFTER_SESSION", 0.0), \
                 patch("asyncio.sleep", AsyncMock(return_value=None)), \
                 contextlib.redirect_stdout(out):
                code = asyncio.run(brew.run_brew(args))
        narration = out.getvalue()
        self.assertEqual(code, 0)
        self.assertIn("未压在内置秤上", narration)
        self.assertNotIn("属正常范围", narration)

    def test_40512_after_scale_stabilizes_finishes_immediately_without_extra_lag(self):
        """复现 2026-12-14 真机突破（#6 #29）：停泵 61.4s 后秤稳在 197.2g、固件发 40512 时立即按 settled 收尾。"""
        import asyncio
        import types

        clock = {"now": 137.0}
        items = [
            (138.2, {"code": 20501, "value": 137.2}),
            (160.6, {"code": 20501, "value": 169.2}),
            (185.2, {"code": 20501, "value": 193.2}),
            (194.8, {"code": 20501, "value": 196.9}),
            (195.8, {"code": 20501, "value": 197.2}),
            (196.9, {"code": 20501, "value": 197.2}),
            (198.0, {"code": 20501, "value": 197.2}),
            (198.4, {"code": 40512}),
            # 若未即时退出才会读到下面这帧 202.2s
            (202.2, {"code": 20501, "value": 197.2}),
        ]

        class TimedQueue:
            async def get(self):
                t, ev = items.pop(0)
                clock["now"] = t
                return ev

        session = types.SimpleNamespace(events=TimedQueue())
        info = asyncio.run(brew.await_drawdown(
            session, 133.3, clock=lambda: clock["now"]
        ))
        self.assertTrue(info["saw_done"])
        self.assertEqual(info["drawdown_state"], "settled")
        self.assertEqual(info["final_scale_g"], 197.2)
        self.assertEqual(info["drawdown_s"], 61.4)

    def test_early_40512_while_still_dripping_keeps_waiting_for_scale_plateau(self):
        """若某固件在停泵后 1.5s 水仍在快滴时提前发 40512，应记下 saw_done 并继续等到真滴完稳重。"""
        import asyncio
        import types

        clock = {"now": 100.0}
        items = [
            (101.0, {"code": 20501, "value": 141.0}),
            (101.5, {"code": 40512}),                   # 仍在快速增加，不能提前截断
            (105.0, {"code": 20501, "value": 175.0}),
            (110.0, {"code": 20501, "value": 196.0}),
            (111.0, {"code": 20501, "value": 196.0}),
            (113.0, {"code": 20501, "value": 196.1}),
            (115.0, {"code": 20501, "value": 196.0}),
            (117.2, {"code": 20501, "value": 196.0}),
        ]

        class TimedQueue:
            async def get(self):
                t, ev = items.pop(0)
                clock["now"] = t
                return ev

        session = types.SimpleNamespace(events=TimedQueue())
        info = asyncio.run(brew.await_drawdown(
            session, 138.0, clock=lambda: clock["now"]
        ))
        self.assertTrue(info["saw_done"])
        self.assertEqual(info["drawdown_state"], "settled")
        self.assertEqual(info["final_scale_g"], 196.0)
        self.assertEqual(info["drawdown_s"], 17.2)

    def test_mid_brew_no_water_stays_connected_guides_right_button_and_completes_after_resume(self):
        """复现 2026-12-15 真机缺水续冲（#31）：中途 40522 不断连，提示挂起页点右侧按钮，续冲后正常完杯。"""
        import asyncio
        import tempfile
        import types
        from unittest.mock import AsyncMock, patch

        scripted = [
            (28.0, {"code": 40510}),
            (58.0, {"code": 40510}),
            (93.0, {"code": 40510}),
            (125.6, {"code": 40523, "value": 127875.0}),
            (125.7, {"code": 20501, "value": 92.0}),
            (125.8, {"code": 40515}),
            (126.1, {"code": 40522}),                    # 缺水暂停
            # 用户补水并在挂起任务页点右侧按钮恢复出水
            (195.0, {"code": 9011}),
            (195.1, {"code": 40516}),
            (215.0, {"code": 40510}),                    # 第 4 段继续走完
            (236.0, {"code": 40523, "value": 240000.0}),
            (236.1, {"code": 20501, "value": 196.7}),
            (236.2, {"code": 40511}),
            (280.0, {"code": 20501, "value": 223.0}),
            (281.5, {"code": 20501, "value": 223.0}),
            (282.8, {"code": 20501, "value": 223.0}),
            (283.2, {"code": 40512}),
        ]
        clock = {"now": 0.0}

        class TimedQueue:
            async def get(self):
                t, ev = scripted.pop(0)
                clock["now"] = t
                return ev

        class FakeClient:
            async def write_gatt_char(self, *_a, **_kw):
                return None

            async def disconnect(self):
                return None

        class FakeSession:
            info = {"serial": "J15TEST", "firmware": "V12.0D.400", "mode": "Pro"}
            initial_mode = "Pro"
            last_scale_g = None
            timeline = brew.Timeline(clock=lambda: clock["now"])

            def __init__(self):
                self.events = TimedQueue()

            async def wait_for(self, code, timeout=3, allow_refusal=False):
                return {"code": code, "status": "ack"}

        with tempfile.TemporaryDirectory() as temp:
            os.environ["XBLOOM_RUNS_DIR"] = temp
            self.addCleanup(os.environ.pop, "XBLOOM_RUNS_DIR", None)
            args = types.SimpleNamespace(
                recipe=str(EXAMPLE), load=False, start=True, timeout=200.0,
                note=None, verbose=False, experimental_ok=False, force=True,
                address=None, name=None, scan_timeout=1.0,
            )
            out = io.StringIO()
            with patch.object(brew, "require_linked",
                              AsyncMock(return_value=(FakeClient(), FakeSession()))), \
                 patch.object(brew, "BREW_CLOCK", lambda: clock["now"]), \
                 patch.object(brew, "FRAME_GAP", 0.0), \
                 patch.object(brew, "SETTLE_AFTER_SESSION", 0.0), \
                 patch("asyncio.sleep", AsyncMock(return_value=None)), \
                 contextlib.redirect_stdout(out):
                code = asyncio.run(brew.run_brew(args))
            record = json.loads(next(Path(temp).glob("*.json")).read_text())

        narration = out.getvalue()
        self.assertEqual(code, 0)
        self.assertIn("已出水 127.9 毫升", narration)
        self.assertIn("右侧按钮", narration)
        self.assertIn("别重发配方", narration)
        self.assertEqual(record["outcome"], "completed")
        self.assertEqual(record["final_scale_g"], 223.0)

    def test_mid_brew_no_water_without_resume_records_no_water_on_timeout(self):
        """缺水后若用户一直未补水恢复，超时后仍记录 outcome=no_water 并返回非 0。"""
        import asyncio
        import tempfile
        import types
        from unittest.mock import AsyncMock, patch

        class FakeClient:
            async def write_gatt_char(self, *_a, **_kw):
                return None

            async def disconnect(self):
                return None

        class FakeSession:
            info = {"serial": "J15TEST", "firmware": "V12.0D.400", "mode": "Pro"}
            initial_mode = "Pro"
            last_scale_g = None
            timeline = brew.Timeline()

            def __init__(self):
                self.events = asyncio.Queue()
                self.events.put_nowait({"code": 40510})
                self.events.put_nowait({"code": 40522})

            async def wait_for(self, code, timeout=3, allow_refusal=False):
                return {"code": code, "status": "ack"}

        with tempfile.TemporaryDirectory() as temp:
            os.environ["XBLOOM_RUNS_DIR"] = temp
            self.addCleanup(os.environ.pop, "XBLOOM_RUNS_DIR", None)
            args = types.SimpleNamespace(
                recipe=str(EXAMPLE), load=False, start=True, timeout=0.03,
                note=None, verbose=False, experimental_ok=False, force=True,
                address=None, name=None, scan_timeout=1.0,
            )
            out = io.StringIO()
            with patch.object(brew, "require_linked",
                              AsyncMock(return_value=(FakeClient(), FakeSession()))), \
                 patch.object(brew, "NO_WATER_RESUME_GRACE", 0.02), \
                 patch.object(brew, "FRAME_GAP", 0.0), \
                 patch.object(brew, "SETTLE_AFTER_SESSION", 0.0), \
                 patch("asyncio.sleep", AsyncMock(return_value=None)), \
                 contextlib.redirect_stdout(out):
                code = asyncio.run(brew.run_brew(args))
            record = json.loads(next(Path(temp).glob("*.json")).read_text())

        self.assertEqual(code, 1)
        self.assertEqual(record["outcome"], "no_water")
        self.assertIn("右侧按钮", out.getvalue())

    def test_scale_silence_does_not_hang_when_volume_heartbeats_continue(self):
        """即使 40523 水量帧继续推，只要 20501 秤读数中断满静默阈值就按 telemetry_silent 收尾。"""
        import asyncio
        import types

        clock = {"now": 10.0}
        items = [
            (13.0, {"code": 40523, "value": 240000.0}),
            (18.5, {"code": 40523, "value": 240000.0}),
        ]

        class TimedQueue:
            async def get(self):
                if not items:
                    await asyncio.sleep(0.05)
                t, ev = items.pop(0)
                clock["now"] = t
                return ev

        session = types.SimpleNamespace(events=TimedQueue())
        info = asyncio.run(brew.await_drawdown(
            session, 145.0, clock=lambda: clock["now"]
        ))
        self.assertEqual(info["drawdown_state"], "telemetry_silent")
        self.assertEqual(info["final_scale_g"], 145.0)
