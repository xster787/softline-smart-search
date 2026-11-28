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
    if failed:
        raise SystemExit(f"{failed} checks failed")
    print("All 11 checks passed")


if __name__ == "__main__":
    main()
