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


def main() -> None:
    engine = SearchEngine()
    failed = 0
    for query, expected_path in EXPECTED_VENDOR_PATHS.items():
        result = engine.search(query)
        products = result["products"]
        valid = (
            len(products) >= 4
            and len({item["product_key"] for item in products[:4]}) == 4
            and expected_path in products[0]["url"]
            and products[0]["match_type"] == "match"
            and all(item["price"] > 0 and item["url"] for item in products[:4])
        )
        print(f"{'PASS' if valid else 'FAIL'} {query}: {products[0]['title']}")
        failed += not valid

    server = engine.search("сервер")["products"][:4]
    server_valid = all(
        item["category"] == "Rack-серверы"
        and "Рабочая станция" not in item["title"]
        for item in server
    )
    print(f"{'PASS' if server_valid else 'FAIL'} сервер: четыре серверные модели")
    failed += not server_valid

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
    if failed:
        raise SystemExit(f"{failed} checks failed")
    print("All 14 checks passed")


if __name__ == "__main__":
    main()
