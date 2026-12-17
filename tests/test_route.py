"""Unit tests of the orthogonal router (pure geometry, no project file needed)."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

from vpp_mcp.layout import auto_layout, route_edges  # noqa: E402


def _inside(p, b, pad=0):
    return b[0] + pad < p[0] < b[0] + b[2] - pad and b[1] + pad < p[1] < b[1] + b[3] - pad


def test_routes_are_orthogonal_and_avoid_boxes():
    boxes = [(40, 40, 300, 160), (40, 400, 300, 160), (500, 40, 300, 160), (500, 220, 300, 160), (500, 400, 300, 160)]
    edges = [(0, 1), (0, 2), (1, 4), (2, 3), (0, 4), (3, 4)]
    for rt, (i, j) in zip(route_edges(boxes, edges), edges):
        pts = rt["points"]
        assert not rt.get("straight")
        for a, b in zip(pts, pts[1:]):
            assert a[0] == b[0] or a[1] == b[1], (a, b)
            for k, bx in enumerate(boxes):                  # sample points along every segment
                for t in range(0, 11):
                    q = (a[0] + (b[0] - a[0]) * t / 10, a[1] + (b[1] - a[1]) * t / 10)
                    assert not _inside(q, bx), (i, j, k, q)


def test_end_segments_are_perpendicular_and_long_enough():
    boxes = [(40, 40, 300, 160), (500, 300, 300, 160)]
    (rt,) = route_edges(boxes, [(0, 1)])
    pts, n0, n1 = rt["points"], rt["n0"], rt["n1"]
    d0 = (pts[1][0] - pts[0][0], pts[1][1] - pts[0][1])
    d1 = (pts[-2][0] - pts[-1][0], pts[-2][1] - pts[-1][1])
    assert (d0[0] * n0[0] + d0[1] * n0[1]) >= 20 and (d1[0] * n1[0] + d1[1] * n1[1]) >= 20


def test_parallel_edges_get_different_anchors():
    boxes = [(40, 40, 300, 160), (500, 40, 300, 160)]
    r = route_edges(boxes, [(0, 1), (0, 1)])
    assert r[0]["points"][0] != r[1]["points"][0]


def test_caption_box_is_relative_to_first_point_and_wide_enough():
    from vpp_mcp.edit import _cap_w, _caption, _first_point
    assert _cap_w("create") >= 75 and _cap_w("use") >= 60          # VP cuts a narrower box to "<<c..."
    cap = _caption((100, 50), 78, 15, p0=(60, 30))
    assert "@x=1;" in cap and "@y=13;" in cap                       # centre (100, 50): x = 100-39-60 = 1, y = 50-7-30 = 13
    assert _first_point("12,34;56,78;") == (12, 34)


def test_hub_with_many_edges_uses_all_sides():
    boxes = [(300, 300, 120, 80)] + [(40 + i * 140, 40 if i % 2 == 0 else 600, 90, 60) for i in range(10)]
    edges = [(0, i + 1) for i in range(10)]
    routes = route_edges(boxes, edges)
    assert not any(r.get("straight") for r in routes)
    for rt in routes:
        pts = rt["points"]
        for a, b in zip(pts, pts[1:]):
            assert a[0] == b[0] or a[1] == b[1]
        for k, bx in enumerate(boxes):
            for a, b in zip(pts, pts[1:]):
                for t in range(11):
                    q = (a[0] + (b[0] - a[0]) * t / 10, a[1] + (b[1] - a[1]) * t / 10)
                    assert not _inside(q, bx), (k, q)


def test_routes_negative_and_top_left_positions_without_clamping():
    boxes = [(-100, -50, 100, 60), (-100, -150, 100, 60)]
    (rt,) = route_edges(boxes, [(0, 1)])
    assert not rt.get("straight")
    pts = rt["points"]
    for a, b in zip(pts, pts[1:]):
        assert a[0] == b[0] or a[1] == b[1]
    for k, bx in enumerate(boxes):
        for a, b in zip(pts, pts[1:]):
            for t in range(11):
                q = (a[0] + (b[0] - a[0]) * t / 10, a[1] + (b[1] - a[1]) * t / 10)
                assert not _inside(q, bx), (k, q)


def test_close_boxes_do_not_clip_neighbors_and_last_leg_is_normal():
    boxes = [(40, 40, 100, 60), (172, 40, 100, 60)]       # 32 px gap (< 34)
    (rt,) = route_edges(boxes, [(0, 1)])
    pts, n0, n1 = rt["points"], rt["n0"], rt["n1"]
    for a, b in zip(pts, pts[1:]):
        assert a[0] == b[0] or a[1] == b[1]
    for k, bx in enumerate(boxes):
        for a, b in zip(pts, pts[1:]):
            for t in range(11):
                q = (a[0] + (b[0] - a[0]) * t / 10, a[1] + (b[1] - a[1]) * t / 10)
                assert not _inside(q, bx), (k, q)
    d0 = (pts[1][0] - pts[0][0], pts[1][1] - pts[0][1])
    d1 = (pts[-2][0] - pts[-1][0], pts[-2][1] - pts[-1][1])
    assert (d0[0] * n0[0] + d0[1] * n0[1]) >= 20
    assert (d1[0] * n1[0] + d1[1] * n1[1]) >= 20


def test_empty_boxes_and_zero_restarts_guards():
    assert route_edges([], []) == []
    fallback = route_edges([], [(0, 1)])
    assert len(fallback) == 1 and fallback[0].get("straight")
    assert auto_layout([(0, 0, 40, 40), (100, 0, 40, 40)], [(0, 1)], restarts=0)
