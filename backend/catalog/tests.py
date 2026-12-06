from decimal import Decimal

from django.test import TestCase
from django.urls import reverse

from .models import Category, Product, ProductSpecification


class StorefrontProductFeedTests(TestCase):
    def test_feed_returns_active_products_for_react_storefront(self):
        category = Category.objects.create(name="Phones")
        product = Product.objects.create(
            category=category,
            name="Storefront Phone",
            brand="Apple",
            short_description="Live from admin",
            description="Detailed product description",
            price=Decimal("1499.00"),
            sku="PHONE-001",
            stock_quantity=7,
            featured=True,
            is_active=True,
        )
        ProductSpecification.objects.create(
            product=product,
            label="Storage",
            value="256GB",
        )
        Product.objects.create(
            category=category,
            name="Inactive Phone",
            brand="Apple",
            short_description="Should stay hidden",
            description="Hidden from storefront",
            price=Decimal("999.00"),
            sku="PHONE-002",
            stock_quantity=3,
            is_active=False,
        )

        response = self.client.get(reverse("catalog:storefront-products"))

        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertEqual(len(payload["products"]), 1)
        self.assertEqual(payload["products"][0]["id"], product.slug)
        self.assertEqual(payload["products"][0]["category"], category.slug)
        self.assertEqual(payload["products"][0]["short_description"], "Live from admin")
        self.assertEqual(payload["products"][0]["specs"], [["Storage", "256GB"]])


class AdminPortalProductTests(TestCase):
    """Products the admin portal keeps in Supabase's kv_store_bda4aae5 table (catalog/admin_portal.py)."""

    def setUp(self):
        from django.db import connection

        # jsonb as in Supabase; plain text on SQLite
        value_type = "JSONB" if connection.vendor == "postgresql" else "TEXT"
        with connection.cursor() as cursor:
            cursor.execute(f"CREATE TABLE kv_store_bda4aae5 (key TEXT PRIMARY KEY, value {value_type} NOT NULL)")

    def put(self, key, value):
        import json

        from django.db import connection

        cast = "::jsonb" if connection.vendor == "postgresql" else ""
        with connection.cursor() as cursor:
            cursor.execute(
                f"INSERT INTO kv_store_bda4aae5 (key, value) VALUES (%s, %s{cast})",
                [key, json.dumps(value)],
            )

    def portal_product(self, product_id, **overrides):
        product = {
            "id": product_id,
            "name": "Apple iPhone XR",
            "brand": "Apple",
            "model": "iPhone XR",
            "category": "Phones",
            "condition": "New",
            "priceUSD": 175,
            "storageGb": "64GB",
            "batteryHealth": 89,
            "networkLock": "Unlocked",
            "specs": ["Apple A12 Bionic chip", "Face ID"],
            "details": "Best battery life in an iPhone at launch. Six colours.",
            "images": ["https://example.supabase.co/a.jpg", "https://example.supabase.co/b.jpg"],
            "isActive": True,
            "createdAt": "2026-03-09T09:05:03.794Z",
        }
        product.update(overrides)
        return product

    def test_feed_lists_active_portal_products_before_the_django_catalog(self):
        category = Category.objects.create(name="Laptops")
        django_product = Product.objects.create(
            category=category,
            name="Django Laptop",
            brand="Dell",
            short_description="From Django",
            description="From Django",
            price=Decimal("999.00"),
            sku="LAP-001",
            stock_quantity=2,
            is_active=True,
        )
        self.put("shop_product:product_1", self.portal_product("product_1"))
        self.put(
            "shop_product:product_2",
            self.portal_product("product_2", name="Apple iPhone 7", createdAt="2026-03-09T11:15:04.509Z"),
        )
        self.put("shop_product:product_3", self.portal_product("product_3", isActive=False))
        self.put("shop_product:product_4", self.portal_product("product_4", priceUSD=0))
        self.put("admin_session:abc", {"userId": "someone", "id": "x", "name": "x", "isActive": True, "priceUSD": 1})
        self.put("shopXproduct:product_5", self.portal_product("product_5"))

        response = self.client.get(reverse("catalog:storefront-products"))

        self.assertEqual(response.status_code, 200)
        ids = [item["id"] for item in response.json()["products"]]
        self.assertEqual(ids, ["product_2", "product_1", django_product.slug])

    def test_portal_product_is_shaped_for_the_storefront(self):
        self.put("shop_product:product_1", self.portal_product("product_1"))

        item = self.client.get(reverse("catalog:storefront-products")).json()["products"][0]

        self.assertEqual(item["id"], "product_1")
        self.assertEqual(item["slug"], "product_1")
        self.assertIsNone(item["catalog_product_id"])
        self.assertEqual(item["category"], "phones")
        self.assertEqual(item["category_name"], "Phones")
        self.assertEqual(item["price_usd"], "175.00")
        self.assertEqual(item["stock_quantity"], 10)  # saved before the portal had a stock field
        self.assertEqual(item["short_description"], "Best battery life in an iPhone at launch.")
        self.assertEqual(item["description"], "Best battery life in an iPhone at launch. Six colours.")
        self.assertEqual(item["image_url"], "https://example.supabase.co/a.jpg")
        self.assertEqual(len(item["gallery"]), 2)
        self.assertEqual(
            item["specs"][:4],
            [["Model", "iPhone XR"], ["Storage", "64GB"], ["Battery health", "89%"], ["Network", "Unlocked"]],
        )
        self.assertEqual(item["specs"][4:], [["Feature", "Apple A12 Bionic chip"], ["Feature", "Face ID"]])

    def test_portal_stock_count_is_used_when_saved(self):
        self.put("shop_product:product_1", self.portal_product("product_1", stock=0, stock_quantity=0))
        self.put("shop_product:product_2", self.portal_product("product_2", stock="3"))

        items = {item["id"]: item for item in self.client.get(reverse("catalog:storefront-products")).json()["products"]}

        self.assertEqual(items["product_1"]["stock_quantity"], 0)
        self.assertEqual(items["product_2"]["stock_quantity"], 3)

    def test_checkout_prices_portal_products_from_the_portal(self):
        from payments.services import resolve_storefront_product

        self.put("shop_product:product_1", self.portal_product("product_1", priceUSD=175.5))
        self.put("shop_product:product_2", self.portal_product("product_2", isActive=False))

        snapshot = resolve_storefront_product("product_1")

        self.assertEqual(snapshot["price_usd"], Decimal("175.50"))
        self.assertEqual(snapshot["name"], "Apple iPhone XR")
        self.assertEqual(snapshot["sku"], "iPhone XR")
        self.assertEqual(snapshot["stock"], 10)
        self.assertIsNone(snapshot["catalog_product_id"])
        self.assertIsNone(resolve_storefront_product("product_2"))
        self.assertIsNone(resolve_storefront_product("product_missing"))


class AdminPortalTableMissingTests(TestCase):
    def test_feed_and_checkout_work_without_the_portal_table(self):
        from payments.services import resolve_storefront_product

        response = self.client.get(reverse("catalog:storefront-products"))

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["products"], [])
        self.assertIsNone(resolve_storefront_product("product_1"))
        self.assertIsNotNone(resolve_storefront_product("iphone-16-pro-max"))
