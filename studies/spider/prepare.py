"""Build the study dataset from an extracted Spider release (CC BY-SA 4.0, not committed).

python prepare.py <dir with dev.json and database/> <out.jsonl>
"""
import json
import random
import sqlite3
import sys
from contextlib import closing
from pathlib import Path

SIZE, SEED = 400, 7


def schema(database: Path) -> str:
    with closing(sqlite3.connect(f"{database.resolve().as_uri()}?mode=ro", uri=True)) as db:
        rows = db.execute("SELECT sql FROM sqlite_master WHERE type = 'table' AND sql NOT NULL")
        return "\n".join(f"{sql.strip()};" for (sql,) in rows)


def main(spider: Path, out: Path) -> None:
    dev = json.loads((spider / "dev.json").read_text(encoding="utf-8"))
    with out.open("w", encoding="utf-8") as handle:
        for index in random.Random(SEED).sample(range(len(dev)), SIZE):
            item, db_id = dev[index], dev[index]["db_id"]
            row = {
                "question": item["question"],
                "context": schema(spider / "database" / db_id / f"{db_id}.sqlite"),
                "expected_answer": item["query"],
                "db_id": db_id,
                "spider_index": str(index),
            }
            handle.write(json.dumps(row) + "\n")


if __name__ == "__main__":
    main(Path(sys.argv[1]), Path(sys.argv[2]))
