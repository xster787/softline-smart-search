"""Run the supplied ten-query smoke check against the local index."""

from __future__ import annotations

from .search import SearchEngine


EXPECTED_VENDOR_PATHS = {
    "astra linux": "/astralinux/",
    "Microsoft Office для дома и бизнеса": "/microsoft/",
    "kaspersky small office security": "/kaspersky/",
    "крипто про csp 5.0": "/kripto-pro/",
    "anydesk": "/anydesk/",
    "кибер бэкап": "/cyberprotect/",
    "сканер-вс": "/npo-echelon/",
    "мтс": "/webinar/",
    "max patrol": "/positive-technologies/",
    "365": "/microsoft/",
}
SIMILAR_QUERIES = {
    "лицензия астра линукс": "/astralinux/",
    "Astra Linux SE 1.8": "/astralinux/",
    "офис для дома и бизнеса": "/microsoft/",
    "Microsoft Office Home and Business": "/microsoft/",
    "касперский малый офис": "/kaspersky/",
    "Kasperski Small Office Security": "/kaspersky/",
    "CryptoPro CSP 5": "/kripto-pro/",
    "Any Desk": "/anydesk/",
    "энидеск": "/anydesk/",
    "кибербэкап": "/cyberprotect/",
    "сканер-вс 7": "/npo-echelon/",
    "MTS Link": "/webinar/",
    "макспатрол": "/positive-technologies/",
    "office 365": "/microsoft/",
}


