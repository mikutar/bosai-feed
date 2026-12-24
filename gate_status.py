"""Read-only, offline inspection of the experimental earthquake detail gate."""
import argparse
from contextlib import closing
from pathlib import Path
import sqlite3


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("ledger", type=Path)
    path = parser.parse_args().ledger
    try:
        with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
            row = db.execute("SELECT pending,until_s,last_s FROM gate WHERE id=1").fetchone()
            if not row or any(type(x) is not int or x < 0 for x in row) or row[0] not in (0, 1):
                raise ValueError()
    except (ValueError, OSError, sqlite3.Error):
        print("台帳を確認できません。詳細は未確認。取得を再開しないでください。")
        return 2
    if row[0]:
        print("未完了の取得予約があります。実行中か異常終了かは判別できません。詳細は未確認。")
        return 1
    print("未完了の予約はありません。取得可否・観測の有無は判定していません。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
