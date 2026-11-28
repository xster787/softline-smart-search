"""Catalog search with intent, aliases, typo fallback and SKU grouping."""

from __future__ import annotations

import math
from pathlib import Path
import re
import sqlite3

from .ingest import DEFAULT_DB, normalize
from .lexicon import CatalogLexicon, repair_mixed_script


WORD_RE = re.compile(r"[a-zа-я0-9]+")
STOPWORDS = {"для", "и", "на", "в", "по", "с", "the", "for", "of"}
ALIASES = {
    "антивирь": "антивирус",
    "защита от вирусов": "антивирус",
    "астра линукс": "astra linux",
    "астра": "astra linux",
    "astralinux": "astra linux",
    "винда": "windows",
    "крипто про": "криптопро",
    "cryptopro csp": "криптопро csp",
    "микрософт офис": "microsoft office",
    "майкрософт": "microsoft",
    "микрософт": "microsoft",
    "офис для дома и бизнеса": "microsoft office для дома и бизнеса",
    "касперский малый офис": "kaspersky small office security",
    "касперский": "kaspersky",
    "линукс": "linux",
    "линух": "linux",
    "линукса": "linux",
    "касперского": "kaspersky",
    "касперски": "kaspersky",
    "kaspersky small office": "kaspersky small office",
    "энидеск": "anydesk",
    "анидеск": "anydesk",
    "any desk": "anydesk",
    "кибербэкап": "кибер бэкап",
    "mts link": "мтс линк",
    "макспатрол": "maxpatrol",
    "серваки": "сервер",
    "серверное железо": "сервер",
    "мдаемон": "mdaemon",
    "макс патрол": "maxpatrol",
    "сканер вс": "сканер вс",
}
EXACT_ALIASES = {
    "astra": "astra linux",
    "365": "microsoft 365 family",
    "мтс": "мтс линк",
    "офис": "microsoft office",
    "office": "microsoft office",
    "max patrol": "maxpatrol",
    "office 365": "microsoft 365",
    "microsoft office 365": "microsoft 365",
    "server": "сервер",
    "rack server": "сервер",
}
KNOWN_QUERY_TERMS = {
    key for key in (*ALIASES, *EXACT_ALIASES) if key.isalpha()
}
PREFIX_ALIASES = {"аст": "astra linux", "астр": "astra linux"}
RETRIEVAL_TERMS = {
    "server_hardware": ["сервер"],
    "server_software": ["сервер"],
    "mail_server": ["server"],
    "astra_linux": ["astra", "linux"],
    "scanner_vs": ["сканер", "вс"],
    "maxpatrol": ["maxpatrol"],
    "anydesk": ["anydesk"],
    "mts_link": ["мтс", "линк"],
    "cryptopro_csp": ["криптопро", "csp"],
    "cyber_backup": ["кибер", "бэкап"],
    "small_office_security": ["kaspersky", "small", "office", "security"],
    "office": ["microsoft", "office"],
    "microsoft_365": ["microsoft", "365"],
}

