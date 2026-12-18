import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

from extractors import worldpoint  # noqa: E402


def test_worldpoint_literals(tmp_path):
    src = tmp_path / "src" / "main" / "java" / "A.java"
    src.parent.mkdir(parents=True)
    src.write_text(
        "class A {\n"
        "  WorldPoint a = new WorldPoint(3222, 3218, 0);\n"
        "  WorldPoint b = new WorldPoint( 1, 2,\n 3 );\n"
        "  WorldPoint c = new WorldPoint(x, 2, 0);\n"
        "  Zone z = new Zone(new WorldPoint(5, 5, 0), new WorldPoint(6, 6, 0));\n"
        "  Step s = new NpcStep(this, 12, new WorldPoint(7, 8, 0), \"Talk (to) him\");\n"
        "}\n")
    kotlin = tmp_path / "B.kt"
    kotlin.write_text("val p = WorldPoint(10, 20, 1)\n")
    test = tmp_path / "src" / "test" / "java" / "T.java"
    test.parent.mkdir(parents=True)
    test.write_text("new WorldPoint(9, 9, 9)\n")

    found = sorted((t.x, t.y, t.z, t.file, t.line, t.context) for t in worldpoint.extract(tmp_path, {}))
    assert found == [
        (1, 2, 3, "src/main/java/A.java", 3, ""),
        (7, 8, 0, "src/main/java/A.java", 7, "NpcStep"),
        (10, 20, 1, "B.kt", 1, ""),
        (3222, 3218, 0, "src/main/java/A.java", 2, ""),
    ]


def test_json_objects_lists_and_packed(tmp_path):
    from extractors import json as json_extractor

    data = tmp_path / "data"
    data.mkdir()
    (data / "places.json").write_text(
        '[{"name": "Bank", "x": 3208, "y": 3220, "plane": 2},\n'
        ' {"id": "hut", "plane": 1, "worldPoint": {"x": 10, "y": 20}},\n'
        ' {"name": "No plane", "x": 5, "y": 6}]\n')
    (data / "guide.json").write_text(
        '{"steps": [{"destination": {"name": "Draynor", "points": [[3103, 3265, 0]]},'
        ' "target": {"name": "Spread", "scattered": true, "points": [[1, 1, 0]]},'
        ' "sellers": [{"points": [[2, 2, 0]]}],'
        ' "spawns": [{"name": "Two", "points": [[3, 3, 0], [4, 4, 0]]}]}]}')
    (data / "packed.json").write_text('{"_comment": "x", "goblin": [%d]}' % (3222 | 3218 << 15 | 1 << 30))

    def run(spec):
        return sorted((t.x, t.y, t.z, t.context) for t in json_extractor.extract(tmp_path, {"json": [spec]}))

    assert run({"files": ["data/places.json"]}) == [
        (5, 6, 0, "No plane"), (10, 20, 1, "hut"), (3208, 3220, 2, "Bank")]
    assert run({"files": ["data/guide.json"], "within": ["destination", "target", "spawns"],
                "skip_if": ["scattered"], "point_lists": ["points"], "max_points": 1}) == [
        (3103, 3265, 0, "Draynor")]
    assert run({"files": ["data/packed.json"], "packed": True}) == [(3222, 3218, 1, "goblin")]


def test_pattern(tmp_path):
    from extractors import pattern

    (tmp_path / "banks.tsv").write_text("# x y plane\tname\n3269 3164 0\tAl Kharid\n3208 3220 2\tLumbridge\n")
    (tmp_path / "Master.java").write_text('  TURAEL("Turael", "turael", 2931, 3536),\n')
    config = {"pattern": [
        {"files": ["banks.tsv"], "regex": r"^(?P<x>\d+) (?P<y>\d+) (?P<z>\d+)\t(?P<label>.*)"},
        {"files": ["*.java"], "regex": r'\("(?P<label>[^"]+)", "[^"]+", (?P<x>\d+), (?P<y>\d+)\)'},
    ]}
    found = sorted((t.x, t.y, t.z, t.file, t.line, t.context) for t in pattern.extract(tmp_path, config))
    assert found == [
        (2931, 3536, 0, "Master.java", 1, "Turael"),
        (3208, 3220, 2, "banks.tsv", 3, "Lumbridge"),
        (3269, 3164, 0, "banks.tsv", 2, "Al Kharid"),
    ]


def test_slayer_task(tmp_path):
    from extractors import slayer_task

    (tmp_path / "Registry.java").write_text(
        'WorldPoint spectres = saved.getOrDefault("spectres", new WorldPoint(2459, 9791, 0));\n'
        'Map.entry("a", new SlayerTask("Spectres", Collections.singletonList(spectres), locs("x, y")));\n'
        'Map.entry("b", new SlayerTask("Cave bugs", List.of(NpcID.BUG), List.of(\n'
        '    new WorldPoint(3206, 3217, 0), new WorldPoint(2786, 5318, 0)), List.of(), "Info, text"));\n'
        'Map.entry("c", new SlayerTask("Bats", List.of(1), List.of(new WorldPoint(1, 1, 0)), List.of(),\n'
        '    new WorldPoint(2715, 5235, 0)));\n')
    found = [(t.x, t.y, t.z, t.line, t.context)
             for t in slayer_task.extract(tmp_path, {"slayer_task": {"files": ["Registry.java"]}})]
    assert found == [
        (2459, 9791, 0, 2, "Spectres"),
        (2786, 5318, 0, 3, "Cave bugs"),
        (2715, 5235, 0, 5, "Bats"),
    ]