def main() -> None:
    engine = SearchEngine()
    failed = 0
    for query, expected_path in EXPECTED_VENDOR_PATHS.items():
        result = engine.search(query)
        products = result["products"]
        valid = (
            len(products) >= 4
            and len({item["id"] for item in products[:4]}) == 4
            and expected_path in products[0]["url"]
            and products[0]["match_type"] == "match"
            and all(item["price"] > 0 and item["url"] for item in products[:4])
        )
        print(f"{'PASS' if valid else 'FAIL'} {query}: {products[0]['title']}")
        failed += not valid

    for query, expected_path in SIMILAR_QUERIES.items():
        products = engine.search(query)["products"]
        valid = (
            len(products) >= 4
            and len({item["id"] for item in products[:4]}) == 4
            and expected_path in products[0]["url"]
            and products[0]["match_type"] == "match"
        )
        print(f"{'PASS' if valid else 'FAIL'} похожий запрос: {query}")
        failed += not valid

    server = engine.search("сервер")["products"][:4]
    server_valid = all(
        item["category"] == "Rack-серверы"
        and "Рабочая станция" not in item["title"]
        for item in server
    )
    print(f"{'PASS' if server_valid else 'FAIL'} сервер: четыре серверные модели")
    failed += not server_valid
    server_software = engine.search("серверное ПО")["products"][:4]
    software_valid = all(item["category"] == "Серверное ПО" for item in server_software)
    print(f"{'PASS' if software_valid else 'FAIL'} серверное ПО: профильная категория")
    failed += not software_valid

    astra_key = engine.search("astra linux")["products"][0]["product_key"]
    astra_options = engine.variants(astra_key)
    astra_filtered = engine.variants(
        astra_key,
        {"purpose": "Рабочая станция", "license_type": "Полная версия", "duration": "12 мес."},
    )
    astra_valid = (
        astra_options["total_variants"] > 1
        and astra_filtered["matching_variants"] > 0
        and all(
            item["attributes"].get("purpose") == "Рабочая станция"
            and item["attributes"].get("license_type") == "Полная версия"
            and item["attributes"].get("duration") == "12 мес."
            for item in astra_filtered["items"]
        )
    )
    print(f"{'PASS' if astra_valid else 'FAIL'} Astra Linux: фильтры лицензии")
    failed += not astra_valid

    kaspersky_key = engine.search("kaspersky small office security")["products"][0]["product_key"]
    renewal = engine.variants(kaspersky_key, {"license_type": "Продление"})
    renewal_valid = (
        renewal["matching_variants"] > 0
        and bool(renewal["warning"])
        and all(item["attributes"].get("license_type") == "Продление" for item in renewal["items"])
    )
    print(f"{'PASS' if renewal_valid else 'FAIL'} Kaspersky: продление отмечено отдельно")
    failed += not renewal_valid
    kaspersky_results = engine.search("kaspersky small office security")["products"][:4]
    alternatives_valid = (
        len(kaspersky_results) == 4
        and all(item["category"] == "Антивирусы для организаций" for item in kaspersky_results)
        and all(item["vendor"] == "PRO32" for item in kaspersky_results[1:])
    )
    print(f"{'PASS' if alternatives_valid else 'FAIL'} Kaspersky: альтернативы из категории защиты")
    failed += not alternatives_valid

    quality_cases = {
        "MDaemon: кириллическое название и четыре SKU": (
            (mdaemon := engine.search("мдаемон"))["understood_query"] == "mdaemon"
            and len({item["id"] for item in mdaemon["products"]}) == 4
            and mdaemon["products"][0]["title"].startswith("MDaemon")
        ),
        "Astra: полные лицензии первыми при выборе назначения": (
            bool((workstation := engine.variants(astra_key, {"purpose": "Рабочая станция"}))["items"])
            and workstation["items"][0]["attributes"].get("license_type") == "Полная версия"
        ),
        "Office: только офисные пакеты": all(
            item["category"] in {
                "Офисные пакеты программ Microsoft Office", "Другое офисное ПО"
            }
            for item in engine.search("Microsoft Office для дома и бизнеса")["products"]
        ),
        "Microsoft 365: без посторонних Family": all(
            item["category"] in {
                "Офисные пакеты программ Microsoft Office", "Другое офисное ПО"
            }
            for item in engine.search("365")["products"]
        ),
        "КриптоПро: четыре лицензии CSP 5.0": all(
            item["category"] == "Программы для защиты информации"
            and item["license_type"] == "Полная версия"
            and "5.0" in item["title"]
            for item in engine.search("крипто про csp 5.0")["products"]
        ),
        "Антивирус: только профильная категория": all(
            item["category"] == "Антивирусы для организаций"
            for item in engine.search("антивирь")["products"]
        ) and engine.search("антивирь")["products"][0]["title"].startswith(
            "Kaspersky Small Office Security новая лицензия"
        ),
        "Опечатка серверр: серверное оборудование": all(
            item["category"] == "Rack-серверы"
            for item in engine.search("серверр")["products"]
        ),
        "Нулевой запрос: без ложной релевантности": (
            (empty := engine.search("несуществующий товар абракадабра"))["matched_product_count"] == 0
            and len(empty["products"]) == 4
            and all(item["match_type"] == "catalog" for item in empty["products"])
            and bool(empty["guidance"]["actions"])
        ),
        "Уточнение антивируса: работает переключение": (
            engine.search("антивирус для организации")["matched_product_count"] > 0
            and all(
                item["category"] == "Антивирусы для дома"
                for item in engine.search("антивирус для дома")["products"]
            )
        ),
        "Astra: четыре разных назначения одной ОС": (
            len({item["purpose"] for item in engine.search("astra linux")["products"]}) == 4
            and all(
                item["license_type"] == "Полная версия"
                for item in engine.search("astra linux")["products"]
            )
        ),
        "СКАНЕР-ВС: четыре полные лицензии": all(
            item["vendor"] == "НПО «Эшелон»"
            and item["license_type"] == "Полная версия"
            for item in engine.search("сканер-вс")["products"]
        ),
        "AnyDesk: Solo, Standard, Advanced": all(
            tier in item["title"]
            for item, tier in zip(
                engine.search("anydesk")["products"][:3],
                ("Solo", "Standard", "Advanced"),
            )
        ),
        "MaxPatrol: продление обозначено": (
            engine.search("max patrol")["products"][0]["license_type"] == "Продление"
            and "продлен" in engine.search("max patrol")["guidance"]["message"]
        ),
        "МТС Линк: четвёртая карточка — видеовстречи": (
            engine.search("мтс")["products"][3]["vendor"] == "СКБ Контур"
        ),
        "Подсказки: четыре SKU Astra при вводе": (
            len(engine.suggest("аст")) == 4
            and len({item["url"] for item in engine.suggest("аст")}) == 4
        ),
    }
    query_intents = {
        "программа для сервера": ("server_software", "Серверное ПО"),
        "Кибер Бэкап для физического сервера": ("cyber_backup", "Кибер Бэкап"),
        "почтовый сервер": ("mail_server", "MDaemon"),
        "сервер DEPO": ("server_hardware", "DEPO"),
        "rack server": ("server_hardware", "Rack-серверы"),
        "винда": ("windows", "Microsoft Windows"),
        "антивирус для домашнего компьютера": ("antivirus_home", "Антивирусы для дома"),
        "Кибер Бэкап для виртуальных машин": ("cyber_backup", "для виртуальной машины"),
        "MDaemno": ("general", "MDaemon"),
    }
    for query, (intent, expected) in query_intents.items():
        result = engine.search(query)
        products = result["products"]
        quality_cases[query] = (
            result["intent"] == intent
            and len({product["id"] for product in products}) == 4
            and products[0]["match_type"] == "match"
            and expected in (products[0]["title"] + products[0]["category"])
        )

    missing_brand = engine.search("сервер Dell")
    quality_cases["Сервер без нужного бренда: альтернативы состоят из серверов"] = (
        missing_brand["matched_product_count"] == 0
        and len({product["id"] for product in missing_brand["products"]}) == 4
        and all(
            product["match_type"] == "alternative" and product["category"] == "Rack-серверы"
            for product in missing_brand["products"]
        )
    )

    for query in ("Linux", "линукс", "линукса", "линуксс", "линух"):
        result = engine.search(query)
        quality_cases[query] = (
            len({item["id"] for item in result["products"]}) == 4
            and all(
                item["match_type"] == "match"
                and item["title"].casefold().startswith(("astra linux", "ublinux"))
                for item in result["products"]
            )
        )
    for query in ("Касперский", "Kaspersky", "антивирус Касперского", "касперсикй"):
        result = engine.search(query)
        quality_cases[query] = (
            len({item["id"] for item in result["products"]}) == 4
            and all(item["vendor"] == "«Лаборатория Касперского»" for item in result["products"])
        )
    quality_cases["Слабое сходство: правка не подменяет неизвестное слово"] = (
        engine.search("аброкадабра")["corrected_query"] is None
        and engine.search("аброкадабра")["matched_product_count"] == 0
    )
    quality_cases["ПО для Linux: явное название приложения сохраняет приоритет"] = (
        engine.search("nanoCAD для Linux")["products"][0]["vendor"] == "Нанософт Разработка"
    )

    for query in ("ПО", "софт", "программное обеспечение", "software"):
        products = engine.search(query)["products"]
        quality_cases[query] = (
            len({item["id"] for item in products}) == 4
            and len({item["category"] for item in products}) == 4
            and all(item["match_type"] == "match" for item in products)
        )
    for query, vendor in {
        "нанокат": "Нанософт Разработка",
        "эпсон": "Epson",
        "корел": "Corel Corporation",
        "интел": "Intel",
        "асус": "ASUS",
    }.items():
        result = engine.search(query)
        quality_cases[query] = (
            result["matched_product_count"] >= 1
            and result["products"][0]["vendor"] == vendor
        )
    for query in ("STS", "СТС", "МТК", "СТС Линк"):
        result = engine.search(query)
        quality_cases[query] = (
            result["corrected_query"] is None
            and result["matched_product_count"] == 0
            and len({item["id"] for item in result["products"]}) == 4
            and result["query_suggestions"][0]["query"] == "МТС Линк"
            and result["products"][0]["vendor"] == "МТС Линк"
            and result["products"][0]["match_type"] == "alternative"
        )
    quality_cases["Латинская аббревиатура из названия производителя"] = (
        engine.search("MTS")["products"][0]["vendor"] == "МТС Линк"
    )
    quality_cases["Подсказка для незаконченного русскоязычного названия"] = (
        bool((suggestions := engine.suggest("нанока")))
        and all("nanocad" in item["title"].casefold() for item in suggestions)
    )

    quality_cases["Смешанная раскладка в названии"] = (
        engine.search("nаnocad")["products"][0]["vendor"] == "Нанософт Разработка"
    )
    quality_cases["Поиск по задаче и категории"] = (
        engine.search("утилита для восстановления данных")["products"][0]["category"]
        == "Программное обеспечение для восстановления данных"
    )
    quality_cases["По бренду сначала основная лицензия"] = (
        engine.search("криптопро")["products"][0]["license_type"] == "Полная версия"
    )

    for query in ("Astra", "астра", "Linux"):
        recommendation = engine.search(query)["related"]
        quality_cases[f"{query}: сопутствующее предложение к Astra Linux"] = (
            bool(recommendation)
            and recommendation[0]["title"].startswith("КриптоПро CSP для Astra Linux SE")
            and bool(recommendation[0]["source_url"])
        )
    quality_cases["KTM: без подмены аббревиатуры"] = (
        not engine.search("KTM")["query_suggestions"]
    )

    for label, valid in quality_cases.items():
        print(f"{'PASS' if valid else 'FAIL'} {label}")
        failed += not valid

    with engine._connect() as db:
        astra_related = engine.search("astra linux")["related"]
        server_related = engine.search("сервер")["related"]
        related_valid = bool(astra_related and server_related) and all(
            db.execute("SELECT license_type FROM offers WHERE id = ?", (item["id"],)).fetchone()[0]
            == "Полная версия"
            for item in astra_related + server_related
        )
    print(f"{'PASS' if related_valid else 'FAIL'} Допродажа: только полные лицензии")
    failed += not related_valid
    if failed:
        raise SystemExit(f"{failed} checks failed")
    print("All 88 checks passed")


if __name__ == "__main__":
    main()
