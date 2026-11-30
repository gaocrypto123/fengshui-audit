"""fengshui-audit 回归测试套（v1.1 新增）。

运行：cd 仓库根目录 && python3 -m unittest discover -s tests -v
或：pytest tests/

覆盖：
- 几何原语（Rect / seg_intersect / point_seg_dist）
- demo 场景回归（锁 9/1）
- v1.1 修复项：beams 缺失显式 skip、窗内侧方向推断、
  多实例违规、entry 退化 warning、room_type 显式字段
"""

import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import check  # noqa: E402

ASSETS = ROOT / "assets"


def run_scene(data):
    return check.run_data(data)


class TestGeometry(unittest.TestCase):
    def test_rect_corners_axis_aligned(self):
        r = check.Rect({"cx": 0, "cy": 0, "len": 2, "wid": 1, "heading": 0})
        cs = r.corners()
        self.assertAlmostEqual(min(p[0] for p in cs), -1.0)
        self.assertAlmostEqual(max(p[0] for p in cs), 1.0)
        self.assertAlmostEqual(min(p[1] for p in cs), -0.5)
        self.assertAlmostEqual(max(p[1] for p in cs), 0.5)

    def test_back_edge_opposite_heading(self):
        # heading=0（朝东）→ 床头边在西侧（x=-1）
        r = check.Rect({"cx": 0, "cy": 0, "len": 2, "wid": 1, "heading": 0})
        a, b = r.back_edge()
        self.assertAlmostEqual(a[0], -1.0)
        self.assertAlmostEqual(b[0], -1.0)

    def test_seg_intersect_cross(self):
        self.assertTrue(check.seg_intersect((0, 0), (2, 2), (0, 2), (2, 0)))
        self.assertFalse(check.seg_intersect((0, 0), (1, 0), (0, 1), (1, 1)))

    def test_point_seg_dist_clamped(self):
        self.assertAlmostEqual(check.point_seg_dist((3, 0), (0, 0), (1, 0)), 2.0)
        self.assertAlmostEqual(check.point_seg_dist((0.5, 1), (0, 0), (1, 0)), 1.0)


class TestDemoRegression(unittest.TestCase):
    """demo 9/1 回归锁：阈值或逻辑改动后命中数变化即报警。"""

    def setUp(self):
        self.demo = check.run(str(ASSETS / "demo_scene.json"))
        self.fixed = check.run(str(ASSETS / "demo_scene_fixed.json"))

    def test_demo_hits_10(self):
        # v1.4 新增 FS-LIV-004 明财位受污（demo 对角线恰为厨房），9 → 10
        self.assertEqual(self.demo["summary"]["violations"], 10)
        self.assertEqual(self.demo["summary"]["skipped"], 0)

    def test_fixed_hits_3_and_is_ent001_first(self):
        # v1.4 新增 FS-KIT-005 灶无靠 / FS-LIV-004 财位受污，fixed 1 → 3
        self.assertEqual(self.fixed["summary"]["violations"], 3)
        self.assertEqual(self.fixed["violations"][0]["rule_id"], "FS-ENT-001")
        self.assertEqual(sorted(v["rule_id"] for v in self.fixed["violations"]),
                         ["FS-ENT-001", "FS-KIT-005", "FS-LIV-004"])

    def test_all_rules_accounted(self):
        s = self.demo["summary"]
        total = s["violations"] + s["passed"] + s["skipped"]
        self.assertEqual(total, len(check.RULES))  # v1.4 起为 27 条
        self.assertEqual(len(check.RULES), 27)