BACKUP_SOURCE = (
    "https://docs.cyberprotect.ru/ru-RU/CyberBackup/19.0/user/"
    "supported-operating-systems-and-environments.html"
)
CRYPTOPRO_SOURCE = "https://cryptopro.ru/products/csp"
VARIANT_FACETS = (
    ("purpose", "Назначение"),
    ("license_type", "Тип лицензии"),
    ("duration", "Срок действия"),
    ("organization_type", "Тип организации"),
    ("certification", "Сертификация"),
    ("architecture", "Архитектура"),
    ("support_type", "Техподдержка"),
)
EMPTY_FACET_VALUES = {"", "не определено", "другое или отсутствует", "другое"}
CURATED_ALTERNATIVES = {
    "astra_linux": (
        ("BaseALT", "BaseALT Альт СП Рабочая станция%", "Полная версия", "Альтернативная ОС; проверьте назначение и сертификацию", "alternative"),
        ("BaseALT", "BaseALT Альт Рабочая станция%", "Полная версия", "Альтернативная ОС; проверьте назначение и сертификацию", "alternative"),
        ("BaseALT", "BaseALT Альт Сервер%", "Полная версия", "Альтернативная серверная ОС; проверьте назначение", "alternative"),
    ),
    "small_office_security": (
        ("PRO32", "PRO32 Office Security Base%", "Полная версия", "Другая защита малого офиса; сравните число устройств", "alternative"),
        ("PRO32", "PRO32 Endpoint Security Standard%", "Полная версия", "Защита организации другого масштаба; сравните число узлов", "alternative"),
        ("PRO32", "PRO32 Endpoint Security Advanced%", "Полная версия", "Защита организации другого масштаба; сравните состав лицензии", "alternative"),
    ),
    "office": (
        ("Программы и лицензии Microsoft Corporation", "Microsoft Office для дома 2024%", "Full", "Другая редакция Office; проверьте право коммерческого использования", "alternative"),
        ("MobiSystems", "MobiSystems OfficeSuite Personal%", "Подписка", "Другой офисный пакет; сравните совместимость и условия подписки", "alternative"),
        ("MobiSystems", "MobiSystems OfficeSuite Family%", "Подписка", "Другой офисный пакет для нескольких пользователей; сравните условия", "alternative"),
    ),
    "microsoft_365_family": (
        ("MobiSystems", "MobiSystems OfficeSuite Family%", "Подписка", "Другой семейный офисный пакет; сравните состав подписки", "alternative"),
        ("Программы и лицензии Microsoft Corporation", "Microsoft Office для дома 2024%", "Full", "Бессрочный офисный пакет для одного ПК; не семейная подписка", "alternative"),
        ("Программы и лицензии Microsoft Corporation", "Microsoft Office для дома и бизнеса 2024%", "Full", "Бессрочный офисный пакет для одного ПК; условия отличаются", "alternative"),
    ),
    "microsoft_365": (
        ("MobiSystems", "MobiSystems OfficeSuite Family%", "Подписка", "Другой семейный офисный пакет; сравните состав подписки", "alternative"),
        ("MobiSystems", "MobiSystems OfficeSuite Personal%", "Подписка", "Другой персональный офисный пакет; сравните состав подписки", "alternative"),
    ),
    "cryptopro_csp": (
        ("SignalCOM", "SignalCOM Signal-COM CSP%", "Полная версия", "Другой криптопровайдер; совместимость с вашим ПО требует проверки", "alternative"),
        ("КриптоПро", "КриптоПро JCP 2.0%", "Полная версия", "Смежный криптографический продукт для Java; не замена CSP", "adjacent"),
        ("КриптоПро", "Лицензия на право использования ПО КриптоПро TSP Client%", "Полная версия", "Смежный продукт для сервисов времени; не замена CSP", "adjacent"),
    ),
    "mts_link": (
        ("СКБ Контур", "СКБ Контур Контур.Толк%", "Полная версия", "Другая платформа видеовстреч; сравните число участников и условия", "alternative"),
    ),
    "maxpatrol": (
        ("«Лаборатория Касперского»", "Kaspersky Endpoint Security Cloud%", "Полная версия", "Другой продукт защиты конечных точек; сравните функции и модель лицензии", "alternative"),
        ("PRO32", "PRO32 Endpoint Security Standard%", "Полная версия", "Другой продукт защиты конечных точек; сравните функции и число узлов", "alternative"),
        ("PRO32", "PRO32 Endpoint Security Advanced%", "Полная версия", "Другой продукт защиты конечных точек; сравните функции и число узлов", "alternative"),
    ),
}
CATALOG_EXAMPLES = (
    ("Программы и лицензии Microsoft Corporation", "Microsoft Office для дома и бизнеса 2024%"),
    ("«Лаборатория Касперского»", "Kaspersky Small Office Security новая лицензия%"),
    ("Группа Астра", "Astra Linux Special Edition 1.8%"),
    ("DEPO", "Rack-сервер DEPO Storm%"),
)
BUSINESS_ANTIVIRUS_CHOICES = (
    ("«Лаборатория Касперского»", "Kaspersky Small Office Security новая лицензия%", "%"),
    ("Доктор Веб", "Доктор Веб Антивирус + Центр Управления%", "% 5 ПК"),
    ("PRO32", "PRO32 Office Security Base%", "%на 5 устройств"),
    ("«Лаборатория Касперского»", "Kaspersky Endpoint Security Cloud%", "%"),
)


def understood_query(query: str) -> str:
    value = " ".join(repair_mixed_script(word) for word in normalize(query).split())
    if value in PREFIX_ALIASES:
        return PREFIX_ALIASES[value]
    if value in EXACT_ALIASES:
        return EXACT_ALIASES[value]
    for source, replacement in sorted(ALIASES.items(), key=lambda item: -len(item[0])):
        value = re.sub(rf"\b{re.escape(source)}\b", replacement, value)
    return value


