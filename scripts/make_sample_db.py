"""Create a small SYNTHETIC database for trying the app without the real data.

    createdb steamdb_sample
    DATABASE_URL=postgresql://localhost/steamdb_sample python scripts/make_sample_db.py

The rows are randomly generated placeholders (a few carry real game titles so
name search has something to find). The numbers are NOT real Steam data.
Use the real Phase 2 database for the demo and for anything you report.
"""
from __future__ import annotations

import datetime as dt
import pathlib
import random
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

from steam_agent import db  # noqa: E402

GENRES = ["Action", "Adventure", "Casual", "Indie", "RPG", "Simulation",
          "Strategy", "Sports", "Racing", "Free To Play"]
CATEGORIES = ["Single-player", "Multi-player", "Co-op", "Online Co-op", "PvP",
              "Steam Achievements", "Steam Cloud", "Full controller support"]
TAGS = ["Farming Sim", "Pixel Graphics", "Roguelike", "Open World", "Turn-Based",
        "Story Rich", "Relaxing", "Crafting", "Fantasy", "Sci-fi", "Puzzle",
        "City Builder", "Life Sim", "Agriculture", "Sandbox", "Difficult",
        "Atmospheric", "Co-op", "Card Game", "Tower Defense"]
LANGUAGES = ["English", "French", "German", "Spanish - Spain", "Japanese",
             "Simplified Chinese", "Portuguese - Brazil", "Russian"]
NAMED = [
    ("Stardew Valley", ["Indie", "RPG", "Simulation"],
     ["Farming Sim", "Pixel Graphics", "Life Sim", "Relaxing", "Crafting", "Agriculture"]),
    ("Middle-earth: Shadow of Mordor", ["Action", "Adventure", "RPG"],
     ["Open World", "Fantasy", "Story Rich"]),
    ("The Lord of the Rings: Return to Moria", ["Action", "Adventure"],
     ["Crafting", "Fantasy", "Co-op"]),
    ("Harvest Fields", ["Indie", "Simulation"],
     ["Farming Sim", "Pixel Graphics", "Life Sim", "Relaxing", "Agriculture"]),
]
WORDS_A = ["Iron", "Silent", "Neon", "Lost", "Crimson", "Tiny", "Star", "Shadow",
           "Golden", "Frozen", "Wild", "Clockwork", "Emerald", "Rogue", "Solar"]
WORDS_B = ["Kingdom", "Tactics", "Harvest", "Frontier", "Legends", "Garden",
           "Odyssey", "Protocol", "Dungeon", "Racers", "Colony", "Tavern", "Empire"]


def main(seed: int = 412, n_games: int = 400) -> None:
    rng = random.Random(seed)
    schema = (pathlib.Path(__file__).resolve().parents[1] / "db" / "schema.sql").read_text()
    statements: list[tuple[str, dict | None]] = [(schema, None)]

    for table, values in (("genre", GENRES), ("category", CATEGORIES),
                          ("tag", TAGS), ("language", LANGUAGES)):
        for value in values:
            statements.append((f"INSERT INTO {table} (name) VALUES (%(v)s)", {"v": value}))
    n_dev = 25
    for i in range(1, n_dev + 1):
        statements.append(("INSERT INTO developer VALUES (%(i)s, %(n)s)",
                           {"i": i, "n": f"Sample Studio {i:02d}"}))
        statements.append(("INSERT INTO publisher VALUES (%(i)s, %(n)s)",
                           {"i": i, "n": f"Sample Publisher {i:02d}"}))

    used: set[str] = set()
    for idx in range(n_games):
        app_id = 1000 + idx * 10
        if idx < len(NAMED):
            name, genres, tags = NAMED[idx]
        else:
            base = name = f"{rng.choice(WORDS_A)} {rng.choice(WORDS_B)}"
            sequel = 2
            while name in used:
                name, sequel = f"{base} {sequel}", sequel + 1
            genres = rng.sample(GENRES, rng.randint(1, 3))
            tags = rng.sample(TAGS, rng.randint(2, 7))
        used.add(name)
        owners_min = rng.choice([0, 20000, 50000, 100000, 500000, 1000000, 5000000])
        total = rng.choice([5, 40, 150, 600, 2500, 12000, 90000])
        positive = int(total * rng.uniform(0.35, 0.99))
        statements.append((
            """INSERT INTO game VALUES (%(app_id)s, %(name)s, %(date)s, %(omin)s, %(omax)s,
               %(ccu)s, 0, %(price)s, 0, %(dlc)s, TRUE, %(mac)s, %(linux)s, %(meta)s,
               %(pos)s, %(neg)s, %(ach)s, %(rec)s, %(avg)s, %(med)s)""",
            {"app_id": app_id, "name": name,
             "date": dt.date(2012, 1, 1) + dt.timedelta(days=rng.randint(0, 5300)),
             "omin": owners_min, "omax": max(owners_min * 2, 20000),
             "ccu": rng.randint(0, 30000),
             "price": rng.choice([0, 4.99, 9.99, 14.99, 19.99, 29.99, 59.99]),
             "dlc": rng.randint(0, 6), "mac": rng.random() < 0.4,
             "linux": rng.random() < 0.3, "meta": rng.choice([0, 0, 62, 74, 81, 90]),
             "pos": positive, "neg": total - positive, "ach": rng.randint(0, 80),
             "rec": positive // 2, "avg": rng.randint(0, 4000), "med": rng.randint(0, 2500)},
        ))
        p = {"a": app_id}
        statements.append(("INSERT INTO develops VALUES (%(a)s, %(d)s)",
                           {**p, "d": rng.randint(1, n_dev)}))
        statements.append(("INSERT INTO publishes VALUES (%(a)s, %(d)s)",
                           {**p, "d": rng.randint(1, n_dev)}))
        for g in genres:
            statements.append(("INSERT INTO has_genre VALUES (%(a)s, %(v)s)", {**p, "v": g}))
        for t in tags:
            statements.append(("INSERT INTO has_tag VALUES (%(a)s, %(v)s)", {**p, "v": t}))
        for c in rng.sample(CATEGORIES, rng.randint(1, 4)):
            statements.append(("INSERT INTO has_category VALUES (%(a)s, %(v)s)", {**p, "v": c}))
        for lang in ["English"] + rng.sample(LANGUAGES[1:], rng.randint(0, 3)):
            statements.append(("INSERT INTO supports VALUES (%(a)s, %(v)s, %(f)s)",
                               {**p, "v": lang, "f": rng.random() < 0.5}))

    db.run_write(statements)
    print(f"Created synthetic sample database with {n_games} games.")


if __name__ == "__main__":
    main()