class TestV11Fixes(unittest.TestCase):
    def test_missing_beams_goes_to_skipped(self):
        d = json.loads((ASSETS / "demo_scene.json").read_text(encoding="utf-8"))
        del d["beams"]
        r = run_scene(d)
        self.assertIn("FS-BED-004", [k["rule_id"] for k in r["skipped"]])
        self.assertFalse(any(p["rule_id"] == "FS-BED-004" for p in r["passed_rules"]))

    def test_empty_beams_list_passes(self):
        d = json.loads((ASSETS / "demo_scene.json").read_text(encoding="utf-8"))
        d["beams"] = []
        r = run_scene(d)
        self.assertTrue(any(p["rule_id"] == "FS-BED-004" for p in r["passed_rules"]))

    def test_window_band_translation_invariant(self):
        """窗内侧方向不得依赖硬编码坐标：整体平移场景，GEN-004 仍应命中。"""
        d = json.loads((ASSETS / "demo_scene.json").read_text(encoding="utf-8"))

        def shift(p):
            return [p[0] + 100, p[1] + 100]

        for w in d["walls"]:
            w["a"], w["b"] = shift(w["a"]), shift(w["b"])
        for door in d["doors"]:
            door["center"] = shift(door["center"])
        for fm in d["furniture"]:
            fm["rect"]["cx"] += 100
            fm["rect"]["cy"] += 100
        for rm in d.get("rooms", []):
            rm["rect"]["cx"] += 100
            rm["rect"]["cy"] += 100
        for bm in d["beams"]:
            bm["a"], bm["b"] = shift(bm["a"]), shift(bm["b"])
        r = run_scene(d)
        self.assertTrue(any(v["rule_id"] == "FS-GEN-004" for v in r["violations"]))

    def test_multiple_beds_reported_individually(self):
        d = json.loads((ASSETS / "demo_scene.json").read_text(encoding="utf-8"))
        beds = [f for f in d["furniture"] if f["type"] == "bed"]
        self.assertGreaterEqual(len(beds), 1)
        src = next(f for f in beds if f["id"] == "BED-S")  # 悬空的次卧床
        # 复制并西移 0.5m：床头边 x=5.3，四周皆无墙可贴，仍应命中
        clone = json.loads(json.dumps(src))
        clone["id"] = "BED-CLONE"
        clone["name"] = "克隆床"
        clone["rect"]["cx"] -= 0.5
        d["furniture"].append(clone)
        r = run_scene(d)
        bed001 = [v for v in r["violations"] if v["rule_id"] == "FS-BED-001"]
        self.assertEqual(len(bed001), 2)  # v1.1：多实例各出一条

    def test_entry_fallback_warns(self):
        d = json.loads((ASSETS / "demo_scene.json").read_text(encoding="utf-8"))
        for door in d["doors"]:
            door["is_entry"] = False
        r = run_scene(d)
        self.assertTrue(any("is_entry" in w for w in r.get("warnings", [])))

    def test_room_type_field_overrides_name_guess(self):
        """门名不含"卫"但 room_type=toilet 时，ENT-001 仍应命中。"""
        d = json.loads((ASSETS / "demo_scene.json").read_text(encoding="utf-8"))
        hit = False
        for door in d["doors"]:
            if "卫" in door.get("name", "") or "toilet" in door.get("id", "").lower():
                door["name"] = "M-door"
                door["id"] = "D-x"
                door["room_type"] = "toilet"
                hit = True
        self.assertTrue(hit, "demo 场景应包含卫生间门以支撑本测试")
        r = run_scene(d)
        self.assertTrue(any(v["rule_id"] == "FS-ENT-001" for v in r["violations"]))


