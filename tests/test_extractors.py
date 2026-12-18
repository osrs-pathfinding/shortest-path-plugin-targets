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