def classify_intent(original: str, normalized: str) -> str:
    text = normalize(original)
    if "astra linux" in normalized:
        return "astra_linux"
    if "криптопро csp" in normalized:
        return "cryptopro_csp"
    if "кибер бэкап" in normalized:
        return "cyber_backup"
    if "сканер вс" in normalized:
        return "scanner_vs"
    if "maxpatrol" in normalized:
        return "maxpatrol"
    if "мтс линк" in normalized:
        return "mts_link"
    if "anydesk" in normalized:
        return "anydesk"
    if "kaspersky small office" in normalized:
        return "small_office_security"
    if "kaspersky" in normalized.split():
        return "kaspersky"
    if "антивирус" in normalized:
        if re.search(r"\b(?:дома|домашн\w*)\b", normalized):
            return "antivirus_home"
        return "antivirus_business"
    if normalized == "microsoft 365 family":
        return "microsoft_365_family"
    if "microsoft 365" in normalized:
        return "microsoft_365"
    if "microsoft office" in normalized:
        return "office"
    if "windows" in normalized.split():
        return "windows"
    if normalized in {"по", "софт", "программное обеспечение", "software"}:
        return "software"
    if normalized == "linux":
        return "linux"
    if "mdaemon" in normalized.split():
        return "general"
    if re.search(r"\bпочтов\w*\s+сервер\w*\b|\bmail server\b", text):
        return "mail_server"
    if re.search(r"\b(?:серверное по|(?:софт|по|программ\w*) для сервер\w*)\b", text):
        return "server_software"
    if re.search(r"\bсервер(?:а|ы|ов)?\b", text) or normalized == "сервер":
        return "server_hardware"
    return "general"


def search_terms(query: str) -> list[str]:
    return [word for word in WORD_RE.findall(query) if word not in STOPWORDS]


def buyer_guidance(intent: str, matched_count: int) -> dict:
    if matched_count == 0:
        return {
            "message": "Попробуйте уточнить название или выбрать раздел каталога.",
            "actions": [
                {"label": "Серверы", "query": "сервер"},
                {"label": "Антивирус", "query": "антивирус для организации"},
                {"label": "Astra Linux", "query": "Astra Linux"},
            ],
        }
    if intent == "software":
        return {
            "message": "Подборка программ из разных разделов каталога.",
            "actions": [{"label": label, "query": query} for label, query in (
                ("Офисные программы", "офис"), ("Антивирусы", "антивирус"),
                ("Серверное ПО", "серверное ПО"), ("Операционные системы", "Linux"),
            )],
        }
    if intent == "server_hardware":
        return {
            "message": "Показываем серверное оборудование. Тип ОС и резервное копирование выбирайте отдельно.",
            "actions": [{"label": "Нужно серверное ПО", "query": "серверное ПО"}],
        }
    if intent == "server_software":
        return {
            "message": "Показываем программное обеспечение для серверов.",
            "actions": [{"label": "Нужно оборудование", "query": "сервер"}],
        }
    if intent == "antivirus_business":
        return {
            "message": "Показываем защиту для организаций. Перед покупкой уточните число устройств и срок.",
            "actions": [
                {"label": "Для дома", "query": "антивирус для дома"},
                {"label": "Для 5 ПК", "query": "антивирус для 5 пк"},
            ],
        }
    if intent == "antivirus_home":
        return {
            "message": "Показываем домашние лицензии. Для компании нужны другие условия использования.",
            "actions": [{"label": "Для организации", "query": "антивирус для организации"}],
        }
    if intent == "maxpatrol":
        return {
            "message": "В этом снимке фида MaxPatrol представлен продлениями. Для первой покупки уточните доступность новой лицензии.",
            "actions": [],
        }
    return {"message": "", "actions": []}