class TestV12Rules(unittest.TestCase):
    """v1.2 新增规则：FS-KIT-004 灶台邻近卫生间门、FS-BED-007 卫生间门冲床。"""

    def _scene_with_toilet_door(self, door_center, door_normal):
        return {
            "meta": {"name": "t"},
            "walls": [{"id": "W1", "a": [0, 0], "b": [10, 0], "is_window": False}],
            "doors": [{"id": "D-wc", "name": "卫生间门", "center": door_center,
                       "normal": door_normal, "width": 0.8}],
            "furniture": [
                {"id": "ST", "name": "灶台", "type": "stove",
                 "rect": {"cx": 2.0, "cy": 1.0, "len": 0.8, "wid": 0.6, "heading": 0},
                 "height": 0.8},
                {"id": "BD", "name": "床", "type": "bed",
                 "rect": {"cx": 2.0, "cy": 2.5, "len": 2.0, "wid": 1.5, "heading": 0},
                 "height": 0.5},
            ],
        }

    def test_stove_near_toilet_door_hits(self):
        d = self._scene_with_toilet_door([2.0, 0.0], [0.0, 1.0])
        r = run_scene(d)
        self.assertTrue(any(v["rule_id"] == "FS-KIT-004" for v in r["violations"]))

    def test_stove_far_from_toilet_door_passes(self):
        d = self._scene_with_toilet_door([9.0, 0.0], [0.0, 1.0])
        r = run_scene(d)
        self.assertFalse(any(v["rule_id"] == "FS-KIT-004" for v in r["violations"]))

    def test_toilet_door_facing_bed_hits(self):
        d = self._scene_with_toilet_door([1.3, 0.0], [0.0, 1.0])
        r = run_scene(d)
        self.assertTrue(any(v["rule_id"] == "FS-BED-007" for v in r["violations"]))


class TestV12CultureModules(unittest.TestCase):
    def test_lumanchi_lucky_and_unlucky(self):
        import lumanchi
        self.assertTrue(lumanchi.check(810)["lucky"])    # 本格
        self.assertTrue(lumanchi.check(880)["lucky"])    # 财格
        r = lumanchi.check(755)
        self.assertFalse(r["lucky"])
        self.assertGreater(r["nearest_lucky"], 0)

    def test_lumanchi_deterministic(self):
        import lumanchi
        self.assertEqual(lumanchi.check(912), lumanchi.check(912))

    def test_region_province_mapping(self):
        import region
        r = region.check_region("广东")
        self.assertEqual(r["region"], "华南")
        self.assertEqual(r["wuxing"], "火")
        self.assertTrue(r["available"])

    def test_region_unknown_is_unavailable(self):
        import region
        r = region.check_region("火星省")
        self.assertFalse(r["available"])
        self.assertTrue(r["reason"])

    def test_minggua_lucky_directions_present(self):
        d = json.loads((ASSETS / "demo_scene.json").read_text(encoding="utf-8"))
        r = run_scene(d)  # run() 不带 culture 不含命卦；直接调模块
        import minggua, check as ck
        s = ck.Scene(d)
        m = minggua.check_owner({"birth_year": 1998, "birth_md": "06-15",
                                 "gender": "female"}, s)
        self.assertIn("lucky_directions", m)
        self.assertEqual(set(m["lucky_directions"]), {"生气", "天医", "延年", "伏位"})
        self.assertIn("不构成任何布局或改动建议", m["text"])

    def test_handover_cards_structure(self):
        r = check.run(str(ASSETS / "demo_scene.json"))
        cards = r["handover_cards"]
        self.assertEqual(len(cards), 4)
        all_items = [it["rule_id"] for c in cards for it in c["items"]]
        self.assertEqual(len(all_items), 10)  # 每条违规恰好进一张卡（v1.4 起含财位受污）
        for c in cards:
            for it in c["items"]:
                self.assertIn("accept", it)


