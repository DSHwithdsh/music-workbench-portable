"""Check both resource sets, including the text on selected rows and action buttons."""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1] / "mwbkit/src/main/resources"


def luminance(value):
    rgb = [int(value[i:i + 2], 16) / 255 for i in (1, 3, 5)]
    return sum(c * (v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4)
               for c, v in zip((0.2126, 0.7152, 0.0722), rgb))


def ratio(a, b):
    low, high = sorted((luminance(a), luminance(b)))
    return (high + 0.05) / (low + 0.05)


def palette(theme):
    colors = json.loads((ROOT / theme / "element/color.json").read_text())["color"]
    tokens = {s["name"]: s["value"] for s in colors}
    assert len(tokens) == len(colors)
    tests = [("on_action", "action")]
    tests += [(fg, bg) for fg in ["ink", "muted", "accent"]
              for bg in ["canvas", "rail", "surface", "tint", "raised"]]
    tests += [(fg, bg) for fg in ["warn", "danger"] for bg in ["canvas", "surface"]]
    pairs = [(ratio(tokens[fg], tokens[bg]), fg, bg) for fg, bg in tests]
    for contrast, fg, bg in pairs:
        assert contrast >= 4.5, (theme, fg, bg, contrast)
    lowest = min(pairs)
    print(f"PASS {theme}: {len(pairs)} text pairs, minimum {lowest[0]:.2f}:1 "
          f"({lowest[1]}/{lowest[2]})")
    return tokens


if __name__ == "__main__":
    assert palette("base").keys() == palette("dark").keys()
