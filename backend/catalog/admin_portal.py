"""Products managed in the admin portal (/secure-admin-portal-xyz/).

The portal saves products through the Supabase Edge Function `make-server-bda4aae5`, which keeps
each one as a JSON value under the key `shop_product:<id>` in the `kv_store_bda4aae5` table. That
table lives in the same Postgres database Django uses, so the storefront feed and checkout read the
products from it directly. Django only reads here; the portal stays the one place to edit them.
"""

import json
import logging
from decimal import Decimal, InvalidOperation

from django.conf import settings
from django.db import DatabaseError, connection, transaction
from django.utils.text import slugify

logger = logging.getLogger(__name__)

KV_TABLE = "kv_store_bda4aae5"
KEY_PREFIX = "shop_product:"
TWOPLACES = Decimal("0.01")

# Shown first on the product page, in this order, when the portal has a value for them.
DETAIL_SPECS = (
    ("Model", "model", ""),
    ("Storage", "storageGb", ""),
    ("Battery health", "batteryHealth", "%"),
    ("Network", "networkLock", ""),
)


def _decode(value):
    # jsonb comes back from psycopg as a dict; SQLite (tests, local) stores the JSON as text
    if isinstance(value, (bytes, str)):
        try:
            value = json.loads(value)
        except ValueError:
            return None
    return value if isinstance(value, dict) else None


def _query(sql, params):
    """Run a read on the portal's table. None when the table isn't there (local SQLite, tests)."""
    try:
        # a savepoint, so a missing table can't break a surrounding transaction
        with transaction.atomic(), connection.cursor() as cursor:
            cursor.execute(sql, params)
            return cursor.fetchall()
    except DatabaseError as error:
        logger.debug("Admin portal products unavailable: %s", error)
        return None


def _price_usd(product):
    for field in ("priceUSD", "priceUsd", "price_usd", "price"):
        raw = product.get(field)
        if raw in (None, ""):
            continue
        try:
            price = Decimal(str(raw)).quantize(TWOPLACES)
        except (InvalidOperation, ValueError):
            return None
        return price if price > 0 else None
    return None


def _stock(product):
    for field in ("stock_quantity", "stockQuantity", "stock"):
        raw = product.get(field)
        if raw in (None, ""):
            continue
        try:
            return max(int(float(raw)), 0)
        except (TypeError, ValueError):
            break
    # products saved before the portal had a stock field
    return settings.ADMIN_PORTAL_DEFAULT_STOCK


def _is_listable(product):
    return bool(product.get("isActive")) and bool(product.get("id")) and bool(product.get("name")) and _price_usd(product) is not None


def active_products():
    """The portal's active products, newest first, as the portal stores them."""
    rows = _query(
        f"SELECT value FROM {KV_TABLE} WHERE key LIKE %s ESCAPE '\\'",
        [KEY_PREFIX.replace("_", "\\_") + "%"],
    )
    products = [product for (value,) in rows or [] if (product := _decode(value)) and _is_listable(product)]
    products.sort(key=lambda product: str(product.get("createdAt") or ""), reverse=True)
    return products


def get_active_product(product_id):
    """One active portal product by its id (for example `product_1773047103794`), or None."""
    if not product_id:
        return None
    rows = _query(f"SELECT value FROM {KV_TABLE} WHERE key = %s", [f"{KEY_PREFIX}{product_id}"])
    product = _decode(rows[0][0]) if rows else None
    return product if product and _is_listable(product) else None


def _specs(product):
    specs = []
    for label, field, suffix in DETAIL_SPECS:
        value = product.get(field)
        if value not in (None, ""):
            specs.append([label, f"{value}{suffix}"])
    for entry in product.get("specs") or []:
        if isinstance(entry, str) and entry.strip():
            specs.append(["Feature", entry.strip()])
        elif isinstance(entry, (list, tuple)) and len(entry) >= 2:
            specs.append([str(entry[0]), str(entry[1])])
        elif isinstance(entry, dict) and entry.get("label") and entry.get("value"):
            specs.append([str(entry["label"]), str(entry["value"])])
    return specs


def _images(product):
    candidates = [product.get("image"), product.get("imageUrl"), *(product.get("images") or [])]
    images = []
    for url in candidates:
        if isinstance(url, str) and url.strip() and url.strip() not in images:
            images.append(url.strip())
    return images


def storefront_payload(product):
    """A portal product in the shape of the storefront feed (catalog.views)."""
    description = str(product.get("details") or product.get("description") or "").strip()
    short_description = str(product.get("shortDescription") or "").strip()
    if not short_description and description:
        first_sentence = description.split(". ")[0].rstrip(".")
        short_description = f"{first_sentence}."
    category_name = str(product.get("category") or "Phones").strip()
    images = _images(product)
    return {
        "id": str(product["id"]),
        "catalog_product_id": None,
        "slug": str(product["id"]),
        "name": str(product["name"]),
        "brand": str(product.get("brand") or ""),
        "category": slugify(category_name) or "phones",
        "category_name": category_name,
        "condition": str(product.get("condition") or "New"),
        "price_usd": str(_price_usd(product)),
        "stock_quantity": _stock(product),
        "featured": bool(product.get("featured")),
        "badge": str(product.get("badge") or ""),
        "short_description": short_description,
        "description": description,
        "image_url": images[0] if images else "",
        "gallery": images,
        "specs": _specs(product),
    }


def checkout_snapshot(product):
    """What checkout needs (payments.services.resolve_storefront_product), priced server-side."""
    return {
        "catalog_product_id": None,
        "name": str(product["name"]),
        "sku": str(product.get("sku") or product.get("model") or product["id"])[:80],
        "price_usd": _price_usd(product),
        "stock": _stock(product),
    }
