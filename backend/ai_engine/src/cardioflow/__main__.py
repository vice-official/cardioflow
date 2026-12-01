"""Локальная проверка запуска без внешних зависимостей."""

import json


def main() -> None:
    sample = {"case_id": "synthetic-001", "synthetic": True}
    print(json.dumps(sample))


if __name__ == "__main__":
    main()
