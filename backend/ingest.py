"""Build a local SQLite search index from the supplied YML/XML feed."""

from __future__ import annotations

import argparse
from collections import Counter
from pathlib import Path
import re
import sqlite3
import unicodedata
import xml.etree.ElementTree as ET


ROOT = Path(__file__).resolve().parents[1]
DEFAULT_FEED = ROOT / "Mindbox.yml.gz.xml"
DEFAULT_DB = ROOT / "data" / "catalog.sqlite"
TOKEN_RE = re.compile(r"[a-zа-я0-9]+", re.IGNORECASE)


def normalize(value: str) -> str:
    value = unicodedata.normalize("NFKC", value).casefold().replace("ё", "е")
    return " ".join(TOKEN_RE.findall(value))


def build_index(feed_path: Path, db_path: Path) -> int:
    if not feed_path.is_file():
        raise FileNotFoundError(f"Feed not found: {feed_path}")

    db_path.parent.mkdir(parents=True, exist_ok=True)
    temporary = db_path.with_name(db_path.name + ".building")
    temporary.unlink(missing_ok=True)
    db = sqlite3.connect(temporary)
    db.execute("PRAGMA journal_mode=OFF")
    db.execute("PRAGMA synchronous=OFF")
    db.executescript(
        """
        CREATE TABLE offers (
            id INTEGER PRIMARY KEY,
            product_key TEXT NOT NULL,
            name TEXT NOT NULL,
            vendor TEXT NOT NULL,
            url TEXT NOT NULL,
            price REAL NOT NULL,
            oldprice REAL NOT NULL,
            category TEXT NOT NULL,
            category_path TEXT NOT NULL,
            root_category TEXT NOT NULL,
            product_type TEXT NOT NULL,
            license_type TEXT NOT NULL,
            duration TEXT NOT NULL,
            purpose TEXT NOT NULL,
            organization_type TEXT NOT NULL,
            certification TEXT NOT NULL,
            architecture TEXT NOT NULL,
            support_type TEXT NOT NULL,
            picture TEXT NOT NULL
        );
        CREATE VIRTUAL TABLE offer_fts USING fts5(
            name, vendor, category, product_type,
            tokenize='unicode61 remove_diacritics 2'
        );
        CREATE TABLE vocabulary (term TEXT PRIMARY KEY, frequency INTEGER NOT NULL);
        CREATE TABLE metadata (key TEXT PRIMARY KEY, value TEXT NOT NULL);
        """
    )

    categories: dict[str, str] = {}
    parents: dict[str, str | None] = {}
    vocabulary: Counter[str] = Counter()
    batch: list[tuple] = []
    indexed = 0
    feed_date = ""

    def path_for(category_id: str) -> list[str]:
        chain: list[str] = []
        seen: set[str] = set()
        while category_id and category_id not in seen:
            seen.add(category_id)
            label = categories.get(category_id)
            if label:
                chain.append(label)
            category_id = parents.get(category_id) or ""
        return list(reversed(chain))

    def flush() -> None:
        if not batch:
            return
        db.executemany(
            "INSERT INTO offers VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            batch,
        )
        db.executemany(
            "INSERT INTO offer_fts(rowid, name, vendor, category, product_type) "
            "VALUES (?, ?, ?, ?, ?)",
            ((row[0], row[2], row[3], row[8], row[10]) for row in batch),
        )
        batch.clear()

    try:
        for event, element in ET.iterparse(feed_path, events=("start", "end")):
            if event == "start":
                if element.tag == "yml_catalog":
                    feed_date = element.get("date", "")
                continue
            if element.tag == "category":
                category_id = element.get("id", "")
                categories[category_id] = (element.text or "").strip()
                parents[category_id] = element.get("parentId")
                element.clear()
                continue
            if element.tag != "offer":
                continue

            if element.get("available") != "true":
                element.clear()
                continue
            try:
                offer_id = int(element.get("id", ""))
                price = float(element.findtext("price") or 0)
            except ValueError:
                element.clear()
                continue
            if price <= 0:
                element.clear()
                continue

            name = (element.findtext("name") or "").strip()
            if not name:
                element.clear()
                continue
            vendor = (element.findtext("vendor") or "").strip()
            category_chain = path_for(element.findtext("categoryId") or "")
            category = category_chain[-1] if category_chain else "Без категории"
            category_path = " / ".join(category_chain)
            group_id = element.get("group_id") or element.findtext("group_id")
            product_key = (
                f"group:{group_id}"
                if group_id
                else f"name:{normalize(vendor)}:{normalize(name)}"
            )
            parameters = {
                param.get("name", ""): (param.text or "").strip()
                for param in element.findall("param")
            }
            try:
                oldprice = float(element.findtext("oldprice") or 0)
            except ValueError:
                oldprice = 0
            row = (
                offer_id,
                product_key,
                name,
                vendor,
                (element.findtext("url") or "").strip(),
                price,
                oldprice,
                category,
                category_path,
                category_chain[0] if category_chain else "Без категории",
                parameters.get("Тип продукта", ""),
                parameters.get("Тип лицензии", ""),
                parameters.get("Срок действия", ""),
                parameters.get("Назначение", ""),
                parameters.get("Тип организации", ""),
                parameters.get("Сертификаты и стандарты", ""),
                parameters.get("Совместимая архитектура/платформа", ""),
                parameters.get("Тип техподдержки", ""),
                (element.findtext("picture") or "").strip(),
            )
            batch.append(row)
            vocabulary.update(set(TOKEN_RE.findall(normalize(name + " " + vendor + " " + category_path))))
            indexed += 1
            if len(batch) >= 1000:
                flush()
            element.clear()

        flush()
        db.executemany(
            "INSERT INTO vocabulary(term, frequency) VALUES (?, ?)", vocabulary.items()
        )
        db.executemany(
            "INSERT INTO metadata(key, value) VALUES (?, ?)",
            (("feed_date", feed_date), ("offer_count", str(indexed))),
        )
        db.executescript(
            """
            CREATE INDEX offers_product_key_idx ON offers(product_key);
            CREATE INDEX offers_root_category_idx ON offers(root_category);
            CREATE INDEX offers_category_idx ON offers(category);
            """
        )
        db.commit()
    except BaseException:
        db.close()
        temporary.unlink(missing_ok=True)
        raise
    db.close()
    temporary.replace(db_path)
    return indexed


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--feed", type=Path, default=DEFAULT_FEED)
    parser.add_argument("--db", type=Path, default=DEFAULT_DB)
    args = parser.parse_args()
    count = build_index(args.feed, args.db)
    print(f"Indexed {count:,} available offers into {args.db}")