class TestV13DoorWidth(unittest.TestCase):
    """v1.3 新增：FS-GEN-005 门通行净宽分级（GB 55038-2025 4.1.14）。"""

    def _door(self, **kw):
        base = {"id": "D-t", "name": "测试门", "center": [2.0, 0.0],
                "normal": [0.0, 1.0], "width": 0.9}
        base.update(kw)
        return base

    def _scene(self, doors):
        return {
            "meta": {"name": "t"},
            "walls": [{"id": "W1", "a": [0, 0], "b": [10, 0], "is_window": False}],
            "doors": doors,
            "furniture": [],
        }

    def test_entry_door_below_090_hits(self):
        d = self._scene([self._door(width=0.85, is_entry=True)])
        r = run_scene(d)
        self.assertTrue(any(v["rule_id"] == "FS-GEN-005" for v in r["violations"]))

    def test_entry_door_at_090_passes(self):
        d = self._scene([self._door(width=0.90, is_entry=True)])
        r = run_scene(d)
        self.assertFalse(any(v["rule_id"] == "FS-GEN-005" for v in r["violations"]))

    def test_bedroom_door_below_080_hits(self):
        d = self._scene([self._door(width=0.75, name="卧室门", id="D-bed")])
        r = run_scene(d)
        self.assertTrue(any(v["rule_id"] == "FS-GEN-005" for v in r["violations"]))

    def test_kitchen_bath_door_below_070_hits(self):
        d = self._scene([self._door(width=0.65, name="卫生间门", id="D-wc")])
        r = run_scene(d)
        self.assertTrue(any(v["rule_id"] == "FS-GEN-005" for v in r["violations"]))

    def test_kitchen_bath_door_070_boundary_passes(self):
        d = self._scene([self._door(width=0.70, name="厨房门", id="D-kit")])
        r = run_scene(d)
        self.assertFalse(any(v["rule_id"] == "FS-GEN-005" for v in r["violations"]))

    def test_unclassified_door_uses_bedroom_tier(self):
        d = self._scene([self._door(width=0.75, name="过道门", id="D-x")])
        r = run_scene(d)
        self.assertTrue(any(v["rule_id"] == "FS-GEN-005" for v in r["violations"]))

    def test_missing_width_goes_to_skipped(self):
        """缺 width 声明不得靠缺省兑底 0.9 静默通过——必须记 skipped。"""
        d = self._scene([{"id": "D-t", "name": "测试门", "center": [2.0, 0.0],
                          "normal": [0.0, 1.0], "is_entry": True}])
        r = run_scene(d)
        self.assertTrue(any(k["rule_id"] == "FS-GEN-005" for k in r["skipped"]))
        self.assertFalse(any(v["rule_id"] == "FS-GEN-005" for v in r["violations"]))
        self.assertFalse(any(p["rule_id"] == "FS-GEN-005" for p in r["passed_rules"]))

    def test_demo_door_widths_all_pass(self):
        """demo 场景五扇门全部达标，FS-GEN-005 应在 passed（回归锁不动）。"""
        d = json.loads((ASSETS / "demo_scene.json").read_text(encoding="utf-8"))
        r = run_scene(d)
        self.assertTrue(any(p["rule_id"] == "FS-GEN-005" for p in r["passed_rules"]))