class SearchEngine:
    def __init__(self, db_path: Path = DEFAULT_DB):
        self.db_path = Path(db_path)
        if not self.db_path.is_file():
            raise FileNotFoundError(
                f"Search index not found: {self.db_path}. Run python3 -m backend.ingest first."
            )
        with self._connect() as db:
            self.metadata = dict(db.execute("SELECT key, value FROM metadata"))
            self.vocabulary = {
                row[0]
                for row in db.execute(
                    "SELECT term FROM vocabulary WHERE frequency >= 2 AND length(term) >= 4"
                )
            }
            vendors = db.execute(
                "SELECT vendor, COUNT(DISTINCT product_key) FROM offers GROUP BY vendor"
            ).fetchall()
            self.lexicon = CatalogLexicon(self.vocabulary, vendors)

    def _connect(self) -> sqlite3.Connection:
        db = sqlite3.connect(self.db_path)
        db.row_factory = sqlite3.Row
        return db

    def _correct_term(self, term: str) -> str:
        if len(term) < 4 or not term.isalpha() or term in self.vocabulary:
            return term
        letters = "abcdefghijklmnopqrstuvwxyz" if term.isascii() else "абвгдежзийклмнопрстуфхцчшщъыьэюя"
        candidates = set()
        for index in range(len(term) + 1):
            left, right = term[:index], term[index:]
            candidates.update(left + letter + right for letter in letters)
            if right:
                candidates.add(left + right[1:])
                candidates.update(left + letter + right[1:] for letter in letters)
            if len(right) > 1:
                candidates.add(left + right[1] + right[0] + right[2:])
        nearby_aliases = {understood_query(alias) for alias in candidates & KNOWN_QUERY_TERMS}
        if len(nearby_aliases) == 1:
            return nearby_aliases.pop()
        repeated_letter_fixes = {
            term[:index] + term[index + 1:]
            for index in range(1, len(term))
            if term[index] == term[index - 1]
        } & self.vocabulary
        if len(repeated_letter_fixes) == 1:
            return repeated_letter_fixes.pop()
        matches = candidates & self.vocabulary
        return matches.pop() if len(matches) == 1 else term

    @staticmethod
    def _fetch(db: sqlite3.Connection, terms: list[str], intent: str, mode: str) -> list[sqlite3.Row]:
        if intent == "software":
            return db.execute(
                """
                WITH choices AS (
                    SELECT offers.*, ROW_NUMBER() OVER (
                        PARTITION BY root_category ORDER BY id
                    ) AS category_rank,
                    COUNT(*) OVER (PARTITION BY root_category) AS category_size
                    FROM offers
                    WHERE product_type = 'софт' AND price > 0
                      AND license_type IN ('Полная версия', 'Full')
                      AND name NOT LIKE '%Сертификат%' AND name NOT LIKE '%сертификат%'
                )
                SELECT * FROM choices WHERE category_rank = 1 ORDER BY category_size DESC, root_category
                """
            ).fetchall()
        if not terms:
            return []
        expression = (" AND " if mode == "all" else " OR ").join(
            f"{term}*" for term in terms
        )
        filters = ""
        values: list[str] = [expression]
        if intent == "server_hardware":
            filters = " AND o.category IN ('Rack-серверы', 'Микросерверы')"
        elif intent == "server_software":
            filters = " AND o.category = ?"
            values.append("Серверное ПО")
        elif intent == "mail_server":
            filters = " AND o.category = ?"
            values.append("Почтовые клиенты")
        elif intent == "linux":
            filters = (
                " AND o.root_category = 'Операционные системы'"
                " AND (o.name LIKE 'Astra Linux%' OR o.name LIKE 'UBLinux%')"
            )
        elif intent == "kaspersky":
            filters = " AND o.vendor = ?"
            values.append("«Лаборатория Касперского»")
        elif intent == "windows":
            filters = " AND o.root_category = ?"
            values.append("Операционные системы")
        elif intent in {"antivirus_business", "antivirus_home"}:
            filters = (
                " AND o.category = ? AND o.license_type NOT IN "
                "('Миграция', 'Техподдержка', 'Продление', 'Обновление', 'Дистрибутив') "
                "AND o.name NOT LIKE '%Safe Kids%'"
            )
            values.append(
                "Антивирусы для дома" if intent == "antivirus_home"
                else "Антивирусы для организаций"
            )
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
        if query == vendor:
            score += 45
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
        elif intent == "office":
            if row["root_category"] == "Офисные программы":
                score += 25
            if ("business" in query or "бизнес" in query) and "бизнеса" in name:
                score += 50
        elif intent == "microsoft_365_family":
            if "family" in name or "семьи" in name:
                score += 55
        elif intent == "cryptopro_csp" and name.startswith("криптопро csp"):
            score += 45
        elif intent == "cyber_backup" and "кибер бэкап" in name:
            score += 30
            if "виртуальн" in query and "виртуальн" in name:
                score += 80
            if "физическ" in query and "физическ" in name:
                score += 80
        elif intent == "small_office_security" and name.startswith("kaspersky small office security"):
            score += 50
        elif intent.startswith("antivirus"):
            if row["license_type"] == "Полная версия":
                score += 15
            if "новая лицензия" in name:
                score += 15
            if "small office" in name or "office security" in name:
                score += 35
            if "антивирус" in name:
                score += 20
            if "embedded" in name or "gateway" in name:
                score -= 25

        if "новая лицензия" in name or "основная лицензия" in name:
            score += 25

        if not any(term in query for term in ("продление", "обновление", "поддержка", "переход")):
            if row["license_type"] in {"Техподдержка", "Обновление", "Продление", "Миграция"}:
                score -= 25
            if any(
                term in name
                for term in (
                    "продление", "техподдержка", "техническая поддержка", "технической поддержки", "обновление",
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
        if intent == "microsoft_365":
            return "microsoft" in vendor and name.startswith("microsoft 365")
        if intent == "office":
            return (
                row["category"] == "Офисные пакеты программ Microsoft Office"
                and name.startswith("microsoft office")
            )
        if intent == "cryptopro_csp":
            return "криптопро" in vendor and name.startswith("криптопро csp 5")
        if intent == "scanner_vs":
            return "эшелон" in vendor and "сканер вс" in name
        if intent == "maxpatrol":
            return "positive technologies" in vendor and "maxpatrol" in name
        if intent == "mts_link":
            return row["vendor"] == "МТС Линк"
        if intent == "anydesk":
            return row["vendor"] == "AnyDesk" and name.startswith("anydesk")
        if intent == "cyber_backup":
            return "киберпротект" in vendor and "кибер бэкап" in name
        if intent == "small_office_security":
            return "лаборатория касперского" in vendor and name.startswith(
                "kaspersky small office security"
            )
        if intent in {"antivirus_business", "antivirus_home"}:
            return row["category"] == (
                "Антивирусы для дома" if intent == "antivirus_home"
                else "Антивирусы для организаций"
            )
        if intent == "server_hardware":
            return row["category"] == "Rack-серверы" and (
                name.startswith("rack сервер") or name.startswith("сервер ")
            )
        if intent == "server_software":
            return "серверное по" in category or "server" in name_words
        if intent == "software":
            return row["product_type"] == "софт"
        if intent == "kaspersky":
            return "лаборатория касперского" in vendor
        if intent == "linux":
            return name.startswith(("astra linux", "ublinux"))
        if intent == "mail_server":
            return row["category"] == "Почтовые клиенты" and "server" in name_words
        if not terms:
            return False
        if " ".join(terms) == vendor:
            return True
        if len(terms) == 1:
            term = terms[0]
            name_without_platform = re.sub(rf"\b(?:для|for|под) {re.escape(term)}\b", "", name)
            return term in name_without_platform.split() or term in set(category.split())
        return set(terms) <= name_words | set(vendor.split()) | set(category.split())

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
            "license_type": row["license_type"],
            "duration": row["duration"],
            "purpose": row["purpose"],
            "certification": row["certification"],
            "match_type": match_type,
            "reason": reason,
        }

    @staticmethod
    def _direct_skus(db: sqlite3.Connection, first: sqlite3.Row, intent: str) -> list[sqlite3.Row]:
        """Offer distinct, purchaseable SKUs of the exact product before other brands."""
        chosen: list[sqlite3.Row] = []
        seen_ids: set[int] = set()
        seen_titles: set[str] = set()

        def add(row: sqlite3.Row | None, distinct_title: bool = True) -> None:
            if not row or row["id"] in seen_ids:
                return
            if distinct_title and row["name"] in seen_titles:
                return
            chosen.append(row)
            seen_ids.add(row["id"])
            seen_titles.add(row["name"])

        if intent == "astra_linux":
            # Same OS release and certification, different deployment purposes.
            for purpose in (
                "Сервер с 2 сокетами", "Рабочая станция",
                "Виртуальный сервер", "Сервер с 2 сокетами + ВМ",
            ):
                row = db.execute(
                    "SELECT * FROM offers WHERE product_key = ? "
                    "AND license_type = 'Полная версия' "
                    "AND organization_type = 'Коммерческая' "
                    "AND architecture = 'x86-64' AND certification = 'ФСТЭК' "
                    "AND name LIKE 'Astra Linux Special Edition 1.8%' "
                    "AND purpose = ? ORDER BY CASE WHEN id = ? THEN 0 ELSE 1 END, id LIMIT 1",
                    (first["product_key"], purpose, first["id"]),
                ).fetchone()
                add(row, distinct_title=False)
        elif intent == "scanner_vs":
            rows = db.execute(
                "SELECT * FROM offers WHERE product_key = ? "
                "AND license_type = 'Полная версия' "
                "AND name LIKE 'НПО «Эшелон» СКАНЕР-ВС 7, Основная лицензия Enterprise%' "
                "ORDER BY CASE WHEN id = ? THEN 0 ELSE 1 END, id LIMIT 24",
                (first["product_key"], first["id"]),
            )
            for row in rows:
                add(row)
                if len(chosen) == 4:
                    break
        elif intent == "anydesk":
            for tier in ("Solo", "Standard", "Advanced"):
                add(db.execute(
                    "SELECT * FROM offers WHERE product_key = ? "
                    "AND license_type = 'Полная версия' "
                    "AND name = ? LIMIT 1",
                    (first["product_key"], f"AnyDesk (лицензия на 1 год), {tier}"),
                ).fetchone())
        elif intent == "cryptopro_csp":
            for pattern in (
                "КриптоПро CSP 5.0: серверная лицензия%",
                "КриптоПро CSP 5.0: годовая лицензия%",
                "КриптоПро CSP (бессрочная лицензия СКЗИ КриптоПро CSP 5.0)%",
                "КриптоПро CSP для Astra Linux SE, Лицензия%",
            ):
                add(db.execute(
                    "SELECT * FROM offers WHERE product_key = ? "
                    "AND license_type = 'Полная версия' AND name LIKE ? "
                    "ORDER BY id LIMIT 1",
                    (first["product_key"], pattern),
                ).fetchone())
        return chosen[:4]

    def search(self, raw_query: str, limit: int = 4, *, acronym_hints: bool = True) -> dict:
        limit = max(4, min(limit, 24))
        understood = understood_query(raw_query)
        if understood == normalize(raw_query):
            vendor = self.lexicon.exact_acronym(understood)
            if vendor:
                understood = understood_query(vendor)
        lexical = " ".join(self.lexicon.transliterate(word) for word in understood.split())
        if lexical != understood:
            understood = understood_query(lexical)
        intent = classify_intent(raw_query, understood)
        terms = search_terms(understood)
        if intent == "general" and len(terms) > 1:
            specific_terms = [
                term for term in terms if term not in {"программа", "программы", "утилита", "утилиты", "купить"}
            ]
            terms = specific_terms or terms
        if intent in RETRIEVAL_TERMS:
            terms = RETRIEVAL_TERMS[intent].copy()
        if intent == "server_hardware" and "сервер" in understood.split():
            terms += [term for term in search_terms(understood) if term not in {"сервер", "купить", "стойка"}]
        if intent in {"antivirus_business", "antivirus_home"}:
            terms = [
                term for term in terms
                if term not in {"организации", "организаций", "организация", "компании", "бизнеса", "дома"}
                and not term.startswith(("домашн", "компьютер"))
            ]
        corrected = None

        with self._connect() as db:
            by_id: dict[int, sqlite3.Row] = {}
            for row in self._fetch(db, terms, intent, "all"):
                by_id[row["id"]] = row

            if not by_id and terms:
                fixed = [self._correct_term(term) for term in terms]
                if fixed != terms:
                    proposal = understood_query(" ".join(fixed))
                    corrected_intent = classify_intent(proposal, proposal)
                    if corrected_intent == "general":
                        corrected_intent = intent
                    corrected_terms = RETRIEVAL_TERMS.get(corrected_intent, search_terms(proposal))
                    corrected_rows = self._fetch(db, corrected_terms, corrected_intent, "all")
                    if corrected_rows:
                        corrected = proposal
                        intent = corrected_intent
                        terms = corrected_terms
                        by_id = {row["id"]: row for row in corrected_rows}

            ranked = sorted(
                (
                    ((-rank if intent == "software" else self._score(row, corrected or understood, terms, intent, rank)), row)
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

            add_rows(
                primary=True,
                max_per_vendor=1 if intent.startswith("antivirus") else 2,
            )
            if len(unique) < limit:
                add_rows(primary=True, max_per_vendor=limit)
            if unique and intent in {"astra_linux", "scanner_vs", "anydesk", "cryptopro_csp"}:
                exact_skus = self._direct_skus(db, unique[0], intent)
                if len(exact_skus) > 1:
                    unique = exact_skus
                    seen = {row["product_key"] for row in unique}
            if intent == "antivirus_business" and terms == ["антивирус"]:
                # A broad need is better served by a small, varied comparison set
                # than by whichever short SKU happens to rank highest in FTS.
                assortment = []
                for vendor, name_pattern, device_pattern in BUSINESS_ANTIVIRUS_CHOICES:
                    row = db.execute(
                        "SELECT * FROM offers WHERE vendor = ? AND name LIKE ? "
                        "AND name LIKE ? AND license_type NOT IN "
                        "('Миграция', 'Техподдержка', 'Продление', 'Обновление') "
                        "ORDER BY id LIMIT 1",
                        (vendor, name_pattern, device_pattern),
                    ).fetchone()
                    if row and row["product_key"] not in {item["product_key"] for item in assortment}:
                        assortment.append(row)
                if len(assortment) == 4:
                    unique = assortment
                    seen = {row["product_key"] for row in unique}
            matched_count = len(unique)
            if len(unique) < limit:
                add_rows(primary=False, max_per_vendor=1)
            if len(unique) < limit:
                add_rows(primary=False, max_per_vendor=limit)

            fallback_reasons: dict[str, str] = {}
            curated_types: dict[str, str] = {}
            if intent in CURATED_ALTERNATIVES and matched_count < 4:
                # Keep exact product families, then offer auditable alternatives.
                unique = unique[:matched_count]
                seen = {row["product_key"] for row in unique}
                for vendor, name_pattern, license_type, reason, card_type in CURATED_ALTERNATIVES[intent]:
                    row = db.execute(
                        "SELECT * FROM offers WHERE vendor = ? AND name LIKE ? "
                        "AND license_type = ? ORDER BY price ASC, id LIMIT 1",
                        (vendor, name_pattern, license_type),
                    ).fetchone()
                    if not row or row["product_key"] in seen:
                        continue
                    unique.append(row)
                    seen.add(row["product_key"])
                    fallback_reasons[row["product_key"]] = reason
                    curated_types[row["product_key"]] = card_type
                    if len(unique) >= 4:
                        break

            if intent == "server_hardware" and len(unique) < 4:
                for row in self._fetch(db, ["сервер"], intent, "all"):
                    if row["product_key"] in seen or not self._is_primary(row, ["сервер"], intent):
                        continue
                    unique.append(row)
                    seen.add(row["product_key"])
                    fallback_reasons[row["product_key"]] = (
                        "Другая модель сервера. Проверьте производителя и характеристики."
                    )
                    if len(unique) == 4:
                        break

            if not unique:
                for vendor, name_pattern in CATALOG_EXAMPLES:
                    row = db.execute(
                        "SELECT * FROM offers WHERE vendor = ? AND name LIKE ? "
                        "ORDER BY id LIMIT 1", (vendor, name_pattern)
                    ).fetchone()
                    if row and row["product_key"] not in seen:
                        unique.append(row)
                        seen.add(row["product_key"])
                        fallback_reasons[row["product_key"]] = (
                            "Пример доступного товара; соответствие запросу не найдено"
                        )
                        curated_types[row["product_key"]] = "catalog"

            if len(unique) < 4:
                category = unique[0]["category"] if unique else None
                root_category = unique[0]["root_category"] if unique else None
                extras_queries = []
                if category:
                    extras_queries.append(("SELECT * FROM offers WHERE category = ? AND license_type NOT IN ('Продление', 'Техподдержка', 'Обновление', 'Дистрибутив') AND name NOT LIKE '%продление%' LIMIT 1000", category, "Другой товар той же категории; проверьте применимость"))
                if root_category:
                    extras_queries.append(("SELECT * FROM offers WHERE root_category = ? AND license_type NOT IN ('Продление', 'Техподдержка', 'Обновление', 'Дистрибутив') AND name NOT LIKE '%продление%' LIMIT 1000", root_category, "Другой товар раздела каталога; проверьте применимость"))
                extras_queries.append(("SELECT * FROM offers ORDER BY id DESC LIMIT 1000", None, "Другой товар каталога; связь с запросом не установлена"))
                for sql, value, reason in extras_queries:
                    extras = db.execute(sql, (value,)) if value else db.execute(sql)
                    for row in extras:
                        if row["product_key"] in seen or row["name"].startswith("Рабочая станция"):
                            continue
                        seen.add(row["product_key"])
                        unique.append(row)
                        fallback_reasons[row["product_key"]] = reason
                        if len(unique) >= 4:
                            break
                    if len(unique) >= 4:
                        break

            products = [
                self._card(
                    db,
                    row,
                    (
                        "variant" if index > 0 and row["product_key"] == unique[0]["product_key"]
                        else "match"
                    ) if index < matched_count else curated_types.get(row["product_key"], (
                        "catalog" if fallback_reasons.get(row["product_key"], "").startswith("Другой товар каталога")
                        else "alternative"
                    )),
                    (
                        "Конкретный вариант искомого продукта; проверьте параметры лицензии"
                        if index > 0 and row["product_key"] == unique[0]["product_key"]
                        else "Совпадение с запросом и категорией"
                    ) if index < matched_count
                    else fallback_reasons.get(
                        row["product_key"],
                        "Текстовое совпадение; проверьте, подходит ли товар к задаче",
                    ),
                )
                for index, row in enumerate(unique)
            ]

            related: list[dict] = []
            first = products[0] if matched_count else None
            if first and first["vendor"] == "Группа Астра" and normalize(first["title"]).startswith("astra linux"):
                crypto = db.execute(
                    "SELECT * FROM offers WHERE vendor = 'КриптоПро' "
                    "AND name LIKE 'КриптоПро CSP для Astra Linux SE%' "
                    "AND license_type = 'Полная версия' ORDER BY id LIMIT 1"
                ).fetchone()
                if crypto:
                    item = self._card(
                        db,
                        crypto,
                        "related",
                        "Если нужна электронная подпись и ГОСТ-криптография: "
                        "версия CSP для Astra Linux SE. Проверьте класс защиты и тип устройства.",
                    )
                    item["source_url"] = CRYPTOPRO_SOURCE
                    related.append(item)
            elif intent == "server_hardware":
                backup = db.execute(
                    "SELECT * FROM offers WHERE vendor = 'Киберпротект' "
                    "AND name LIKE 'Киберпротект Кибер Бэкап Расширенная редакция%' "
                    "AND name LIKE '%для физического%' "
                    "AND license_type = 'Полная версия' "
                    "AND organization_type = 'Коммерческая' "
                    "ORDER BY id LIMIT 1"
                ).fetchone()
                if backup:
                    item = self._card(
                        db,
                        backup,
                        "related",
                        "Резервное копирование физического сервера. "
                        "Проверьте поддержку выбранной ОС и условия лицензии.",
                    )
                    item["source_url"] = BACKUP_SOURCE
                    related.append(item)

        guidance = buyer_guidance(intent, matched_count)
        suggestions = []
        if matched_count == 0 and acronym_hints:
            suggestions = self.lexicon.acronym_suggestions(normalize(raw_query))
            if suggestions:
                guidance = {
                    "message": "Возможно, вы имели в виду одного из производителей. Выберите вариант.",
                    "actions": suggestions,
                }
                vendor = suggestions[0]["query"]
                if len(normalize(vendor).split()) > 1 and normalize(vendor) != normalize(raw_query):
                    preview = self.search(vendor, acronym_hints=False)
                    candidate_products = [
                        {**item, "match_type": "alternative", "reason": f"Предложение {vendor} по возможному уточнению."}
                        for item in preview["products"]
                        if item["match_type"] in {"match", "variant"}
                    ]
                    if candidate_products:
                        seen_ids = {item["id"] for item in candidate_products}
                        products = (
                            candidate_products + [item for item in products if item["id"] not in seen_ids]
                        )[:limit]
                        guidance["message"] = (
                            f"Сначала показаны предложения «{vendor}». Уточните производителя."
                            if len(suggestions) > 1 else f"Возможно, вы имели в виду «{vendor}»."
                        )

        return {
            "query": raw_query,
            "understood_query": understood,
            "corrected_query": corrected,
            "intent": intent,
            "matched_product_count": matched_count,
            "products": products,
            "related": related,
            "guidance": guidance,
            "query_suggestions": suggestions,
            "feed_date": self.metadata.get("feed_date"),
        }

    def suggest(self, query: str) -> list[dict]:
        normalized = normalize(query)
        if len(normalized) < 2:
            return []
        result = self.search(query, limit=4)
        matches = [
            {"title": item["title"], "url": item["url"], "price": item["price"]}
            for item in result["products"]
            if item["match_type"] in {"match", "variant"}
        ]
        if matches or result["query_suggestions"]:
            return matches

        terms = search_terms(result["understood_query"])
        if not terms:
            return []
        terms[-1] = self.lexicon.transliterate_prefix(terms[-1])
        with self._connect() as db:
            rows = self._fetch(db, terms, result["intent"], "all")

        seen = set()
        for row in rows:
            if row["product_key"] in seen:
                continue
            if not all(any(word.startswith(term) for word in normalize(row["name"]).split()) for term in terms):
                continue
            seen.add(row["product_key"])
            matches.append({"title": row["name"], "url": row["url"], "price": row["price"]})
            if len(matches) == 4:
                break
        return matches

    def variants(self, product_key: str, selected: dict[str, str] | None = None) -> dict:
        """Return actual SKU options for one product family, without guessing the right license."""
        selected = selected or {}
        with self._connect() as db:
            rows = db.execute(
                "SELECT * FROM offers WHERE product_key = ? ORDER BY id", (product_key,)
            ).fetchall()
            if not rows:
                return {"error": "Продукт не найден", "options": [], "items": []}

            options = []
            for field, label in VARIANT_FACETS:
                values = sorted(
                    {
                        row[field]
                        for row in rows
                        if normalize(row[field]) not in EMPTY_FACET_VALUES
                    }
                )
                if len(values) > 1:
                    options.append({"key": field, "label": label, "values": values})

            valid_fields = {field for field, _ in VARIANT_FACETS}
            active = {key: value for key, value in selected.items() if key in valid_fields and value}
            filtered = [
                row
                for row in rows
                if all(row[key] == value for key, value in active.items())
            ]
            filtered.sort(key=lambda row: row["license_type"] != "Полная версия")
            items = [
                {
                    "id": row["id"],
                    "title": row["name"],
                    "url": row["url"],
                    "price": row["price"],
                    "attributes": {
                        field: row[field]
                        for field, _ in VARIANT_FACETS
                        if normalize(row[field]) not in EMPTY_FACET_VALUES
                    },
                }
                for row in filtered[:6]
            ] if active else []
            warning = None
            if active.get("license_type", "").casefold() in {
                "продление", "техподдержка", "обновление", "перекрестное обновление", "миграция"
            }:
                warning = (
                    "Для этого типа поставки может потребоваться действующая лицензия "
                    "или право на переход. Проверьте условия перед покупкой."
                )
            source_url = (
                "https://store.softline.ru/astralinux/astra-linux-special-edition/"
                if rows[0]["vendor"] == "Группа Астра" and "astra linux" in normalize(rows[0]["name"])
                else None
            )
            return {
                "product_key": product_key,
                "total_variants": len(rows),
                "matching_variants": len(filtered),
                "options": options,
                "selected": active,
                "items": items,
                "warning": warning,
                "source_url": source_url,
            }


if __name__ == "__main__":
    import argparse
    import json

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("query")
    parser.add_argument("--db", type=Path, default=DEFAULT_DB)
    args = parser.parse_args()
    print(json.dumps(SearchEngine(args.db).search(args.query), ensure_ascii=False, indent=2))
