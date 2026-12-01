#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
风水审查 · L1 几何判定引擎（零依赖，仅标准库）

输入：户型场景 JSON（schema 见 references/scene-schema.md）
输出：违规清单 JSON / Markdown

用法：
    python check.py --scene assets/demo_scene.json
    python check.py --scene scene.json --out result.json
    python check.py --scene scene.json --format md
    python check.py --list            # 列出全部规则

设计原则：
  1. 只做几何判定，不做解释。解释由 L2（知识层）与 L3（表达层）负责。
  2. 每条规则的阈值来自 references/parameters.md，与国标/人体工程学对照标注。
  3. 判定失败（缺字段）不静默通过，而是记入 skipped，便于上层如实告知用户。
  4. 规则函数可返回单个 dict 或 dict 列表（多实例违规），也可返回
     ("SKIP", 原因) 表示因数据缺失未能判定——绝不用 None 冒充"跳过"。
"""

import argparse
import json
import math
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import minggua  # noqa: E402  八宅派命卦（文化参考层，独立于 18 条判定）
import region  # noqa: E402  地域五行文化参考（文化参考层，独立于 18 条判定）

# ---------------------------------------------------------------- 常量

# 参数表（单位：米 / 度）。修改此处即修改全库阈值，references/parameters.md 为人类可读版。
PARAMS = {
    "GAP_HEAD_WALL": 0.05,     # 床头贴墙判定间隙
    "GAP_STOVE_SINK": 0.60,    # 灶-槽最小间距
    "GAP_SOFA_WALL": 0.15,     # 沙发靠墙判定
    "ANGLE_DOOR_FAN": 30.0,    # 门/镜视线锥半角
    "ANGLE_ALIGNED": 15.0,     # 近似共线判定角
    "DIST_DOOR_BED": 2.50,     # 门冲床有效距离
    "DIST_CORRIDOR_MIN": 0.90, # 主通道最小净宽（GB 55038-2025 4.1.13 通往厨/卫/贮藏过道下限 0.90m，已核验 DB-GB38-003；卧室/起居室档为 1.00m、入口档 1.10m，项目按最严适用档即最低档取值）
    # v1.1 收敛进来的阈值（原先散落在各规则函数里）
    "DIST_MIRROR_BED": 4.00,   # 镜-床最大距离（FS-BED-003）
    "DIST_ENTRY_STOVE": 5.00,  # 入户门-灶台最大距离（FS-ENT-002）
    "DIST_DOOR_DOOR": 3.00,    # 门对门 / 灶对厨房门 / 镜对大门最大距离
    "DIST_STOVE_DOOR": 0.90,   # 灶台-侧门最小距离（FS-KIT-002；注意：与 GB50096 5.3.5 双排设备净距 0.90m 数值巧合但语义不同，不得引用该条文作为本阈值依据）
    "CLEARANCE_BED_SIDE": 0.60,# 床侧通道最小净空（FS-BED-006；项目自定值，参考：解剖书 MIN.450mm 已核验 DB-ZH-003、人体工程学 914mm 已核验 DB-ERGO-001，0.60 介于两者之间，非书籍原文）
    "CLEARANCE_SEARCH": 1.50,  # 净空搜索最大距离
    "HEIGHT_BLOCK_WIN": 1.20,  # 窗前遮光的最小家具高度
    "BAND_WINDOW": 0.50,       # 窗前采光带深度
    "ANGLE_BACK_TO_BACK": 160.0,  # 两门"近似相对"的法线夹角下限（FS-ENT-001）
    "ANGLE_SAME_SIDE": 90.0,   # 判定门在灶台同侧的法线夹角上限（FS-KIT-002）
    # v1.2 新增（依据见 references/evidence.md E7/E8 与国标条目）
    "DIST_STOVE_TOILET": 2.00, # 灶台-卫生间门最小距离（FS-KIT-004）
    "DIST_TOILET_BED": 2.00,   # 卫生间门-床最小距离（FS-BED-007）
    # v1.4 新增：行业共识驱动的规则（依据见 evidence-registry.industry_consensus）
    "DIST_DOOR_TABLE": 2.50,   # 门-餐桌有效距离（FS-DIN-001；项目转译值，行业共识无数值，IC-011）
    "GAP_DESK_WALL": 0.15,     # 书桌背净空阈值（FS-STU-001；对齐沙发靠山 GAP_SOFA_WALL，IC-017）
    "GAP_STOVE_WALL": 0.15,    # 灶台背净空阈值（FS-KIT-005；IC-010 炉灶无靠）
    "GAP_STOVE_FRIDGE": 0.60,  # 灶台-冰箱最小间距（FS-KIT-001 扩展；对齐 GAP_STOVE_SINK。冰箱五行归属存在现代说法差异，IC-009 仅登记资料原文，此值为项目筛查参数）
    # v1.3 新增：门通行净宽分级（依据 GB 55038-2025 4.1.14，已核验 DB-GB38-004）
    "DOOR_WIDTH_ENTRY": 0.90,   # 新建住宅户门通行净宽下限
    "DOOR_WIDTH_ROOM": 0.80,    # 卧室门通行净宽下限（未分类内门亦按此档保守判定）
    "DOOR_WIDTH_KITBATH": 0.70, # 厨房门/卫生间门通行净宽下限
}

SEVERITY_ORDER = {"high": 0, "medium": 1, "low": 2}

# ---------------------------------------------------------------- 几何

EPS = 1e-9


def sub(a, b):
    return (a[0] - b[0], a[1] - b[1])


def add(a, b):
    return (a[0] + b[0], a[1] + b[1])


def mul(a, k):
    return (a[0] * k, a[1] * k)


def dot(a, b):
    return a[0] * b[0] + a[1] * b[1]


def length(a):
    return math.hypot(a[0], a[1])


def norm(a):
    l = length(a)
    return (0.0, 0.0) if l < EPS else (a[0] / l, a[1] / l)


def perp(a):
    return (-a[1], a[0])


def dist(a, b):
    return math.hypot(a[0] - b[0], a[1] - b[1])


def heading_vec(deg):
    r = math.radians(deg)
    return (math.cos(r), math.sin(r))


def heading_of(v):
    return math.degrees(math.atan2(v[1], v[0]))


def angle_between(a, b):
    """两向量夹角，度，0-180"""
    na, nb = norm(a), norm(b)
    d = max(-1.0, min(1.0, dot(na, nb)))
    return math.degrees(math.acos(d))


def cross(o, a, b):
    return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])


def seg_intersect(a1, a2, b1, b2):
    d1 = cross(b1, b2, a1)
    d2 = cross(b1, b2, a2)
    d3 = cross(a1, a2, b1)
    d4 = cross(a1, a2, b2)
    return ((d1 > 0 and d2 < 0) or (d1 < 0 and d2 > 0)) and \
           ((d3 > 0 and d4 < 0) or (d3 < 0 and d4 > 0))


def point_seg_dist(p, a, b):
    ab = sub(b, a)
    l2 = dot(ab, ab)
    if l2 < EPS:
        return dist(p, a)
    t = max(0.0, min(1.0, dot(sub(p, a), ab) / l2))
    return dist(p, add(a, mul(ab, t)))


def seg_seg_dist(a1, a2, b1, b2):
    if seg_intersect(a1, a2, b1, b2):
        return 0.0
    return min(point_seg_dist(a1, b1, b2), point_seg_dist(a2, b1, b2),
               point_seg_dist(b1, a1, a2), point_seg_dist(b2, a1, a2))


class Rect:
    """旋转矩形（俯视）。heading 为家具主朝向角。"""

    def __init__(self, d):
        self.c = (float(d["cx"]), float(d["cy"]))
        self.len = float(d["len"])
        self.wid = float(d["wid"])
        self.heading = float(d.get("heading", 0.0))

    def _at(self, u, v):
        h = heading_vec(self.heading)
        return (self.c[0] + h[0] * u + (-h[1]) * v,
                self.c[1] + h[1] * u + h[0] * v)

    def corners(self):
        hl, hw = self.len / 2.0, self.wid / 2.0
        return [self._at(-hl, -hw), self._at(hl, -hw), self._at(hl, hw), self._at(-hl, hw)]

    def edges(self):
        p = self.corners()
        return [(p[0], p[1]), (p[1], p[2]), (p[2], p[3]), (p[3], p[0])]

    def back_edge(self):
        """与 heading 反向的那条边（床头边 / 沙发背边）。"""
        p = self.corners()
        h = heading_vec(self.heading)
        us = [dot(sub(q, self.c), h) for q in p]
        mn = min(us)
        idx = [i for i, u in enumerate(us) if u <= mn + 1e-4]
        if len(idx) >= 2:
            return (p[idx[0]], p[idx[1]])
        order = sorted(range(4), key=lambda i: us[i])
        return (p[order[0]], p[order[1]])

    def back_mid(self):
        a, b = self.back_edge()
        return ((a[0] + b[0]) / 2.0, (a[1] + b[1]) / 2.0)

    def dist_to_seg(self, a, b):
        return min(seg_seg_dist(p, q, a, b) for p, q in self.edges())

    def dist_to_rect(self, other):
        return min(seg_seg_dist(p, q, r, s) for p, q in self.edges() for r, s in other.edges())

    def contains(self, p):
        h = heading_vec(self.heading)
        v = sub(p, self.c)
        u = dot(v, h)
        w = dot(v, (-h[1], h[0]))
        return abs(u) <= self.len / 2.0 and abs(w) <= self.wid / 2.0


# ---------------------------------------------------------------- 场景

class Scene:
    def __init__(self, data):
        self.raw = data
        self.walls = []
        for w in data.get("walls", []):
            self.walls.append({
                "id": w.get("id", ""),
                "a": tuple(w["a"]), "b": tuple(w["b"]),
                "is_window": bool(w.get("is_window", False)),
            })
        self.doors = []
        for d in data.get("doors", []):
            self.doors.append({
                "id": d.get("id", ""),
                "name": d.get("name", d.get("id", "")),
                "center": tuple(d["center"]),
                "normal": norm(tuple(d["normal"])),
                "width": float(d.get("width", 0.9)),
                "has_width": "width" in d,  # 显式声明才参与门宽判定，缺省兑底值不算
                "is_entry": bool(d.get("is_entry", False)),
                "room_type": str(d.get("room_type", "")),  # 显式房间类型，优先于名称猜测
            })
        self.beams = []
        for b in data.get("beams", []):
            self.beams.append({
                "id": b.get("id", ""), "name": b.get("name", ""),
                "a": tuple(b["a"]), "b": tuple(b["b"]),
                "width": float(b.get("width", 0.3)),
            })
        self.furn = []
        for f in data.get("furniture", []):
            self.furn.append({
                "id": f.get("id", ""),
                "name": f.get("name", f.get("id", "")),
                "type": str(f.get("type", "other")).lower(),
                "rect": Rect(f["rect"]),
                "height": float(f.get("height", 0.75)),
            })
        self.rooms = []
        for r in data.get("rooms", []):
            self.rooms.append({
                "id": r.get("id", ""), "name": r.get("name", ""),
                "rect": Rect(r["rect"]),
            })

    def of_type(self, t):
        return [f for f in self.furn if f["type"] == t]

    def solid_walls(self):
        return [w for w in self.walls if not w["is_window"]]

    def entry(self):
        for d in self.doors:
            if d["is_entry"]:
                return d
        return None

    def has_entry_marked(self):
        return any(d["is_entry"] for d in self.doors)

    def los(self, a, b, margin=0.06):
        """视线是否通畅（只看实墙）。"""
        d = sub(b, a)
        if length(d) < 2 * margin:
            return True
        u = norm(d)
        a2, b2 = add(a, mul(u, margin)), sub(b, mul(u, margin))
        for w in self.solid_walls():
            if seg_intersect(a2, b2, w["a"], w["b"]):
                return False
        return True

    def room_of(self, p):
        for r in self.rooms:
            if r["rect"].contains(p):
                return r["name"]
        return ""

    def interior_center(self):
        """场景内部参考点：优先用房间矩形中心的平均；没有房间数据时用全部墙段的包围盒中心。"""
        if self.rooms:
            xs = [r["rect"].c[0] for r in self.rooms]
            ys = [r["rect"].c[1] for r in self.rooms]
            return (sum(xs) / len(xs), sum(ys) / len(ys))
        if self.walls:
            pts = [w["a"] for w in self.walls] + [w["b"] for w in self.walls]
            return ((min(p[0] for p in pts) + max(p[0] for p in pts)) / 2.0,
                    (min(p[1] for p in pts) + max(p[1] for p in pts)) / 2.0)
        return None


def clearance_along(scene, start, normal, max_dist=None, step=0.02, skip=()):
    """从 start 沿 normal 方向能走多远而不撞到障碍。

    这是「净空」的正确度量：床侧通道、沙发背后都要看特定方向上的余量，
    而不是到任意障碍的最短距离（后者会把侧向的墙误算成背后不靠）。
    """
    if max_dist is None:
        max_dist = PARAMS["CLEARANCE_SEARCH"]
    obstacles = []
    for w in scene.solid_walls():
        obstacles.append((w["a"], w["b"]))
    for g in scene.furn:
        if g["id"] in skip:
            continue
        obstacles.extend(g["rect"].edges())

    t = 0.0
    while t <= max_dist:
        p = add(start, mul(normal, t))
        for a, b in obstacles:
            if point_seg_dist(p, a, b) < step:
                return t
        t += step
    return max_dist


def cone_hits_rect(origin, dir_deg, half_angle, rect, max_dist):
    """以 origin 为顶点、半角 half_angle 的视线锥是否罩住矩形。"""
    if dist(origin, rect.c) > max_dist + rect.len:
        return False
    d = heading_vec(dir_deg)
    for p in rect.corners() + [rect.c]:
        v = sub(p, origin)
        if length(v) > max_dist + 1e-6:
            continue
        if angle_between(d, v) <= half_angle:
            return True
    return False


# ---------------------------------------------------------------- 规则实现
# 每个函数签名 (scene) -> None（通过）| dict（单条违规）| list[dict]（多条违规）
#                                                  | ("SKIP", 原因)（数据缺失未判定）


def r_bed001(s):
    """床头靠实墙：床头边到实墙间隙 > GAP_HEAD_WALL，或所贴墙段短于床宽，或该墙是窗墙。

    v1.1 修正：先在「贴墙阈值内」的候选实墙里挑墙长检查，避免附近一段短隔墙
    被误当成床头依靠的墙；每张床独立判定，支持多张床各出一条。
    """
    out = []
    for f in s.of_type("bed"):
        r = f["rect"]
        a, b = r.back_edge()
        cands = sorted(
            ((seg_seg_dist(a, b, w["a"], w["b"]), w) for w in s.solid_walls()),
            key=lambda x: x[0])
        if not cands:
            out.append({"objects": [f["id"]],
                        "detail": "场景中没有实墙，无法判定床头依靠"})
            continue
        best_d, best_w = cands[0]
        tol = PARAMS["GAP_HEAD_WALL"] + 1e-3  # 加 1mm 容差：贴墙判定是浮点比较
        if best_d > tol:
            out.append({
                "objects": [f["id"], best_w["id"]],
                "detail": "床头边距最近实墙 %s m，超过贴墙阈值 %s m"
                          % (round(best_d, 2), PARAMS["GAP_HEAD_WALL"]),
                "measured": round(best_d, 2),
                "wall_id": best_w["id"],
            })
            continue
        # 已贴墙：在贴墙阈值内的候选墙里检查墙段长度（取最长的一段）
        near = [w for d, w in cands if d <= tol]
        longest = max(near, key=lambda w: dist(w["a"], w["b"]))
        wall_len = dist(longest["a"], longest["b"])
        if wall_len < r.wid - 1e-3:
            out.append({
                "objects": [f["id"], longest["id"]],
                "detail": "床头所在墙段仅 %s m，短于床宽 %s m"
                          % (round(wall_len, 2), round(r.wid, 2)),
                "measured": round(wall_len, 2),
                "wall_id": longest["id"],
            })
    return out or None


def r_bed002(s):
    """门冲床：门中心到床 < DIST_DOOR_BED，且门视线锥罩住床，且床头不在该门所在墙段。"""
    out = []
    for f in s.of_type("bed"):
        r = f["rect"]
        for d in s.doors:
            if d["is_entry"]:
                continue
            dd = min(point_seg_dist(d["center"], p, q) for p, q in r.edges())
            if dd >= PARAMS["DIST_DOOR_BED"]:
                continue
            if not cone_hits_rect(d["center"], heading_of(d["normal"]),
                                  PARAMS["ANGLE_DOOR_FAN"], r, PARAMS["DIST_DOOR_BED"]):
                continue
            if not s.los(d["center"], r.c):
                continue
            out.append({
                "objects": [f["id"], d["id"]],
                "detail": "门中心距床 %.2f m（阈值 %.2f m），开门视线锥内可见卧床"
                          % (dd, PARAMS["DIST_DOOR_BED"]),
                "measured": round(dd, 2),
            })
    return out or None


def r_bed003(s):
    """床不对镜：镜面法线指向床（夹角 < 半角），距离 < DIST_MIRROR_BED，视线通畅。"""
    beds = s.of_type("bed")
    if not beds:
        return None
    out = []
    for m in s.of_type("mirror"):
        mr = m["rect"]
        for bed in beds:
            br = bed["rect"]
            dd = mr.dist_to_rect(br)
            if dd > PARAMS["DIST_MIRROR_BED"]:
                continue
            v = sub(br.c, mr.c)
            if angle_between(heading_vec(mr.heading), v) > PARAMS["ANGLE_DOOR_FAN"]:
                continue
            if not s.los(mr.c, br.c):
                continue
            out.append({
                "objects": [m["id"], bed["id"]],
                "detail": "镜面法线与镜→床连线夹角 %.1f°（阈值 %.0f°），距离 %.2f m"
                          % (angle_between(heading_vec(mr.heading), v),
                             PARAMS["ANGLE_DOOR_FAN"], dd),
                "measured": round(dd, 2),
            })
    return out or None


def r_bed004(s):
    """横梁压床：梁的俯视投影带与床矩形相交。

    v1.1 修正：场景 JSON 里没有 beams 字段时返回 SKIP（记入 skipped），
    不再与"确实没有梁"混同为通过。
    """
    beds = s.of_type("bed")
    if not beds:
        return None
    if "beams" not in s.raw:
        return ("SKIP", "场景未提供 beams 字段，横梁压床（FS-BED-004）未能判定")
    if not s.beams:
        return None  # 明确给了空列表 = 确实无梁，正常通过
    out = []
    for bm in s.beams:
        half = bm["width"] / 2.0
        u = norm(sub(bm["b"], bm["a"]))
        n = perp(u)
        # 梁带四角
        band = [add(bm["a"], mul(n, half)), add(bm["b"], mul(n, half)),
                sub(bm["b"], mul(n, half)), sub(bm["a"], mul(n, half))]
        band_edges = [(band[0], band[1]), (band[1], band[2]),
                      (band[2], band[3]), (band[3], band[0])]
        for f in beds:
            r = f["rect"]
            hit = any(seg_intersect(p, q, x, y) for p, q in band_edges for x, y in r.edges())
            if not hit:
                # 床完全在梁带内
                hit = all(abs(dot(sub(c, bm["a"]), n)) <= half for c in r.corners())
            if hit:
                out.append({
                    "objects": [f["id"], bm["id"]],
                    "detail": "床的俯视投影与「%s」梁带重叠（梁宽 %.2f m）"
                              % (bm.get("name") or bm["id"], bm["width"]),
                })
    return out or None


def r_bed005(s):
    """床头不靠窗：床头边贴靠的是窗墙。"""
    out = []
    for f in s.of_type("bed"):
        r = f["rect"]
        a, b = r.back_edge()
        for w in s.walls:
            if not w["is_window"]:
                continue
            if seg_seg_dist(a, b, w["a"], w["b"]) <= PARAMS["GAP_HEAD_WALL"]:
                out.append({
                    "objects": [f["id"], w["id"]],
                    "detail": "床头边贴靠%s" % wall_label(s, w),
                })
    return out or None


def r_bed006(s):
    """床侧通道：两侧长边的外法线方向净空均 < CLEARANCE_BED_SIDE。"""
    out = []
    for f in s.of_type("bed"):
        r = f["rect"]
        h = heading_vec(r.heading)
        out_n = (-h[1], h[0])  # 垂直于床长的方向
        ok, best_side = False, 0.0
        measurements = []
        for side in (1, -1):
            n = mul(out_n, side)
            # 长边中点：床中心沿 n 偏移半个床宽
            m = add(r.c, mul(n, r.wid / 2.0))
            gap = clearance_along(s, m, n, max_dist=PARAMS["CLEARANCE_SEARCH"],
                                  skip=(f["id"],))
            best_side = max(best_side, gap)
            measurements.append({"a": list(m), "b": list(add(m, mul(n, gap))), "value": round(gap, 2), "unit": "m"})
            if gap >= PARAMS["CLEARANCE_BED_SIDE"]:
                ok = True
                break
        if not ok:
            out.append({
                "objects": [f["id"]],
                "detail": "床两侧外沿净空分别为 %.2f m 以内，均不足 %.2f m"
                          "（人因参考：床边走道 ≥ 0.76 m）"
                          % (min(best_side, PARAMS["CLEARANCE_BED_SIDE"]),
                             PARAMS["CLEARANCE_BED_SIDE"]),
                "measured": round(best_side, 2), "measurements": measurements,
            })
    return out or None


def r_ent001(s):
    """大门对卫生间门：两门法线近似相反、距离 < DIST_DOOR_DOOR、视线通畅。"""
    e = s.entry()
    if not e:
        return None
    out = []
    for d in s.doors:
        if d["id"] == e["id"]:
            continue
        if not _is_toilet_door(d):
            continue
        dd = dist(e["center"], d["center"])
        if dd >= PARAMS["DIST_DOOR_DOOR"]:
            continue
        ang = angle_between(e["normal"], d["normal"])
        if ang < PARAMS["ANGLE_BACK_TO_BACK"]:
            continue
        if not s.los(e["center"], d["center"]):
            continue
        out.append({
            "objects": [e["id"], d["id"]],
            "detail": "入户门与卫生间门相对，中心距 %.2f m（阈值 %.2f m），两门法线夹角 %.0f°"
                      % (dd, PARAMS["DIST_DOOR_DOOR"], ang),
            "measured": round(dd, 2),
        })
    return out or None


def _is_toilet_door(d):
    """识别卫生间门：优先显式 room_type 字段，降级到名称/ID 关键词。"""
    rt = str(d.get("room_type", "")).lower()
    if rt:
        return rt in ("toilet", "bath", "bathroom", "wc")
    return ("卫" in d["name"] or "toilet" in d["id"].lower()
            or "bath" in d["id"].lower())


def _is_kitchen_door(d):
    """识别厨房门：优先显式 room_type 字段，降级到名称/ID 关键词。"""
    rt = str(d.get("room_type", "")).lower()
    if rt:
        return rt in ("kitchen", "kit")
    return "厨" in d["name"] or "kit" in d["id"].lower()


def r_ent002(s):
    """开门见灶：入户门视线锥内命中灶台，距离 < DIST_ENTRY_STOVE，视线通畅。"""
    e = s.entry()
    if not e:
        return None
    out = []
    for st in s.of_type("stove"):
        r = st["rect"]
        dd = min(point_seg_dist(e["center"], p, q) for p, q in r.edges())
        if dd >= PARAMS["DIST_ENTRY_STOVE"]:
            continue
        if not cone_hits_rect(e["center"], heading_of(e["normal"]),
                              PARAMS["ANGLE_DOOR_FAN"], r, PARAMS["DIST_ENTRY_STOVE"]):
            continue
        if not s.los(e["center"], r.c):
            continue
        out.append({
            "objects": [e["id"], st["id"]],
            "detail": "入户门视线锥（±%.0f°）内可见灶台，距离 %.2f m"
                      % (PARAMS["ANGLE_DOOR_FAN"], dd),
            "measured": round(dd, 2),
        })
    return out or None


def r_ent003(s):
    """穿堂煞：入户门法线与「门→窗」连线近似共线，且视线通畅。"""
    e = s.entry()
    if not e:
        return None
    out = []
    for w in s.walls:
        if not w["is_window"]:
            continue
        c = ((w["a"][0] + w["b"][0]) / 2.0, (w["a"][1] + w["b"][1]) / 2.0)
        v = sub(c, e["center"])
        if length(v) < 0.5:
            continue
        if angle_between(heading_vec(heading_of(e["normal"])), v) > PARAMS["ANGLE_ALIGNED"]:
            continue
        if not s.los(e["center"], c):
            continue
        out.append({
            "objects": [e["id"], w["id"]],
            "detail": "入户门正对窗洞「%s」，夹角 %.1f°（阈值 %.0f°），视线无遮挡"
                      % (w["id"], angle_between(heading_vec(heading_of(e["normal"])), v),
                         PARAMS["ANGLE_ALIGNED"]),
        })
    return out or None


def r_gen001(s):
    """内门对冲：任意两扇内门，各自法线指向对方，距离 < DIST_DOOR_DOOR，视线通畅。"""
    inner = [d for d in s.doors if not d["is_entry"]]
    out = []
    for i in range(len(inner)):
        for j in range(i + 1, len(inner)):
            a, b = inner[i], inner[j]
            dd = dist(a["center"], b["center"])
            if dd >= PARAMS["DIST_DOOR_DOOR"]:
                continue
            va, vb = sub(b["center"], a["center"]), sub(a["center"], b["center"])
            if angle_between(a["normal"], va) > PARAMS["ANGLE_DOOR_FAN"]:
                continue
            if angle_between(b["normal"], vb) > PARAMS["ANGLE_DOOR_FAN"]:
                continue
            if not s.los(a["center"], b["center"]):
                continue
            out.append({
                "objects": [a["id"], b["id"]],
                "detail": "两扇内门相对且视线贯通，中心距 %.2f m" % dd,
                "measured": round(dd, 2),
            })
    return out or None


def r_gen002(s):
    """镜面对大门：镜面法线锥命中入户门，距离 < DIST_DOOR_DOOR，视线通畅。"""
    e = s.entry()
    if not e:
        return None
    out = []
    for m in s.of_type("mirror"):
        mr = m["rect"]
        dd = dist(mr.c, e["center"])
        if dd >= PARAMS["DIST_DOOR_DOOR"]:
            continue
        v = sub(e["center"], mr.c)
        if angle_between(heading_vec(mr.heading), v) > PARAMS["ANGLE_DOOR_FAN"]:
            continue
        if not s.los(mr.c, e["center"]):
            continue
        out.append({
            "objects": [m["id"], e["id"]],
            "detail": "镜面法线指向入户门（夹角 %.1f°），距离 %.2f m"
                      % (angle_between(heading_vec(mr.heading), v), dd),
            "measured": round(dd, 2),
        })
    return out or None


def r_gen003(s):
    """主通道净宽：门内 0.5m 处，垂直门向的左右净空之和 < DIST_CORRIDOR_MIN。

    只测「门口通道」而不做全屋寻路，是因为门口净宽才是真正卡人的地方；
    全屋寻路受家具布局路径选择影响大，容易给出无法解释的结论。
    """
    worst = None
    for d in s.doors:
        p = add(d["center"], mul(d["normal"], 0.5))
        side = (-d["normal"][1], d["normal"][0])
        left = clearance_along(s, p, side, max_dist=PARAMS["CLEARANCE_SEARCH"])
        right = clearance_along(s, p, mul(side, -1.0), max_dist=PARAMS["CLEARANCE_SEARCH"])
        width = left + right
        if worst is None or width < worst[0]:
            worst = (width, d, p, side, left, right)
    if worst and worst[0] < PARAMS["DIST_CORRIDOR_MIN"]:
        d = worst[1]
        return [{
            "objects": [d["id"]],
            "detail": "「%s」门内通道净宽约 %.2f m（阈值 %.2f m；GB 55038-2025 要求"
                      "通往卧室/起居室 ≥ 1.00 m、通往厨卫 ≥ 0.90 m）"
                      % (d["name"], worst[0], PARAMS["DIST_CORRIDOR_MIN"]),
            "measured": round(worst[0], 2),
            "measurements": [{"a": list(add(worst[2], mul(worst[3], -worst[5]))),
                              "b": list(add(worst[2], mul(worst[3], worst[4]))),
                              "value": round(worst[0], 2), "unit": "m"}],
        }]
    return None


def r_gen004(s):
    """窗前遮光：高于 HEIGHT_BLOCK_WIN 的家具进入窗前 BAND_WINDOW 深度带。

    v1.1 修正：窗的内法线方向不再用硬编码坐标判断，改为指向
    场景内部参考点（房间中心均值，缺房间时用墙包围盒中心）。
    """
    if not s.walls:
        return None
    inside = s.interior_center()
    if inside is None:
        return ("SKIP", "场景没有任何墙体数据，窗前遮光（FS-GEN-004）无法确定内侧方向")
    out = []
    for w in s.walls:
        if not w["is_window"]:
            continue
        u = norm(sub(w["b"], w["a"]))
        n = perp(u)
        mid = ((w["a"][0] + w["b"][0]) / 2.0, (w["a"][1] + w["b"][1]) / 2.0)
        if dot(sub(inside, mid), n) < 0:
            n = mul(n, -1.0)
        x1, x2 = add(w["a"], mul(n, PARAMS["BAND_WINDOW"])), \
            add(w["b"], mul(n, PARAMS["BAND_WINDOW"]))
        band = [w["a"], w["b"], x2, x1]
        band_edges = [(band[0], band[1]), (band[1], band[2]),
                      (band[2], band[3]), (band[3], band[0])]
        for f in s.furn:
            if f["height"] < PARAMS["HEIGHT_BLOCK_WIN"]:
                continue
            r = f["rect"]
            if any(seg_intersect(p, q, x, y) for p, q in band_edges for x, y in r.edges()):
                out.append({
                    "objects": [f["id"], w["id"]],
                    "detail": "高 %.2f m 的「%s」位于窗前 %.2f m 采光带内"
                              % (f["height"], f["name"], PARAMS["BAND_WINDOW"]),
                })
    return out or None


def _is_bedroom_door(d):
    """识别卧室门：优先显式 room_type 字段，降级到名称/ID 关键词。"""
    rt = str(d.get("room_type", "")).lower()
    if rt:
        return rt in ("bedroom", "bed")
    return "卧" in d["name"] or "bed" in d["id"].lower()


def r_gen005(s):
    """门通行净宽分级校验（GB 55038-2025 4.1.14，已核验 DB-GB38-004）。

    户门 ≥0.90m、卧室门 ≥0.80m、厨卫门 ≥0.70m；未分类内门按卧室档 0.80 保守判定。
    任一门缺 width 声明时整条规则 SKIP（缺省兑底 0.9 不得当作用户声明值）。
    口径说明：width 为场景声明的门宽/洞口宽，未扣除门扇开启占位；条文说的是
    「通行净宽」，本判定按「洞口宽 ≥ 净宽下限」的保守近似，复检时应实测净宽。
    """
    for d in s.doors:
        if not d.get("has_width"):
            return ("SKIP", "门「%s」未声明 width 字段，门通行净宽（FS-GEN-005）无法核验" % d["name"])
    out = []
    for d in s.doors:
        if d["is_entry"]:
            need, kind = PARAMS["DOOR_WIDTH_ENTRY"], "户门"
        elif _is_kitchen_door(d) or _is_toilet_door(d):
            need, kind = PARAMS["DOOR_WIDTH_KITBATH"], "厨房/卫生间门"
        elif _is_bedroom_door(d):
            need, kind = PARAMS["DOOR_WIDTH_ROOM"], "卧室门"
        else:
            need, kind = PARAMS["DOOR_WIDTH_ROOM"], "未分类内门（按卧室档）"
        if d["width"] < need:
            out.append({
                "objects": [d["id"]],
                "detail": "「%s」宽 %.2f m，低于 %s下限 %.2f m"
                          "（GB 55038-2025 4.1.14，按洞口宽保守近似，复检应实测通行净宽）"
                          % (d["name"], d["width"], kind, need),
                "measured": round(d["width"], 2),
            })
    return out or None


def r_kit001(s):
    """水火不相冲：灶台与水槽/冰箱间距 < GAP_STOVE_SINK / GAP_STOVE_FRIDGE。

    v1.4 扩展：行业共识资料将冰箱归入水系（IC-009 登记其原文表述），冰箱计入
    灶-水邻近判定。注意：冰箱五行归属在现代社会面存在说法差异，0.60 m 为项目
    筛查参数，不是统一共识数值。
    """
    out = []
    for st in s.of_type("stove"):
        for sk in s.of_type("sink"):
            dd = st["rect"].dist_to_rect(sk["rect"])
            if dd < PARAMS["GAP_STOVE_SINK"]:
                out.append({
                    "objects": [st["id"], sk["id"]],
                    "detail": "灶台与水槽最小间距 %.2f m，低于 %.2f m"
                              % (dd, PARAMS["GAP_STOVE_SINK"]),
                    "measured": round(dd, 2),
                })
        for fr in s.of_type("fridge"):
            dd = st["rect"].dist_to_rect(fr["rect"])
            if dd < PARAMS["GAP_STOVE_FRIDGE"]:
                out.append({
                    "objects": [st["id"], fr["id"]],
                    "detail": "灶台与冰箱最小间距 %.2f m，低于 %.2f m（行业资料将冰箱归入水系，属现代说法差异；0.60 m 为项目筛查参数）"
                              % (dd, PARAMS["GAP_STOVE_FRIDGE"]),
                    "measured": round(dd, 2),
                })
    return out or None


def r_kit002(s):
    """灶台背门：灶台与同侧门距离 < DIST_STOVE_DOOR。"""
    out = []
    for st in s.of_type("stove"):
        r = st["rect"]
        for d in s.doors:
            if d["is_entry"]:
                continue
            dd = min(point_seg_dist(d["center"], p, q) for p, q in r.edges())
            if dd >= PARAMS["DIST_STOVE_DOOR"]:
                continue
            # 门是否在灶台同侧（门法线与「门→灶」同向）
            v = sub(r.c, d["center"])
            if angle_between(d["normal"], v) > PARAMS["ANGLE_SAME_SIDE"]:
                continue
            out.append({
                "objects": [st["id"], d["id"]],
                "detail": "灶台距「%s」仅 %.2f m（阈值 %.2f m），灶后临门"
                          % (d["name"], dd, PARAMS["DIST_STOVE_DOOR"]),
                "measured": round(dd, 2),
            })
    return out or None


def r_kit003(s):
    """灶台正对厨房门：厨房门法线锥命中灶台，距离 < DIST_DOOR_DOOR，视线通畅。"""
    out = []
    for d in s.doors:
        if d["is_entry"] or not _is_kitchen_door(d):
            continue
        for st in s.of_type("stove"):
            r = st["rect"]
            dd = min(point_seg_dist(d["center"], p, q) for p, q in r.edges())
            if dd >= PARAMS["DIST_DOOR_DOOR"]:
                continue
            if not cone_hits_rect(d["center"], heading_of(d["normal"]),
                                  PARAMS["ANGLE_DOOR_FAN"], r, PARAMS["DIST_DOOR_DOOR"]):
                continue
            if not s.los(d["center"], r.c):
                continue
            out.append({
                "objects": [d["id"], st["id"]],
                "detail": "厨房门视线锥内正对灶台，距离 %.2f m" % dd,
                "measured": round(dd, 2),
            })
    return out or None


def r_liv001(s):
    """沙发背后有靠：沙发背边沿法线方向的净空需 <= GAP_SOFA_WALL（墙或高柜皆可）。"""
    out = []
    for f in s.of_type("sofa"):
        r = f["rect"]
        back = r.back_mid()
        n = mul(heading_vec(r.heading), -1.0)  # 背向
        gap = clearance_along(s, back, n, max_dist=1.2, skip=(f["id"],))
        if gap > PARAMS["GAP_SOFA_WALL"]:
            out.append({
                "objects": [f["id"]],
                "detail": "沙发背面净空 %.2f m，超过靠山阈值 %.2f m"
                          % (gap, PARAMS["GAP_SOFA_WALL"]),
                "measured": round(gap, 2),
            })
    return out or None


def r_liv002(s):
    """沙发正对大门：沙发主朝向与「沙发→门」连线夹角 < ANGLE_ALIGNED，距离 < 4.0。"""
    e = s.entry()
    if not e:
        return None
    out = []
    for f in s.of_type("sofa"):
        r = f["rect"]
        dd = dist(r.c, e["center"])
        if dd >= 4.0:
            continue
        v = sub(e["center"], r.c)
        ang = angle_between(heading_vec(r.heading), v)
        if ang < PARAMS["ANGLE_ALIGNED"]:
            out.append({
                "objects": [f["id"], e["id"]],
                "detail": "沙发主朝向正对入户门，夹角 %.1f°，距离 %.2f m" % (ang, dd),
                "measured": round(dd, 2),
            })
    return out or None


# ------------------------------------------------ v1.4 行业共识驱动的新规则
# 依据 evidence-registry.json 的 industry_consensus 区块（铭创设计研发中心资料，
# 23 条禁忌 + 分层化解方法）。判定几何均复用既有模式：梁带相交 / 视线锥 / 背向净空。

def _beam_hits_rect(bm, rect):
    """梁俯视投影带与矩形相交（含矩形完全在梁带内的情形）。"""
    half = bm["width"] / 2.0
    u = norm(sub(bm["b"], bm["a"]))
    n = perp(u)
    band = [add(bm["a"], mul(n, half)), add(bm["b"], mul(n, half)),
            sub(bm["b"], mul(n, half)), sub(bm["a"], mul(n, half))]
    edges = [(band[0], band[1]), (band[1], band[2]),
             (band[2], band[3]), (band[3], band[0])]
    hit = any(seg_intersect(p, q, x, y) for p, q in edges for x, y in rect.edges())
    if not hit:
        hit = all(abs(dot(sub(c, bm["a"]), n)) <= half for c in rect.corners())
    return hit


def _dining_tables(s):
    """识别餐桌：type=dining_table，或 type=table 且名称/ID 含「餐」/dining。
    type=table 但无餐字样（可能是茶几、边桌）不参与判定，避免假违规。
    """
    out = []
    for f in s.furn:
        if f["type"] == "dining_table":
            out.append(f)
            continue
        if f["type"] != "table":
            continue
        nm = (f["name"] + " " + f["id"]).lower()
        if "餐" in f["name"] or "dining" in nm:
            out.append(f)
    return out


def _is_kitbath_room(rm):
    """识别厨房/卫生间房间（名称/ID 关键词）。"""
    nm = (rm.get("name", "") + " " + rm.get("id", "")).lower()
    return any(k in nm for k in ("厨", "卫", "kitchen", "bath", "toilet", "wc"))


def _rot(v, deg):
    c, sn = math.cos(math.radians(deg)), math.sin(math.radians(deg))
    return (v[0] * c - v[1] * sn, v[0] * sn + v[1] * c)


def _beam_skip(s, rid, what):
    if "beams" not in s.raw:
        return ("SKIP", "场景未提供 beams 字段，横梁压%s（%s）未能判定" % (what, rid))
    return None


def r_liv003(s):
    """横梁压沙发：梁投影带与沙发矩形相交（行业共识 IC-006，同 FS-BED-004 判定逻辑）。"""
    sofas = s.of_type("sofa")
    if not sofas:
        return None
    skip = _beam_skip(s, "FS-LIV-003", "沙发")
    if skip:
        return skip
    if not s.beams:
        return None
    out = []
    for bm in s.beams:
        for f in sofas:
            if _beam_hits_rect(bm, f["rect"]):
                out.append({
                    "objects": [f["id"], bm["id"]],
                    "detail": "沙发的俯视投影与「%s」梁带重叠（梁宽 %.2f m）"
                              % (bm.get("name") or bm["id"], bm["width"]),
                })
    return out or None


def r_liv004(s):
    """明财位受污：入户门对角线角落被厨房/卫生间房间占据（行业共识 IC-007）。

    几何近似：从入户门中心沿开门法线 ±45° 方向走到障碍，取端点附近 0.5 m
    为财位核心点；核心点落在厨/卫房间内或距其边界 ≤ 0.5 m 判违规。
    行业共识原文还包含「堆放杂物」——场景无法表达杂物状态，仅判定房间占据部分；
    杂物状态由网站 3D 视图目视核对。
    """
    ent = s.entry()
    if ent is None:
        return ("SKIP", "入户门未标注，明财位（FS-LIV-004）无法定位")
    kits = [rm for rm in s.rooms if _is_kitbath_room(rm)]
    if not kits:
        return None  # 无厨/卫房间数据，无从判定受污
    out = []
    for deg in (45, -45):
        direction = _rot(ent["normal"], deg)
        p0 = add(ent["center"], mul(ent["normal"], 0.3))  # 跨过门所在墙
        dd = clearance_along(s, p0, direction, max_dist=4.0, skip=())
        fp = add(p0, mul(direction, max(dd - 0.3, 0.0)))  # 财位核心点
        for rm in kits:
            inside = rm["rect"].contains(fp)
            near = min(point_seg_dist(fp, p, q) for p, q in rm["rect"].edges()) <= 0.5
            if inside or near:
                out.append({
                    "objects": [rm["id"]],
                    "detail": "入户门对角线方位（%s侧偏 45°）的明财位核心区与「%s」重叠"
                              % ("左" if deg > 0 else "右", rm.get("name") or rm["id"]),
                })
                break
    return out or None


def r_din001(s):
    """餐桌对门（直冲煞）：入户门/厨房门视线锥罩住餐桌，距离 < DIST_DOOR_TABLE（IC-011）。"""
    tables = _dining_tables(s)
    if not tables:
        return None
    out = []
    for f in tables:
        r = f["rect"]
        for d in s.doors:
            if not (d["is_entry"] or _is_kitchen_door(d)):
                continue  # 行业共识原文：餐桌正对大门或厨房门
            dd = min(point_seg_dist(d["center"], p, q) for p, q in r.edges())
            if dd >= PARAMS["DIST_DOOR_TABLE"]:
                continue
            if not cone_hits_rect(d["center"], heading_of(d["normal"]),
                                  PARAMS["ANGLE_DOOR_FAN"], r, PARAMS["DIST_DOOR_TABLE"]):
                continue
            if not s.los(d["center"], r.c):
                continue
            out.append({
                "objects": [f["id"], d["id"]],
                "detail": "「%s」视线锥内正对餐桌，距离 %.2f m（阈值 %.2f m），用餐区受门口气流直冲"
                          % (d["name"], dd, PARAMS["DIST_DOOR_TABLE"]),
                "measured": round(dd, 2),
            })
    return out or None


def r_din002(s):
    """横梁压餐桌：梁投影带与餐桌矩形相交（行业共识 IC-012）。"""
    tables = _dining_tables(s)
    if not tables:
        return None
    skip = _beam_skip(s, "FS-DIN-002", "餐桌")
    if skip:
        return skip
    if not s.beams:
        return None
    out = []
    for bm in s.beams:
        for f in tables:
            if _beam_hits_rect(bm, f["rect"]):
                out.append({
                    "objects": [f["id"], bm["id"]],
                    "detail": "餐桌的俯视投影与「%s」梁带重叠（梁宽 %.2f m）"
                              % (bm.get("name") or bm["id"], bm["width"]),
                })
    return out or None


def r_stu001(s):
    """书桌背后有靠：书桌背边沿法线方向净空 ≤ GAP_DESK_WALL（行业共识 IC-017）。

    desk 的 heading 语义：坐的人面朝方向（与 sofa 一致），背边为 heading 反方向。
    """
    out = []
    for f in s.of_type("desk"):
        r = f["rect"]
        back = r.back_mid()
        n = mul(heading_vec(r.heading), -1.0)
        gap = clearance_along(s, back, n, max_dist=1.2, skip=(f["id"],))
        if gap > PARAMS["GAP_DESK_WALL"]:
            out.append({
                "objects": [f["id"]],
                "detail": "书桌背面净空 %.2f m，超过靠山阈值 %.2f m"
                          % (gap, PARAMS["GAP_DESK_WALL"]),
                "measured": round(gap, 2),
            })
    return out or None


def r_kit005(s):
    """炉灶背后有靠：灶台操作面反方向净空 ≤ GAP_STOVE_WALL（行业共识 IC-010 炉灶无靠）。

    stove 的 heading 语义：操作面朝向（人站的位置一侧），灶背为 heading 反方向。
    """
    out = []
    for f in s.of_type("stove"):
        r = f["rect"]
        back = r.back_mid()
        n = mul(heading_vec(r.heading), -1.0)
        gap = clearance_along(s, back, n, max_dist=1.2, skip=(f["id"],))
        if gap > PARAMS["GAP_STOVE_WALL"]:
            out.append({
                "objects": [f["id"]],
                "detail": "灶台背面净空 %.2f m，超过靠山阈值 %.2f m（行业共识：炉灶背后宜实墙依靠，忌背空/背窗）"
                          % (gap, PARAMS["GAP_STOVE_WALL"]),
                "measured": round(gap, 2),
            })
    return out or None


def _toilet_doors(s):
    """所有非入户的卫生间门（显式 room_type 优先，降级名称/ID 猜测）。"""
    return [d for d in s.doors if not d["is_entry"] and _is_toilet_door(d)]


def r_kit004(s):
    """灶台邻近卫生间门：距离 < DIST_STOVE_TOILET 且视线通畅。

    人因/卫生依据：卫生间湿度大、带菌气溶胶，灶台是食品加工区，
    就近布置存在食品卫生隐患；文化侧对应「灶厕不相见」的通行讲究。
    """
    out = []
    for st in s.of_type("stove"):
        r = st["rect"]
        for d in _toilet_doors(s):
            dd = min(point_seg_dist(d["center"], p, q) for p, q in r.edges())
            if dd >= PARAMS["DIST_STOVE_TOILET"]:
                continue
            if not s.los(d["center"], r.c):
                continue
            out.append({
                "objects": [st["id"], d["id"]],
                "detail": "灶台距卫生间门仅 %.2f m（阈值 %.2f m），且有视线连通"
                          % (dd, PARAMS["DIST_STOVE_TOILET"]),
                "measured": round(dd, 2),
            })
    return out or None


def r_bed007(s):
    """卫生间门冲床：门距床 < DIST_TOILET_BED，门视线锥罩住床，视线通畅。"""
    out = []
    for f in s.of_type("bed"):
        r = f["rect"]
        for d in _toilet_doors(s):
            dd = min(point_seg_dist(d["center"], p, q) for p, q in r.edges())
            if dd >= PARAMS["DIST_TOILET_BED"]:
                continue
            if not cone_hits_rect(d["center"], heading_of(d["normal"]),
                                  PARAMS["ANGLE_DOOR_FAN"], r, PARAMS["DIST_TOILET_BED"]):
                continue
            if not s.los(d["center"], r.c):
                continue
            out.append({
                "objects": [f["id"], d["id"]],
                "detail": "卫生间门距床 %.2f m（阈值 %.2f m），开门视线锥内可见卧床"
                          % (dd, PARAMS["DIST_TOILET_BED"]),
                "measured": round(dd, 2),
            })
    return out or None


# ---------------------------------------------------------------- 规则元数据

RULES = [
    ("FS-BED-001", "床头靠实墙", "bedroom", "high", r_bed001,
     "将 {object_id} 床头旋转至紧邻实墙，贴合 0.05 m 以内。",
     "床头悬空或靠窗。传统居住观念认为床头缺乏实墙依靠则缺乏安全感；环境心理角度，贴实墙入睡的确定感更高。"),
    ("FS-BED-002", "床不对门（门冲床）", "bedroom", "high", r_bed002,
     "旋转床位避开开门视线锥，或加门帘遮挡。",
     "床正对房门，开门视线直及卧床。传统安床忌讳门冲；隐私角度，卧床处于开门视线内影响休息安全感。"),
    ("FS-BED-003", "床不对镜", "bedroom", "medium", r_bed003,
     "调整镜面朝向，或改用衣柜翻门镜。",
     "镜面正对床。传统认为镜对床为忌；现代解释为夜间反光与突发视像易造成惊扰。"),
    ("FS-BED-004", "横梁压床", "bedroom", "high", r_bed004,
     "将床移出梁投影带；无法避开时用吊顶弱化。",
     "床位于横梁投影带内。传统称「横梁压顶」为忌；对应心理压迫感与净高局促。"),
    ("FS-BED-005", "床头不靠窗", "bedroom", "high", r_bed005,
     "床头旋转至紧邻实墙，避开窗墙。",
     "床头贴靠窗墙。窗墙缺乏实体依靠，且温湿度与光线波动大。"),
    ("FS-BED-006", "床侧通道", "bedroom", "low", r_bed006,
     "调整相邻家具，为床侧留出下床通道（建议 ≥ 0.76 m）。",
     "床两侧均无下床通道。人因上影响下床与整理床铺；传统布局观念同样要求「床边有路」。"),
    ("FS-ENT-001", "大门对卫生间门", "entrance", "high", r_ent001,
     "卫生间常闭门，或加设玄关隔断/门帘。",
     "大门直对卫生间门。传统认为秽气之门与大门相对为忌；环境心理角度，开门即见卫生间也影响来访观感与私密感。"),
    ("FS-ENT-002", "开门见灶", "entrance", "medium", r_ent002,
     "在入口与灶台之间增加隔断，或调整橱柜使灶台移出视线锥。",
     "入门视线直达灶台。通行阳宅口诀「开门见灶，钱财多耗」；居住体验上，来客视线直及烹饪区影响操作私密性。"),
    ("FS-ENT-003", "穿堂煞（大门直对阳台/大窗）", "entrance", "medium", r_ent003,
     "入门处增加玄关柜/屏风，可在门内 1.2–1.8 m 处生成鞋柜。",
     "大门与阳台/大窗直通。传统称「穿心杀」，认为气流直进直出、不聚；建筑环境角度对应通风短路、私密性差。"),
    ("FS-GEN-001", "内门对冲（门对门）", "general", "medium", r_gen001,
     "错位开门或加隔断；装修期可考虑改门位。",
     "内门两两相对。传统有「三门莫相对」之说；对应视线贯通与私密性干扰。"),
    ("FS-GEN-002", "镜面对大门", "general", "medium", r_gen002,
     "玄关镜侧移，或改为不直对大门的角度。",
     "玄关镜正对大门。传统忌镜冲门；对应入门眩光与惊扰。"),
    ("FS-GEN-003", "主通道净宽", "general", "medium", r_gen003,
     "移出或收窄侵占通道的家具，并按通道实际去向核对净宽下限（0.90 m 为筛查参数：通往厨卫贮藏 ≥ 0.90 m，通往卧室/起居室须 ≥ 1.00 m，入口处 ≥ 1.10 m）。",
     "主通道净宽不足。GB 55038-2025 要求通往卧室/起居室过道净宽 ≥ 1.00 m、通往厨卫 ≥ 0.90 m。"),
    ("FS-GEN-004", "窗前遮光", "general", "low", r_gen004,
     "高家具移离窗前，采光面留空。",
     "高家具遮挡窗前采光面。传统讲「明堂开阔、纳气」；现代对应日照与采光质量下降。"),
    ("FS-GEN-005", "门通行净宽分级", "general", "medium", r_gen005,
     "换门或调整门洞（改洞口需结构复核），使户门 ≥ 0.90 m、卧室门 ≥ 0.80 m、厨卫门 ≥ 0.70 m。",
     "门通行净宽不足。GB 55038-2025（全文强制）4.1.14：户门通行净宽 ≥ 0.90 m、卧室门 ≥ 0.80 m、厨房门与卫生间门 ≥ 0.70 m。"),
    ("FS-KIT-001", "灶台-水槽间距过近（「水火不相冲」几何转译）", "kitchen", "high", r_kit001,
     "拉开灶台与水槽间距至 ≥ 0.60 m，或中间插入操作台。",
     "灶台与水槽间距过近。传统有「水火不相冲」之说；操作安全上，油溅遇水、动线交叉也确实不利。"),
    ("FS-KIT-002", "灶台背门", "kitchen", "medium", r_kit002,
     "灶台沿台面移离门侧 ≥ 0.90 m。",
     "灶台紧邻门侧，背后有人走动。传统忌灶后无靠/临门；对应安全与操作干扰。"),
    ("FS-KIT-003", "灶台正对厨房门", "kitchen", "low", r_kit003,
     "调整灶台或门向错开。",
     "厨房门视线直对灶台，为「开门见灶」的室内变体（内门暴露度较低，故降级）。"),
    ("FS-LIV-001", "沙发背后有靠", "living", "medium", r_liv001,
     "沙发移靠实墙，或背后加矮柜/书架作为人造靠山。",
     "沙发背后无实墙依靠。传统称「背后有靠」；环境心理学上背后无遮挡的座位安全感较低。"),
    ("FS-LIV-002", "沙发正对大门", "living", "low", r_liv002,
     "沙发朝向偏转 ≥ 30° 或错位摆放。",
     "沙发正对大门，入户视线与气流直冲座位区。传统忌大门直冲座位；对应隐私与干扰。"),
    ("FS-KIT-004", "灶台邻近卫生间门", "kitchen", "medium", r_kit004,
     "卫生间常闭门并加强排风；灶位沿台面移离卫生间门侧 ≥ 2.00 m。",
     "灶台邻近卫生间门。传统讲究「灶厕不相见」；卫生角度，卫生间湿度大且易产生带菌气溶胶，与食品加工区就近布置存在卫生隐患。"),
    ("FS-BED-007", "卫生间门冲床", "bedroom", "high", r_bed007,
     "卫生间常闭门、加强排风，或调整床位/加隔断避开开门视线。",
     "卫生间门正对卧床。传统认为秽气之门冲床为忌；环境角度，卫生间湿气与异味直接影响卧区舒适与卫生。"),
    ("FS-LIV-003", "横梁压沙发", "living", "medium", r_liv003,
     "沙发移出梁投影带；无法避开时吊顶弱化压迫感（吊顶仅改观感，复检仍以投影带无重叠为准）。",
     "沙发位于横梁投影带内。行业共识「横梁压顶」为忌：物理压迫结构带来心理紧张，对应净高局促与压迫感（IC-006）。"),
    ("FS-LIV-004", "明财位受污", "living", "medium", r_liv004,
     "财位候选区域经人工确认后，设隔断遮挡或重新界定区域；保持整洁明亮通风。不得未经确认据此改动厨卫功能。",
     "入户门对角线明财位核心区被厨房/卫生间房间占据。财位为现代民俗候选提示（IC-007），古籍层面无出处；对角线定位为近似算法，候选区域须人工确认。杂物状态需在 3D 视图目视核对。"),
    ("FS-DIN-001", "餐桌对门", "dining", "medium", r_din001,
     "餐桌调整为侧对或背对门；无法移动时在餐桌与门之间设矮柜/屏风/酒柜隔断。",
     "餐桌正对入户门或厨房门。行业共识「直冲煞」为忌：用餐受门口气流直冲与人员走动干扰（IC-011）。"),
    ("FS-DIN-002", "横梁压餐桌", "dining", "medium", r_din002,
     "餐桌移出梁投影带；无法避开时餐厅吊顶隐藏横梁（吊顶仅改观感，复检仍以投影带无重叠为准），照明须核对净高与灯具固定条件。",
     "餐桌位于横梁投影带内。行业共识「横梁压桌」为忌：用餐者心理压迫感，对应净高局促（IC-012）。"),
    ("FS-STU-001", "书桌背后有靠", "study", "medium", r_stu001,
     "书桌移至背靠实墙；无法移动时在坐者实际背后设置稳固防倾倒的收纳设施，保留起身活动空间（「靠」以坐者实际背后为准，不等同桌体背边贴墙）。",
     "书桌背后无依靠。行业共识「书桌无靠」为忌：注意力不集中、思路受干扰（IC-017）；与沙发/床的靠山原则同理。"),
    ("FS-KIT-005", "炉灶背后有靠", "kitchen", "medium", r_kit005,
     "炉灶移至背靠实墙位置；无法移位时按灶具安装条件复核（岛台灶可能符合设备安装条件），以实墙支撑复测为准。",
     "炉灶背后无依靠。行业共识「炉灶无靠」为忌：背后为空或正对窗户（IC-010）；操作安全角度背空易受身后干扰。注意：灶具背后空不自动等于不安全，岛台灶按设备说明另行判定。"),
]

# ---------------------------------------------------------------- 分层化解方法库（v1.4）
# 依据 industry_consensus（铭创设计研发中心资料）：每条禁忌给「根治 + 缓解」两级方案。
# primary 会做对象名模板填充（同 suggestion）；fallback 为静态文本。
# source 指回 evidence-registry.json 的 industry_consensus.entries 条目。
# 未列出的规则（如 FS-GEN-005 国标规则）没有行业共识化解方案，不附加 remedies 字段。

REMEDIES = {
    "FS-ENT-001": ("改造卫生间门向，使其不与大门正对（根治）",
                   ["玄关柜/屏风/隐藏式镜柜作隔断，形成视觉与气流缓冲",
                    "卫生间门口悬挂过膝门帘且平时保持拉上（成本最低）"], "IC-001"),
    "FS-ENT-002": ("厨房与玄关之间设置隔断，将厨房空间独立出来（根治）",
                   ["玻璃推拉门/吧台/半墙隔断",
                    "厨房门改为常闭移门，避免开门视线直通操作区"], "IC-002"),
    "FS-ENT-003": ("大门与阳台/窗户之间设置屏风或玄关柜，让气回旋（根治）",
                   ["实体屏风/通顶柜作缓冲屏障",
                    "阳台窗户安装厚重窗帘，平时拉上作软性隔断"], "IC-004"),
    "FS-GEN-002": ("将镜子调整到不正对大门的位置（根治）",
                   ["镜子装在玄关侧面墙壁或嵌入玄关柜侧面",
                    "隐藏式镜柜：镜子装柜门内侧，使用时再打开"], "IC-003"),
    "FS-GEN-003": ("按通道实际去向核对净宽下限（GB 55038-2025 4.1.13 分级：入口 1.10 / 卧室起居 1.00 / 厨卫贮藏 0.90 m）",
                   ["大型家具（沙发、电视柜）沿墙布置，中央区域保持开阔",
                    "移除通道上的边几、落地灯等障碍物；0.90 m 仅为筛查参数，通卧室/起居的通道须按 1.00 m 以上复核"], "IC-008"),
    "FS-LIV-001": ("移动沙发至背靠实墙（根治）",
                   ["沙发背后设矮柜、书架或屏风作「人造靠山」"], "IC-005"),
    "FS-LIV-003": ("沙发移出梁投影带（根治）",
                   ["整体/局部吊顶将横梁隐藏在天花板内（仅改观感，几何复检仍以投影带无重叠为准）"], "IC-006"),
    "FS-LIV-004": ("财位候选区域由人工确认后，通过隔断重新界定区域（改造前须确认候选区是否确为客厅对角区域）",
                   ["保持候选区域干净、整洁、通风、明亮，避免堆放杂物或重物",
                    "装饰性绿植可作日常陈设（无功效断言），不得据此改动厨卫功能——财位为现代民俗候选提示（IC-007），古籍层面无出处"], "IC-007"),
    "FS-DIN-001": ("餐桌调整为侧对或背对门，从动线上根治",
                   ["餐桌与门之间设矮柜、屏风或酒柜隔断，兼具遮挡与收纳"], "IC-011"),
    "FS-DIN-002": ("餐桌移出梁投影带（根治）",
                   ["餐厅吊顶将横梁隐藏（仅改观感，几何复检仍以投影带无重叠为准）",
                    "照明处理须先核对净高与灯具固定条件，不推荐为转移视觉焦点加装大体积吊灯"], "IC-012"),
    "FS-BED-001": ("将床移动到床头紧靠实墙的位置（项目首选方案；受管线、开关位限制时可采用缓解项）",
                   ["选用高背厚实的床头板",
                    "床头侧设置稳固、防倾倒的隔断柜作视觉屏障（不得占用下床通道净空）"], "IC-013"),
    "FS-BED-003": ("镜子移装到卧室侧面墙壁（根治）",
                   ["利用衣柜门或化妆台柜门内侧安装镜子，平时关闭"], "IC-014"),
    "FS-BED-004": ("调整床位避开横梁正下方（根治）",
                   ["卧室吊顶设计将横梁完全隐藏，顶面保持平整"], "IC-015"),
    "FS-BED-007": ("床位调整为侧对或背对卫生间门（根治）",
                   ["卫生间门口悬挂过膝门帘且常闭",
                    "卫生间加装排风除湿设备并核对给排水密闭性（湿气控制以设备通风除湿为准，绿植仅作陈设）"], "IC-016"),
    "FS-KIT-001": ("炉灶与水槽设为 L 型/U 型布局，操作台作缓冲（根治）",
                   ["炉灶与水槽之间保留操作台面，并核对设备隔热与防溅要求；间距 0.60 m 为项目筛查参数（冰箱五行归属存在现代说法差异，不作为统一共识引用）"], "IC-009"),
    "FS-KIT-005": ("炉灶移至背靠实墙位置（根治）",
                   ["无法移位时核对灶具安装条件（岛台灶/背窗灶须按设备说明与隔热要求复核），以实墙支撑复测为准；窗花/磨砂玻璃仅改观感，不作为支撑或隔热的验收依据"], "IC-010"),
    "FS-STU-001": ("书桌移至背靠实墙的位置（根治）",
                   ["无法移动时在坐者实际背后设置稳固、防倾倒的收纳设施（顶到墙体的柜体/矮墙隔断），保留起身活动空间"], "IC-017"),
}


# ---------------------------------------------------------------- 交底卡
# 把规则映射到装修工序阶段，输出按「可指认、可施工、可验收」组织的交底卡。
# stage 取值：pre_work（动工前） / plumbing（水电） / masonry（泥木吊顶） / acceptance（竣工验收）

RULE_STAGE = {
    "FS-ENT-001": "pre_work", "FS-ENT-003": "masonry",   # 门位/玄关隔断
    "FS-GEN-001": "pre_work",
    "FS-KIT-001": "plumbing", "FS-KIT-002": "plumbing",
    "FS-KIT-003": "plumbing", "FS-KIT-004": "plumbing",
    "FS-BED-007": "plumbing",
    "FS-ENT-002": "masonry", "FS-BED-004": "masonry",    # 隔断/吊顶
    "FS-BED-001": "acceptance", "FS-BED-002": "acceptance",
    "FS-BED-003": "acceptance", "FS-BED-005": "acceptance",
    "FS-BED-006": "acceptance", "FS-GEN-002": "acceptance",
    "FS-GEN-003": "acceptance", "FS-GEN-004": "acceptance",
    "FS-GEN-005": "masonry",   # 换门/改门洞属泥木阶段
    "FS-LIV-001": "acceptance", "FS-LIV-002": "acceptance",
    "FS-LIV-003": "masonry",   # 梁下吊顶属泥木阶段
    "FS-LIV-004": "pre_work",  # 财位功能移位属动工前决策
    "FS-DIN-001": "acceptance",  # 移餐桌/加隔断柜属软装
    "FS-DIN-002": "masonry",   # 餐厅吊顶属泥木阶段
    "FS-STU-001": "acceptance",
    "FS-KIT-005": "plumbing",  # 灶位调整属水电阶段
}

# 每条规则的验收标准（竣工/复检时怎么确认改到位）
RULE_ACCEPT = {
    "FS-BED-001": "复测床头边与实墙间隙 ≤ 0.05 m，墙段长 ≥ 床宽",
    "FS-BED-002": "开门视角下卧床不在 ±30° 视线锥内，或门中心距床 ≥ 2.50 m",
    "FS-BED-003": "镜面法线与镜→床连线夹角 ≥ 30°，或镜床间距 > 4.00 m",
    "FS-BED-004": "床矩形与梁投影带无重叠（吊顶仅改观感，不作验收依据）",
    "FS-BED-005": "床头边贴靠实墙段，与窗墙距离 > 0.05 m",
    "FS-BED-006": "床两侧至少一侧净空 ≥ 0.60 m（人因建议 0.76 m）",
    "FS-ENT-001": "两门中心距 ≥ 3.00 m 或法线夹角 < 160°，或隔断/门帘安装到位",
    "FS-ENT-002": "入户门视线锥内不可见灶台，或隔断安装到位",
    "FS-ENT-003": "玄关柜/屏风安装完成，门→窗视线被阻断",
    "FS-GEN-001": "两门中心距 ≥ 3.00 m 或错位开门，视线不贯通",
    "FS-GEN-002": "镜面法线与镜→门连线夹角 ≥ 30°",
    "FS-GEN-003": "门内通道净宽复测 ≥ 0.90 m",
    "FS-GEN-004": "窗前 0.50 m 采光带内无高于 1.20 m 的家具",
    "FS-GEN-005": "实测各门通行净宽：户门 ≥ 0.90 m、卧室门 ≥ 0.80 m、厨卫门 ≥ 0.70 m",
    "FS-KIT-001": "灶台与水槽最小间距复测 ≥ 0.60 m",
    "FS-KIT-002": "灶台与最近内门边缘距离 ≥ 0.90 m",
    "FS-KIT-003": "厨房门视线锥内不可见灶台",
    "FS-KIT-004": "灶台与卫生间门边缘距离 ≥ 2.00 m，或卫生间常闭+排风改造完成",
    "FS-BED-007": "卫生间门视线锥内不可见卧床，或常闭+排风/隔断改造完成",
    "FS-LIV-001": "沙发背面净空 ≤ 0.15 m，或靠山柜体安装到位",
    "FS-LIV-002": "沙发主朝向与沙发→门连线夹角 ≥ 15°",
    "FS-LIV-003": "沙发矩形与梁投影带无重叠（吊顶仅改观感，不作验收依据）",
    "FS-LIV-004": "明财位核心区（门对角线 45° 端点）不再位于厨卫房间内，或隔断遮挡到位且财位整洁明亮",
    "FS-DIN-001": "开门视角下餐桌不在 ±30° 视线锥内，或门中心距餐桌 ≥ 2.50 m，或隔断柜安装到位",
    "FS-DIN-002": "餐桌矩形与梁投影带无重叠（吊顶仅改观感，不作验收依据）",
    "FS-STU-001": "坐者实际背后为稳固、防倾倒的收纳设施或实墙，桌体背边净空 ≤ 0.15 m（「靠」以坐者实际背后为准，须人工核对坐位）",
    "FS-KIT-005": "灶台背面净空 ≤ 0.15 m 且以实墙支撑复测（磨砂玻璃/窗花仅改观感，不作支撑或隔热的验收依据；岛台灶按设备安装条件另行核对）",
}

STAGE_TITLES = [
    ("pre_work", "动工前交底卡"),
    ("plumbing", "水电阶段交底卡"),
    ("masonry", "泥木/吊顶阶段交底卡"),
    ("acceptance", "竣工验收卡"),
]


def _build_handover_cards(violations, skipped):
    """按工序阶段组织违规为交底卡。文化参考与 warnings 不进卡（另行展示）。"""
    cards = []
    for stage, title in STAGE_TITLES:
        items = []
        for v in violations:
            if RULE_STAGE.get(v["rule_id"]) != stage:
                continue
            items.append({
                "rule_id": v["rule_id"],
                "name": v["name"],
                "severity": v["severity"],
                "objects": v["objects"],
                "object_labels": v["object_labels"],
                "what": v["detail"] or v["violation_text"],
                "action": v["suggestion"],
                "accept": RULE_ACCEPT.get(v["rule_id"], "调整后复检本条规则通过"),
            })
        skips = [k for k in skipped if RULE_STAGE.get(k["rule_id"]) == stage]
        if items or skips:
            cards.append({"stage": stage, "title": title, "items": items,
                          "skipped": skips})
    return cards


# ---------------------------------------------------------------- 主流程

def wall_label(s, w):
    """把墙 ID 变成「北墙 / 南窗 / 隔墙」这类用户看得懂的名字。"""
    a, b = w["a"], w["b"]
    horizontal = abs(a[1] - b[1]) < 1e-6
    ys = [p[1] for p in (a, b)]
    xs = [p[0] for p in (a, b)]
    all_ys = [p[1] for ww in s.walls for p in (ww["a"], ww["b"])]
    all_xs = [p[0] for ww in s.walls for p in (ww["a"], ww["b"])]
    kind = "窗" if w["is_window"] else "墙"
    if horizontal:
        if abs(max(ys) - max(all_ys)) < 1e-6:
            return "北" + kind
        if abs(min(ys) - min(all_ys)) < 1e-6:
            return "南" + kind
        return "东西向隔" + kind
    if abs(max(xs) - max(all_xs)) < 1e-6:
        return "东" + kind
    if abs(min(xs) - min(all_xs)) < 1e-6:
        return "西" + kind
    return "南北向隔" + kind


def _fill(template, labels):
    """把 {object_id} / {wall_id} 替换成用户看得懂的中文名。

    这一步放在 L1 而不是 L3，是因为 L3 只应该做「语气与结构」，
    不该再做对象名映射——否则每换一个表达层都要重新对一遍 ID。
    """
    if not template:
        return template
    out = template
    if labels:
        out = out.replace("{object_id}", labels[0])
    if len(labels) > 1:
        out = out.replace("{wall_id}", labels[1])
    return out


def _label_of(s, o):
    for f in s.furn:
        if f["id"] == o:
            return f["name"]
    for d in s.doors:
        if d["id"] == o:
            return d["name"]
    for w in s.walls:
        if w["id"] == o:
            return wall_label(s, w)
    for b in s.beams:
        if b["id"] == o:
            return b.get("name") or o
    return ""


def run(scene_path, only=None, include_low=True, culture=False):
    data = json.loads(Path(scene_path).read_text(encoding="utf-8"))
    return run_data(data, only=only, include_low=include_low, culture=culture)


def run_data(data, only=None, include_low=True, culture=False):
    """In-memory API for websites; missing collections remain unknown, not empty."""
    if not isinstance(data, dict):
        raise ValueError("场景必须是 JSON 对象")
    if not isinstance(data.get("meta", {}), dict):
        raise ValueError("meta 必须是对象")
    if data.get("meta", {}).get("unit", "m") != "m":
        raise ValueError("坐标单位必须为 m；请先转换为米")
    def finite(value):
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
            raise ValueError("坐标、尺寸和角度必须为有限数值")
    def point(value):
        if not isinstance(value, list) or len(value) != 2:
            raise ValueError("坐标必须为 [x, y]")
        for v in value: finite(v)
    ids = set()
    for key in ("walls", "doors", "beams", "furniture", "rooms"):
        if key not in data: continue
        if not isinstance(data[key], list): raise ValueError(key + " 必须为数组")
        for item in data[key]:
            if not isinstance(item, dict): raise ValueError(key + " 中的对象格式错误")
            oid = item.get("id")
            if not isinstance(oid, str) or not oid or oid in ids:
                raise ValueError("对象 id 必须为唯一非空字符串")
            ids.add(oid)
            if key in ("walls", "beams"):
                point(item.get("a")); point(item.get("b"))
                if item["a"] == item["b"]: raise ValueError("线段端点不能重合")
            if key == "doors":
                point(item.get("center")); point(item.get("normal"))
                if item["normal"] == [0, 0]: raise ValueError("门法向量不能为零")
            if key in ("furniture", "rooms"):
                rect = item.get("rect")
                if not isinstance(rect, dict): raise ValueError("缺少 rect")
                for field in ("cx", "cy", "len", "wid", "heading"): finite(rect.get(field))
                if rect["len"] <= 0 or rect["wid"] <= 0: raise ValueError("矩形尺寸必须为正")
            for field in ("height", "width"):
                if field in item:
                    finite(item[field])
                    if item[field] <= 0: raise ValueError("高度和宽度必须为正")
    known = {r[0] for r in RULES}
    if only is not None and set(only) - known:
        raise ValueError("未知规则 ID: " + ", ".join(sorted(set(only) - known)))
    s = Scene(data)
    violations, passed, skipped, warnings = [], [], [], []

    if not s.has_entry_marked():
        warnings.append("场景未确认入户门 is_entry，相关规则待确认，不默认选择第一扇门。")

    selected = [r for r in RULES if (only is None or r[0] in only) and (include_low or r[3] != "low")]
    dependencies = {
        "FS-BED-001": ("walls", "furniture"),
        "FS-BED-003": ("walls", "furniture"),
        "FS-BED-004": ("beams", "furniture"),
        "FS-BED-005": ("walls", "furniture"),
        "FS-BED-006": ("walls", "furniture"),
        "FS-GEN-004": ("walls", "furniture"),
        "FS-GEN-005": ("doors",),
        "FS-KIT-001": ("furniture",),
        "FS-LIV-001": ("walls", "furniture"),
        "FS-LIV-003": ("beams", "furniture"),
        "FS-LIV-004": ("doors", "rooms"),
        "FS-DIN-001": ("doors", "furniture"),
        "FS-DIN-002": ("beams", "furniture"),
        "FS-STU-001": ("walls", "furniture"),
        "FS-KIT-005": ("walls", "furniture"),
    }
    for rid, name, cat, sev, fn, suggestion, vtext in selected:
        # All current rules except beam/furniture projection (scale invariant)
        # use metric distances, search radii or clearance tolerances.
        # Estimated coordinates cannot establish those thresholds.
        meta = data.get("meta", {})
        scale = meta.get("scale", {})
        scale_status = scale.get("status") if isinstance(scale, dict) else None
        if rid not in ("FS-BED-004", "FS-LIV-003", "FS-DIN-002") and (
                meta.get("scale_estimated") is True or
                scale_status in ("estimated", "relative", "unknown", "pending")):
            skipped.append({"rule_id": rid, "name": name,
                            "reason": "实际比例未确认，无法核对米制距离或净宽阈值；请先标定并复核图纸尺寸"})
            continue
        if rid in {"FS-ENT-001", "FS-ENT-002", "FS-ENT-003", "FS-GEN-002", "FS-LIV-002", "FS-LIV-004"} and not s.has_entry_marked():
            skipped.append({"rule_id": rid, "name": name,
                            "reason": "入户门未确认，请在户型图标注实际入户门后复检"})
            continue
        if meta.get("door_directions_confirmed") is False and "doors" in dependencies.get(rid, ("walls", "doors", "furniture")):
            skipped.append({"rule_id": rid, "name": name,
                            "reason": "识图草稿的门开向及门类别未校对，不能据此判断门冲、通行或门宽类别"})
            continue
        missing = [key for key in dependencies.get(rid, ("walls", "doors", "furniture")) if key not in data]
        if missing:
            skipped.append({"rule_id": rid, "name": name, "reason": "缺少字段：" + ", ".join(missing)})
            continue
        try:
            res = fn(s)
        except Exception as e:  # 缺字段等情况如实记录，不静默通过
            skipped.append({"rule_id": rid, "name": name,
                            "reason": "%s: %s" % (type(e).__name__, e)})
            continue
        if isinstance(res, tuple) and len(res) == 2 and res[0] == "SKIP":
            # 显式跳过：数据缺失，绝不能与"通过"混淆
            skipped.append({"rule_id": rid, "name": name, "reason": res[1]})
            continue
        if res is None:
            passed.append({"rule_id": rid, "name": name})
            continue
        items = res if isinstance(res, list) else [res]  # 多实例违规
        for res_i in items:
            objs = res_i.get("objects", [])
            label = [_label_of(s, o) or o for o in objs]
            item = {
                "rule_id": rid,
                "name": name,
                "category": cat,
                "severity": sev,
                "objects": objs,
                "object_labels": label,
                "violation_text": vtext,
                "suggestion": _fill(suggestion, label),
                "detail": res_i.get("detail", ""),
                "measured": res_i.get("measured"),
                "measurements": res_i.get("measurements", []),
            }
            rem = REMEDIES.get(rid)
            if rem:
                # 分层化解：primary 根治（可模板填充），fallback 缓解（静态文本）。
                # source 指回 evidence-registry 的 industry_consensus 条目。
                item["remedies"] = {
                    "primary": _fill(rem[0], label),
                    "fallback": list(rem[1]),
                    "source": "industry_consensus:%s" % rem[2],
                }
            violations.append(item)

    violations.sort(key=lambda v: (SEVERITY_ORDER.get(v["severity"], 9), v["rule_id"]))
    counts = {"high": 0, "medium": 0, "low": 0}
    for v in violations:
        counts[v["severity"]] = counts.get(v["severity"], 0) + 1

    # 文化参考层：与 violations 完全隔离，不参与上面的任何计数。
    if culture:
        culture_ref = minggua.check_owner(data.get("meta", {}).get("owner"), s)
        culture_ref["region"] = region.check_region(data.get("meta", {}).get("region"))
    else:
        culture_ref = {
            "enabled": False,
            "reason": "文化参考模块未启用（默认关闭，加 --culture 开启）。",
        }

    result = {
        "scene": data.get("meta", {}).get("name", "未命名户型"),
        "rule_version": "v1.4",
        "rule_count": len(selected),
        "summary": {
            "violations": len(violations),
            "violated_rules": len({v["rule_id"] for v in violations}),
            "by_severity": counts,
            "passed": len(passed),
            "skipped": len(skipped),
        },
        "violations": violations,
        "passed_rules": passed,
        "skipped": skipped,
        "warnings": warnings,
        "handover_cards": _build_handover_cards(violations, skipped),
        "culture_reference": culture_ref,
    }
    from reasoning import explain
    result["reasoning"] = explain(result)
    return result


def to_md(r):
    L = []
    L.append("# 风水布局审查结果 · %s" % r["scene"])
    L.append("")
    s = r["summary"]
    L.append("共检查 %d 条规则：**%d 条需要调整**（高 %d / 中 %d / 低 %d），%d 条通过%s。"
             % (r["rule_count"], s["violations"], s["by_severity"].get("high", 0),
                s["by_severity"].get("medium", 0), s["by_severity"].get("low", 0),
                s["passed"],
                "，%d 条因数据缺失未能判定" % s["skipped"] if s["skipped"] else ""))
    L.append("")
    for wmsg in r.get("warnings", []):
        L.append("> ⚠️ %s" % wmsg)
        L.append("")
    if not r["violations"]:
        L.append("未发现需要调整的布局。")
    for v in r["violations"]:
        mark = {"high": "🔴", "medium": "🟠", "low": "🟡"}.get(v["severity"], "•")
        L.append("## %s %s %s" % (mark, v["rule_id"], v["name"]))
        L.append("")
        L.append("- **现状**：%s" % (v["detail"] or v["violation_text"]))
        L.append("- **建议**：%s" % v["suggestion"])
        rem = v.get("remedies")
        if rem:
            L.append("- **根治方案**：%s" % rem["primary"])
            L.append("- **缓解方案**（无法移动时的替代）：%s" % "；".join(rem["fallback"]))
        L.append("")
    if r["skipped"]:
        L.append("## 未能判定")
        L.append("")
        for k in r["skipped"]:
            L.append("- %s %s：%s" % (k["rule_id"], k["name"], k["reason"]))

    # 交底卡：按施工工序组织，满足「可指认、可施工、可验收」
    if r.get("handover_cards"):
        L.append("")
        L.append("---")
        L.append("")
        L.append("## 装修工序交底卡")
        for card in r["handover_cards"]:
            L.append("")
            L.append("### %s" % card["title"])
            for it in card["items"]:
                mark = {"high": "🔴", "medium": "🟠", "low": "🟡"}.get(it["severity"], "•")
                L.append("")
                L.append("- %s **%s %s**" % (mark, it["rule_id"], it["name"]))
                L.append("  - 现状：%s" % it["what"])
                L.append("  - 施工动作：%s" % it["action"])
                L.append("  - 验收标准：%s" % it["accept"])
            for k in card.get("skipped", []):
                L.append("- ⚪ 未能判定：%s %s（%s）" % (k["rule_id"], k["name"], k["reason"]))

    # 文化参考单独成段，与上面的空间判定用分隔线隔开。
    c = r.get("culture_reference") or {}
    if c.get("enabled") and c.get("available"):
        L.append("")
        L.append("---")
        L.append("")
        L.append("> 以下为文化参考，与上方空间判定无关，不参与检查计数。")
        L.append("")
        L.append("## 文化参考 · 八宅派命卦")
        L.append("")
        L.append(c["text"])
        L.append("")
        L.append("- 命卦：%s（%s）" % (c["ming_gua"]["name"], c["ming_gua"]["group"]))
        L.append("- 宅向：坐%s朝%s（%s宅，%s）"
                 % (c["house"]["sitting"], c["house"]["facing"],
                    c["house"]["gua"], c["house"]["group"]))
        if c["owner"].get("note"):
            L.append("- 说明：%s" % c["owner"]["note"])
        L.append("")
        L.append("<details><summary>本段局限</summary>")
        L.append("")
        for x in c["limits"]:
            L.append("- %s" % x)
        L.append("")
        L.append("</details>")
    elif c.get("enabled"):
        L.append("")
        L.append("## 文化参考 · 未生成")
        L.append("")
        L.append("原因：%s" % c.get("reason", "未知"))

    # 地域文化参考（同样只在 culture 启用时输出，独立小节）
    rg = c.get("region") or {}
    if rg.get("enabled"):
        L.append("")
        L.append("---")
        L.append("")
        L.append("## 文化参考 · 地域五行（%s）" % (rg.get("region") or "未识别"))
        L.append("")
        if rg.get("available"):
            L.append(rg["text"])
            L.append("")
            L.append("> 建议色系：%s；意象参考：%s" % ("、".join(rg["palette"]), "、".join(rg["imagery"])))
        else:
            L.append("原因：%s" % rg.get("reason", "未知"))
        L.append("")
        L.append("<details><summary>本段局限</summary>")
        L.append("")
        for x in rg.get("limits", []):
            L.append("- %s" % x)
        L.append("")
        L.append("</details>")
    return "\n".join(L)


def main():
    ap = argparse.ArgumentParser(description="风水审查 L1 几何判定引擎")
    ap.add_argument("--scene", help="场景 JSON 路径")
    ap.add_argument("--out", help="输出文件路径（默认打印到 stdout）")
    ap.add_argument("--format", default="json", choices=["json", "md"], help="输出格式")
    ap.add_argument("--only", help="只跑指定规则，逗号分隔，如 FS-BED-001,FS-KIT-001")
    ap.add_argument("--no-low", action="store_true", help="跳过 low 严重度规则")
    ap.add_argument("--culture", action="store_true",
                    help="启用八宅派命卦文化参考（独立模块，不进入违规统计，需 meta.owner）")
    ap.add_argument("--list", action="store_true", help="列出全部规则")
    args = ap.parse_args()

    if args.list:
        for rid, name, cat, sev, *_ in RULES:
            print("%-12s %-28s %-9s %s" % (rid, name, cat, sev))
        return 0

    if not args.scene:
        ap.error("需要 --scene 参数（或用 --list 查看规则）")

    only = set(x.strip() for x in args.only.split(",")) if args.only else None
    try:
        r = run(args.scene, only=only, include_low=not args.no_low, culture=args.culture)
    except (ValueError, OSError) as exc:
        ap.error(str(exc))
    text = to_md(r) if args.format == "md" else json.dumps(r, ensure_ascii=False, indent=2)

    if args.out:
        Path(args.out).write_text(text, encoding="utf-8")
        print("已写入 %s" % args.out)
    else:
        print(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
