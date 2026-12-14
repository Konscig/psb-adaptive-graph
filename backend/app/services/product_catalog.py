"""Product catalog loaded from the project data dictionary."""

import json
from functools import lru_cache
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.persistence.models import Product

_PROJECT_ROOT = Path(__file__).resolve().parents[3]
_CATALOG_PATH = _PROJECT_ROOT / "data" / "products" / "v1" / "catalog.json"

_PRODUCT_GUIDES = {
    "NBS-DMS": ("Добровольное медицинское страхование сотрудников.", "Есть ли у компании действующая программа медицинского страхования и кого она покрывает?"),
    "NBS-NS": ("Страхование от несчастных случаев для выбранной группы людей.", "Какие группы сотрудников и риски компания хотела бы покрыть?"),
    "BANK-CONTEXT-SETTLEMENT": ("Расчётный счёт для операций компании.", "Где сейчас проходят основные расчёты и какие операции важны?"),
    "BANK-GUARANTEE": ("Банковская гарантия для обеспечения обязательств.", "Есть ли действующие контракты с требованием обеспечения?"),
    "BANK-FACTORING-DOMESTIC": ("Финансирование под уступку внутренней дебиторской задолженности.", "Есть ли отсрочка оплаты от российских покупателей?"),
    "BANK-FACTORING-INTERNATIONAL": ("Финансирование под уступку задолженности по международным поставкам.", "Есть ли экспортные поставки с отсрочкой оплаты?"),
    "BANK-LEASING": ("Приобретение имущества с использованием лизинга.", "Планируется ли обновление оборудования или транспорта?"),
    "BANK-PAYROLL": ("Организация выплат заработной платы сотрудникам.", "Как сейчас устроены регулярные выплаты сотрудникам?"),
    "BANK-LETTERS-OF-CREDIT": ("Аккредитив как форма расчётов по сделке.", "Есть ли сделки, где сторонам нужны условия раскрытия платежа?"),
}


def product_guide(code: str) -> tuple[str, str]:
    return _PRODUCT_GUIDES.get(code, (
        "Описание и условия продукта пока не внесены в каталог.",
        "Какую задачу клиента должен решать этот продукт? Уточните у владельца продукта условия и ограничения.",
    ))


@lru_cache(maxsize=1)
def load_product_catalog() -> tuple[dict[str, Any], ...]:
    payload = json.loads(_CATALOG_PATH.read_text(encoding="utf-8"))
    products = payload.get("products")
    if not isinstance(products, list):
        raise ValueError("Product catalog must contain a products list")
    return tuple(products)


def normalize_product_label(value: str | None) -> str:
    return " ".join((value or "").casefold().replace("ё", "е").split())


def resolve_catalog_product(kind: str, name: str | None, subtype: str | None = None) -> dict[str, Any] | None:
    """Resolve a source label or schema NBS + subtype pair to a catalog entry."""
    name_key = normalize_product_label(name)
    subtype_key = normalize_product_label(subtype)
    if kind == "nbs" and subtype_key:
        for item in load_product_catalog():
            labels = {item.get("source_label", ""), item.get("name", ""), *item.get("aliases", [])}
            if item.get("kind") == "nbs" and subtype_key in {normalize_product_label(label) for label in labels}:
                return item
    for item in load_product_catalog():
        if item.get("kind") != kind:
            continue
        labels = {item.get("source_label", ""), item.get("name", ""), *item.get("aliases", [])}
        if name_key and name_key in {normalize_product_label(label) for label in labels}:
            return item
    return None


def ensure_product_catalog(session: Session) -> dict[str, Product]:
    """Create missing catalog entries and refresh labels from the checked-in catalog."""
    existing = {product.code: product for product in session.scalars(select(Product))}
    result: dict[str, Product] = {}
    for item in load_product_catalog():
        code = item["code"]
        metadata = {
            "category": item.get("category"),
            "source_label": item.get("source_label", item["name"]),
            "source_cell": item.get("source_cell"),
            "context_aliases": sorted({
                str(alias).strip()
                for alias in [item.get("source_label", item["name"]), *item.get("aliases", [])]
                if str(alias).strip()
            }),
        }
        product = existing.get(code)
        if product is None:
            product = Product(
                code=code,
                product_kind=item["kind"],
                name=item["name"],
                subtype=item.get("subtype"),
                metadata_json=metadata,
            )
            session.add(product)
            session.flush()
            existing[code] = product
        else:
            product.product_kind = item["kind"]
            product.name = item["name"]
            product.subtype = item.get("subtype")
            product.metadata_json = metadata
        result[code] = product
    return result


def serialize_product(product: Product) -> dict[str, Any]:
    metadata = product.metadata_json or {}
    description, question = product_guide(product.code)
    return {
        "product_id": str(product.product_id),
        "code": product.code,
        "name": product.name,
        "kind": product.product_kind,
        "category": metadata.get("category"),
        "source_label": metadata.get("source_label", product.name),
        "source_cell": metadata.get("source_cell"),
        "description": description,
        "qualification_question": question,
        "terms_status": "Тарифы, требования и ограничения ожидают подтверждения владельцем продукта.",
    }
