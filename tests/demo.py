"""Fills a history with made-up clips: python3 tests/demo.py DIR"""
import importlib.util, os, sys, time
from pathlib import Path
os.environ["SATCHEL_DATA"] = sys.argv[1]
spec = importlib.util.spec_from_file_location("satchel", Path(__file__).parent.parent / "recorder/satchel.py")
s = importlib.util.module_from_spec(spec); spec.loader.exec_module(s)
db = s.connect(); now = time.time()
CODE = 'fn main() {\n    let lanes = load("history.db");\n    for lane in lanes {\n        println!("{}", lane.name);\n    }\n}'
LONG = "The ferry leaves at 7:40, so we should be at the pier by 7:15 at the latest. Bring the blue cooler, the spare charger and the printed tickets, because there is no signal once we pass the lighthouse. " * 4
clips = [
 ("iphone", "Flat 4, 18 Marina Road. Ring twice, the bell is slow.", 40), ("iphone", "https://www.example.com/recipes/smoky-jollof-rice", 900),
 ("iphone", "483920", 2400), ("iphone", LONG, 5000), ("iphone", "+234 801 234 5678", 9000), ("iphone", "Oat milk, limes, foil, birthday candles", 90000),
 ("mac", "Can you move the review to Thursday? I’d like Sam to see the numbers first.", 300), ("mac", CODE, 1500),
 ("mac", "#FFA36B", 4000), ("mac", "Q4 budget, final (really)", 7200), ("mac", "sam@example.com", 100000), ("mac", "https://example.org/docs/clipboard-api#security", 180000),
 ("laptop", "sudo pacman -Syu", 8), ("laptop", "Tr0ub4dor&3x", 700), ("laptop", "~/Projects/satchel/app/draw.blood", 3000),
 ("laptop", "git commit -m \"Keep every device's clips apart\"", 6400), ("laptop", "Meeting notes: ship the history first, then images.", 86000)]
for d, t, back in sorted(clips, key=lambda c: -c[2]): s.add(db, d, t, now - back)
db.execute("UPDATE clips SET pinned=1 WHERE text LIKE 'sam@%' OR text LIKE 'Flat 4%'")
s.set_meta(db, "recorder", sys.argv[2] if len(sys.argv) > 2 else 0); s.touch(db)