class TestV14IndustryConsensus(unittest.TestCase):
    """v1.4 新增：行业共识层 5 条新规则、KIT-001 冰箱扩展、分层化解方法库。

    依据：居家住宅风水禁忌及化解方法.pdf（铭创设计研发中心，SHA-256 已登记，
    evidence-registry.json v4 的 industry_consensus 区块，IC-001~IC-020）。
    """

    def _base_scene(self, **kw):
        d = {
            "meta": {"name": "t"},
            "walls": [{"id": "W1", "a": [0, 0], "b": [10, 0], "is_window": False}],
            "doors": [],
            "furniture": [],
        }
        for k, v in kw.items():
            d[k] = v
        return d

    # ---------------- FS-LIV-003 横梁压沙发 ----------------
    def test_beam_over_sofa_hits(self):
        d = self._base_scene(
            beams=[{"id": "B1", "name": "客厅横梁", "a": [1, 3], "b": [9, 3], "width": 0.3}],
            furniture=[{"id": "SF", "name": "沙发", "type": "sofa",
                        "rect": {"cx": 5.0, "cy": 3.0, "len": 2.2, "wid": 0.9, "heading": 0},
                        "height": 0.8}])
        r = run_scene(d)
        self.assertTrue(any(v["rule_id"] == "FS-LIV-003" for v in r["violations"]))

    def test_sofa_off_beam_passes(self):
        d = self._base_scene(
            beams=[{"id": "B1", "name": "客厅横梁", "a": [1, 3], "b": [9, 3], "width": 0.3}],
            furniture=[{"id": "SF", "name": "沙发", "type": "sofa",
                        "rect": {"cx": 5.0, "cy": 5.5, "len": 2.2, "wid": 0.9, "heading": 0},
                        "height": 0.8}])
        r = run_scene(d)
        self.assertFalse(any(v["rule_id"] == "FS-LIV-003" for v in r["violations"]))

    # ---------------- FS-DIN-002 横梁压餐桌（含比例不变性） ----------------
    def test_beam_over_dining_table_hits_and_scale_invariant(self):
        d = self._base_scene(
            beams=[{"id": "B1", "name": "餐厅横梁", "a": [1, 3], "b": [9, 3], "width": 0.3}],
            furniture=[{"id": "DT", "name": "餐桌", "type": "dining_table",
                        "rect": {"cx": 5.0, "cy": 3.0, "len": 1.4, "wid": 0.9, "heading": 0},
                        "height": 0.75}])
        r = run_scene(d)
        self.assertTrue(any(v["rule_id"] == "FS-DIN-002" for v in r["violations"]))
        d["meta"]["scale_estimated"] = True  # 投影类判定不受比例影响
        r2 = run_scene(d)
        self.assertTrue(any(v["rule_id"] == "FS-DIN-002" for v in r2["violations"]))
        self.assertFalse(any(k["rule_id"] == "FS-DIN-002" for k in r2["skipped"]))

    # ---------------- FS-DIN-001 餐桌对门 ----------------
    def test_entry_door_facing_dining_table_hits(self):
        d = self._base_scene(
            doors=[{"id": "D-ent", "name": "入户门", "center": [2.0, 0.0],
                    "normal": [0.0, 1.0], "width": 0.9, "is_entry": True}],
            furniture=[{"id": "DT", "name": "餐桌", "type": "dining_table",
                        "rect": {"cx": 2.0, "cy": 1.8, "len": 1.4, "wid": 0.9, "heading": 0},
                        "height": 0.75}])
        r = run_scene(d)
        self.assertTrue(any(v["rule_id"] == "FS-DIN-001" for v in r["violations"]))

    def test_bedroom_door_not_counted_for_dining_table(self):
        """行业共识原文只提大门/厨房门直冲餐桌；卧室门不算。"""
        d = self._base_scene(
            doors=[{"id": "D-bed", "name": "卧室门", "center": [2.0, 0.0],
                    "normal": [0.0, 1.0], "width": 0.8}],
            furniture=[{"id": "DT", "name": "餐桌", "type": "dining_table",
                        "rect": {"cx": 2.0, "cy": 1.8, "len": 1.4, "wid": 0.9, "heading": 0},
                        "height": 0.75}])
        r = run_scene(d)
        self.assertFalse(any(v["rule_id"] == "FS-DIN-001" for v in r["violations"]))

    def test_plain_table_without_dining_keyword_ignored(self):
        """type=table 但无「餐」字样（如茶几）不参与餐桌判定，避免假违规。"""
        d = self._base_scene(
            doors=[{"id": "D-ent", "name": "入户门", "center": [2.0, 0.0],
                    "normal": [0.0, 1.0], "width": 0.9, "is_entry": True}],
            furniture=[{"id": "TB", "name": "边桌", "type": "table",
                        "rect": {"cx": 2.0, "cy": 1.8, "len": 1.0, "wid": 0.5, "heading": 0},
                        "height": 0.5}])
        r = run_scene(d)
        self.assertFalse(any(v["rule_id"] in ("FS-DIN-001", "FS-DIN-002") for v in r["violations"]))

    # ---------------- FS-STU-001 书桌背后有靠 ----------------
    def test_desk_backed_by_wall_passes(self):
        d = self._base_scene(
            walls=[{"id": "W1", "a": [0, 0], "b": [10, 0], "is_window": False},
                   {"id": "W2", "a": [4, 0], "b": [4, 10], "is_window": False}],
            furniture=[{"id": "DK", "name": "书桌", "type": "desk",
                        "rect": {"cx": 4.7, "cy": 3.0, "len": 1.2, "wid": 0.6, "heading": 0},
                        "height": 0.75}])
        r = run_scene(d)
        self.assertFalse(any(v["rule_id"] == "FS-STU-001" for v in r["violations"]))

    def test_desk_floating_back_hits(self):
        d = self._base_scene(
            furniture=[{"id": "DK", "name": "书桌", "type": "desk",
                        "rect": {"cx": 5.0, "cy": 3.0, "len": 1.2, "wid": 0.6, "heading": 0},
                        "height": 0.75}])
        r = run_scene(d)
        self.assertTrue(any(v["rule_id"] == "FS-STU-001" for v in r["violations"]))

    # ---------------- FS-KIT-005 炉灶背后有靠 ----------------
    def test_stove_floating_back_hits(self):
        d = self._base_scene(
            furniture=[{"id": "ST", "name": "灶台", "type": "stove",
                        "rect": {"cx": 5.0, "cy": 3.0, "len": 0.8, "wid": 0.6, "heading": 0},
                        "height": 0.8}])
        r = run_scene(d)
        self.assertTrue(any(v["rule_id"] == "FS-KIT-005" for v in r["violations"]))

    # ---------------- KIT-001 冰箱计入水系 ----------------
    def test_fridge_near_stove_hits_kit001(self):
        d = self._base_scene(
            furniture=[
                {"id": "ST", "name": "灶台", "type": "stove",
                 "rect": {"cx": 2.0, "cy": 1.0, "len": 0.8, "wid": 0.6, "heading": 0},
                 "height": 0.8},
                {"id": "FR", "name": "冰箱", "type": "fridge",
                 "rect": {"cx": 3.0, "cy": 1.0, "len": 0.7, "wid": 0.7, "heading": 0},
                 "height": 1.8},
            ])
        r = run_scene(d)
        hit = [v for v in r["violations"] if v["rule_id"] == "FS-KIT-001"]
        self.assertTrue(hit)
        self.assertIn("FR", hit[0]["objects"])

    # ---------------- FS-LIV-004 明财位受污 ----------------
    def test_no_entry_marked_liv004_skipped(self):
        d = self._base_scene(
            doors=[{"id": "D-x", "name": "室内门", "center": [2.0, 0.0],
                    "normal": [0.0, 1.0], "width": 0.8}],
            rooms=[{"id": "R-kit", "name": "厨房",
                    "rect": {"cx": 7.0, "cy": 4.0, "len": 3.0, "wid": 3.0, "heading": 0}}])
        r = run_scene(d)
        self.assertTrue(any(k["rule_id"] == "FS-LIV-004" for k in r["skipped"]))
        self.assertFalse(any(v["rule_id"] == "FS-LIV-004" for v in r["violations"]))

    # ---------------- 分层化解方法库（REMEDIES） ----------------
    def test_remedies_structure_and_reference_integrity(self):
        """REMEDIES 表：键必须是真实规则；IC 引用必须指向登记表真实条目。"""
        rule_ids = {r[0] for r in check.RULES}
        reg = json.loads((ROOT / "references" / "evidence-registry.json").read_text(encoding="utf-8"))
        ic_ids = {e["id"] for e in reg["industry_consensus"]["entries"]}
        for rid, (primary, fallback, src) in check.REMEDIES.items():
            self.assertIn(rid, rule_ids, "REMEDIES 引用了不存在的规则 %s" % rid)
            self.assertTrue(primary, "%s 缺根治方案" % rid)
            self.assertIsInstance(fallback, list)
            self.assertTrue(fallback, "%s 缺缓解方案" % rid)
            self.assertIn(src, ic_ids, "%s 的 %s 未登记于 industry_consensus" % (rid, src))

    def test_violations_carry_remedies(self):
        """命中 REMEDIES 的违规必须带 primary/fallback/source，供网站两级展示。"""
        r = check.run(str(ASSETS / "demo_scene.json"))
        self.assertTrue(r["violations"])
        for v in r["violations"]:
            if v["rule_id"] in check.REMEDIES:
                rem = v.get("remedies") or {}
                self.assertIn("primary", rem)
                self.assertIn("fallback", rem)
                self.assertIn("source", rem)
                self.assertTrue(rem["primary"])


if __name__ == "__main__":
    unittest.main()
