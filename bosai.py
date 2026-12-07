"""気象庁の防災情報XMLフィードを検索するコマンド。"""
import argparse
from datetime import datetime, timezone, timedelta
import sys
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET

FEED = "https://www.data.jma.go.jp/developer/xml/feed/extra.xml"
ATOM = {"a": "http://www.w3.org/2005/Atom"}
JST = timezone(timedelta(hours=9))


def main():
    parser = argparse.ArgumentParser(description="気象庁の高頻度フィードをキーワードで検索")
    parser.add_argument("keyword", nargs="?", default="", help="地域名などの検索語（例: 大分県）")
    parser.add_argument("--limit", type=int, default=10, help="表示件数（初期値: 10）")
    args = parser.parse_args()
    if args.limit < 1:
        parser.error("--limit は1以上を指定してください")
    try:
        request = urllib.request.Request(FEED, headers={"User-Agent": "bosai-feed/0.1"})
        with urllib.request.urlopen(request, timeout=20) as response:
            root = ET.fromstring(response.read())
    except (urllib.error.URLError, TimeoutError, ET.ParseError, OSError) as exc:
        print(f"フィードの取得または解析に失敗しました: {exc}", file=sys.stderr)
        return 1

    print("気象庁 防災情報XML 高頻度フィード")
    print("フィード更新:", root.findtext("a:updated", default="不明", namespaces=ATOM))
    print("掲載中の発表履歴です。現在の警報発表状況は気象庁の公式ページで確認してください。")
    count = 0
    for entry in root.findall("a:entry", ATOM):
        title = entry.findtext("a:title", default="", namespaces=ATOM)
        content = entry.findtext("a:content", default="", namespaces=ATOM)
        author = entry.findtext("a:author/a:name", default="", namespaces=ATOM)
        if args.keyword and args.keyword.casefold() not in (title + content + author).casefold():
            continue
        updated = entry.findtext("a:updated", default="", namespaces=ATOM)
        try:
            updated = datetime.fromisoformat(updated.replace("Z", "+00:00")).astimezone(JST).strftime("%Y-%m-%d %H:%M JST")
        except ValueError:
            pass
        link = entry.find("a:link", ATOM)
        print(f"\n{updated}  {title}  {author}\n{content}\n{link.get('href', '') if link is not None else ''}")
        count += 1
        if count >= args.limit:
            break
    if not count:
        print("該当する掲載情報はありません。検索語を変えるか公式ページを確認してください。")
    print("\n出典: 気象庁 https://www.data.jma.go.jp/developer/xml/feed/extra.xml")
    print("現在の防災情報: https://www.jma.go.jp/bosai/")
    return 0


if __name__ == "__main__":
    sys.exit(main())
