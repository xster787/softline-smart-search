"""Catalog search with intent, aliases, typo fallback and SKU grouping."""

from __future__ import annotations

import difflib
import math
from pathlib import Path
import re
import sqlite3

from .ingest import DEFAULT_DB, normalize


WORD_RE = re.compile(r"[a-zа-я0-9]+")
STOPWORDS = {"для", "и", "на", "в", "по", "с", "the", "for", "of"}
ALIASES = {
    "антивирь": "антивирус",
    "астра линукс": "astra linux",
    "винда": "windows",
    "крипто про": "криптопро",
    "мдаемон": "mdaemon",
    "макс патрол": "maxpatrol",
    "сканер вс": "сканер вс",
}
EXACT_ALIASES = {
    "365": "microsoft 365 family",
    "мтс": "мтс линк",
    "офис": "microsoft office",
    "max patrol": "maxpatrol",
}
PREFIX_ALIASES = {"аст": "astra", "астр": "astra", "астра": "astra"}

BACKUP_SOURCE = (
    "https://docs.cyberprotect.ru/ru-RU/CyberBackup/19.0/user/"
    "supported-operating-systems-and-environments.html"
)


def understood_query(query: str) -> str:
    value = normalize(query)
    if value in PREFIX_ALIASES:
        return PREFIX_ALIASES[value]
    if value in EXACT_ALIASES:
        return EXACT_ALIASES[value]
    for source, replacement in sorted(ALIASES.items(), key=lambda item: -len(item[0])):
        value = re.sub(rf"\b{re.escape(source)}\b", replacement, value)
    return value


def classify_intent(original: str, normalized: str) -> str:
    text = normalize(original)
    if "серверное по" in text or "софт для сервера" in text:
        return "server_software"
    if re.search(r"\bсервер(?:а|ы|ов)?\b", text) and not any(
        brand in normalized for brand in ("astra", "windows", "microsoft", "linux")
    ):
        return "server_hardware"
    if "astra linux" in normalized:
        return "astra_linux"
    if "криптопро csp" in normalized:
        return "cryptopro_csp"
    if "кибер бэкап" in normalized:
        return "cyber_backup"
    if "microsoft office" in normalized:
        return "office"
    if normalized == "microsoft 365 family":
        return "microsoft_365_family"
    return "general"


def search_terms(query: str) -> list[str]:
    return [word for word in WORD_RE.findall(query) if word not in STOPWORDS]


class SearchEngine:
    def __init__(self, db_path: Path = DEFAULT_DB):
        self.db_path = Path(db_path)
        if not self.db_path.is_file():
            raise FileNotFoundError(
                f"Search index not found: {self.db_path}. Run python3 -m backend.ingest first."
            )
        with self._connect() as db:
            self.metadata = dict(db.execute("SELECT key, value FROM metadata"))
            self.vocabulary = [
                row[0]
                for row in db.execute(
                    "SELECT term FROM vocabulary WHERE frequency >= 2 AND length(term) >= 4"
                )
            ]

    def _connect(self) -> sqlite3.Connection:
        db = sqlite3.connect(self.db_path)
        db.row_factory = sqlite3.Row
        return db

    @staticmethod
    def _fetch(db: sqlite3.Connection, terms: list[str], intent: str, mode: str) -> list[sqlite3.Row]:
        if not terms:
            return []
        expression = (" AND " if mode == "all" else " OR ").join(
            f"{term}*" for term in terms
        )
        filters = ""
        values: list[str] = [expression]
        if intent == "server_hardware":
            filters = " AND o.root_category = ? AND o.name NOT LIKE 'Рабочая станция%'"
            values.append("Серверы и опции")
        elif intent == "server_software":
            filters = " AND o.product_type = ?"
            values.append("софт")
        query = (
            "SELECT o.*, bm25(offer_fts, 8.0, 3.0, 2.0, 1.0) AS text_rank "
            "FROM offer_fts JOIN offers o ON o.id = offer_fts.rowid "
            "WHERE offer_fts MATCH ?" + filters + " ORDER BY text_rank LIMIT 1500"
        )
        return db.execute(query, values).fetchall()

    @staticmethod
    def _score(row: sqlite3.Row, query: str, terms: list[str], intent: str, rank: int) -> float:
        name = normalize(row["name"])
        vendor = normalize(row["vendor"])
        category = normalize(row["category_path"])
        score = 10 / (1 + math.log1p(rank))
        if query and query in name:
            score += 35
        if name.startswith(query):
            score += 15
        if terms and all(term in name.split() for term in terms):
            score += 20
        for term in terms:
            score += 8 if term in name.split() else 0
            score += 3 if term in vendor.split() else 0
            score += 2 if term in category.split() else 0

        if intent == "server_hardware":
            if row["category"] == "Rack-серверы":
                score += 45
            if name.startswith("rack сервер") or name.startswith("сервер "):
                score += 25
            if "рабочая станция" in name:
                score -= 100
        elif intent == "server_software":
            if "серверное по" in category or "сервер" in name:
                score += 25
        elif intent == "astra_linux":
            if row["root_category"] == "Операционные системы":
                score += 40
            if "группа астра" in vendor and "astra linux" in name:
                score += 10
        elif intent == "office" and row["root_category"] == "Офисные программы":
            score += 25
        elif intent == "microsoft_365_family":
            if "family" in name or "семьи" in name:
                score += 55
        elif intent == "cryptopro_csp" and name.startswith("криптопро csp"):
            score += 45
        elif intent == "cyber_backup" and "кибер бэкап" in name:
            score += 30

        if "новая лицензия" in name or "основная лицензия" in name:
            score += 25

        if not any(term in query for term in ("продление", "обновление", "поддержка", "переход")):
            if any(
                term in name
                for term in (
                    "продление", "техподдержка", "техническая поддержка", "обновление",
                    "переход", "cross grade", "cross-grade", "additional", "custom namespace",
                    "дополнительн", "сертификат на сопровождение", "расширение права",
                )
            ):
                score -= 55
        return score

    @staticmethod
    def _is_primary(row: sqlite3.Row, terms: list[str], intent: str) -> bool:
        name = normalize(row["name"])
        vendor = normalize(row["vendor"])
        category = normalize(row["category_path"])
        name_words = set(name.split())
        if intent == "astra_linux":
            return "группа астра" in vendor and "astra linux" in name
        if intent == "microsoft_365_family":
            return "microsoft" in vendor and ("family" in name or "семьи" in name)
        if intent == "cryptopro_csp":
            return "криптопро" in vendor and name.startswith("криптопро csp 5")
        if intent == "cyber_backup":
            return "киберпротект" in vendor and "кибер бэкап" in name
        if intent == "server_hardware":
            return row["category"] == "Rack-серверы" and (
                name.startswith("rack сервер") or name.startswith("сервер ")
            )
        if intent == "server_software":
            return "серверное по" in category or "server" in name_words
        if not terms:
            return False
        if len(terms) == 1:
            return terms[0] in name_words or terms[0] in set(category.split())
        return all(term in name_words for term in terms)

    @staticmethod
    def _card(db: sqlite3.Connection, row: sqlite3.Row, match_type: str, reason: str) -> dict:
        variants = db.execute(
            "SELECT COUNT(*) FROM offers WHERE product_key = ?", (row["product_key"],)
        ).fetchone()[0]
        discount = row["oldprice"] > row["price"] > 0
        return {
            "id": row["id"],
            "product_key": row["product_key"],
            "title": row["name"],
            "vendor": row["vendor"],
            "url": row["url"],
            "price": row["price"],
            "oldprice": row["oldprice"] if discount else None,
            "category": row["category"],
            "picture": row["picture"],
            "variant_count": variants,
            "match_type": match_type,
            "reason": reason,
        }

    def search(self, raw_query: str, limit: int = 4) -> dict:
        limit = max(4, min(limit, 24))
        understood = understood_query(raw_query)
        intent = classify_intent(raw_query, understood)
        terms = search_terms(understood)
        corrected = None

        with self._connect() as db:
            by_id: dict[int, sqlite3.Row] = {}
            for mode in ("all", "any"):
                for row in self._fetch(db, terms, intent, mode):
                    by_id[row["id"]] = row
                if len(by_id) >= 250:
                    break

            if not by_id and terms:
                fixed = []
                for term in terms:
                    close = (
                        difflib.get_close_matches(term, self.vocabulary, n=1, cutoff=0.76)
                        if not term.isdigit()
                        else []
                    )
                    fixed.append(close[0] if close else term)
                if fixed != terms:
                    corrected = " ".join(fixed)
                    for row in self._fetch(db, fixed, intent, "any"):
                        by_id[row["id"]] = row
                    terms = fixed

            ranked = sorted(
                (
                    (self._score(row, understood, terms, intent, rank), row)
                    for rank, row in enumerate(by_id.values())
                ),
                key=lambda pair: (-pair[0], pair[1]["name"]),
            )
            unique: list[sqlite3.Row] = []
            seen: set[str] = set()
            vendor_counts: dict[str, int] = {}

            def add_rows(primary: bool, max_per_vendor: int) -> None:
                for _, row in ranked:
                    if self._is_primary(row, terms, intent) != primary:
                        continue
                    if row["product_key"] in seen:
                        continue
                    vendor = row["vendor"]
                    if vendor_counts.get(vendor, 0) >= max_per_vendor:
                        continue
                    seen.add(row["product_key"])
                    vendor_counts[vendor] = vendor_counts.get(vendor, 0) + 1
                    unique.append(row)
                    if len(unique) >= limit:
                        return

            add_rows(primary=True, max_per_vendor=2)
            if len(unique) < limit:
                add_rows(primary=True, max_per_vendor=limit)
            matched_count = len(unique)
            if len(unique) < limit:
                add_rows(primary=False, max_per_vendor=1)
            if len(unique) < limit:
                add_rows(primary=False, max_per_vendor=limit)

            if len(unique) < 4:
                category = unique[0]["category"] if unique else None
                root_category = unique[0]["root_category"] if unique else None
                extras_queries = []
                if category:
                    extras_queries.append(("SELECT * FROM offers WHERE category = ? LIMIT 1000", category))
                if root_category:
                    extras_queries.append(("SELECT * FROM offers WHERE root_category = ? LIMIT 1000", root_category))
                extras_queries.append(("SELECT * FROM offers ORDER BY id DESC LIMIT 1000", None))
                for sql, value in extras_queries:
                    extras = db.execute(sql, (value,)) if value else db.execute(sql)
                    for row in extras:
                        if row["product_key"] in seen or row["name"].startswith("Рабочая станция"):
                            continue
                        seen.add(row["product_key"])
                        unique.append(row)
                        if len(unique) >= 4:
                            break
                    if len(unique) >= 4:
                        break

            products = [
                self._card(
                    db,
                    row,
                    "match" if index < matched_count else "alternative",
                    "Совпадение с запросом и категорией"
                    if index < matched_count
                    else "Другой доступный товар по теме; проверьте параметры",
                )
                for index, row in enumerate(unique)
            ]

            related: list[dict] = []
            if intent == "astra_linux":
                backup = db.execute(
                    "SELECT * FROM offers WHERE name LIKE '%Кибер Бэкап%' "
                    "AND name NOT LIKE '%продление%' AND name NOT LIKE '%переход%' "
                    "ORDER BY id LIMIT 1"
                ).fetchone()
                if backup:
                    item = self._card(
                        db,
                        backup,
                        "related",
                        "Вендор Кибер Бэкап указывает поддерживаемые версии Astra Linux; "
                        "проверьте совместимость нужной редакции.",
                    )
                    item["source_url"] = BACKUP_SOURCE
                    related.append(item)

        return {
            "query": raw_query,
            "understood_query": understood,
            "corrected_query": corrected,
            "intent": intent,
            "matched_product_count": matched_count,
            "products": products,
            "related": related,
            "feed_date": self.metadata.get("feed_date"),
        }

    def suggest(self, query: str) -> list[dict]:
        if len(normalize(query)) < 2:
            return []
        result = self.search(query, limit=4)
        return [
            {"title": item["title"], "url": item["url"], "price": item["price"]}
            for item in result["products"][:4]
            if item["match_type"] == "match"
        ]


if __name__ == "__main__":
    import argparse
    import json

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("query")
    parser.add_argument("--db", type=Path, default=DEFAULT_DB)
    args = parser.parse_args()
    print(json.dumps(SearchEngine(args.db).search(args.query), ensure_ascii=False, indent=2))
