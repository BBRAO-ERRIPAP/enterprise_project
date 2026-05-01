"""
test_integration.py — Integration Tests
=========================================
Tests the full request→service→database→response cycle.
Uses FastAPI TestClient with a real SQLite in-memory database.
"""

import os
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

os.environ["ENVIRONMENT"] = "test"
os.environ["DATABASE_URL"] = "sqlite:///./integration_test.db"
os.environ["SECRET_KEY"] = "integration-test-secret-key-32chars!!"
os.environ["LOG_FORMAT"] = "text"
os.environ["LOG_LEVEL"] = "WARNING"
os.environ["RATE_LIMIT_REQUESTS"] = "10000"

from fastapi.testclient import TestClient
from src.app import create_app
from src.database.database import Base, create_all_tables, drop_all_tables, engine

app = create_app()
client = TestClient(app, raise_server_exceptions=True)

TENANT_HEADERS = {"X-Tenant-ID": "tenant-test"}
ADMIN_EMAIL = "admin@test.com"
ADMIN_PASSWORD = "AdminPass1!"
USER_EMAIL = "user@test.com"
USER_PASSWORD = "UserPass1!"


def _register(email: str, password: str, role: str = "user") -> dict:
    resp = client.post("/api/v1/auth/register", json={
        "email": email,
        "password": password,
        "full_name": "Test User",
        "tenant_id": "tenant-test",
    }, headers=TENANT_HEADERS)
    return resp.json()


def _login(email: str, password: str) -> str:
    resp = client.post("/api/v1/auth/login", json={
        "email": email,
        "password": password,
        "tenant_id": "tenant-test",
    }, headers=TENANT_HEADERS)
    return resp.json()["access_token"]


class TestSetup(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        drop_all_tables()
        create_all_tables()

        # Seed default tenant
        from src.database.database import get_db_context
        from src.models.models import Tenant
        with get_db_context() as db:
            t = Tenant(id="tenant-test", name="Test Tenant", slug="test")
            db.add(t)
            db.commit()


class TestHealthEndpoint(TestSetup):

    def test_health_returns_200(self):
        resp = client.get("/health")
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertIn(data["status"], ("healthy", "degraded"))
        self.assertEqual(data["version"], "1.0.0")

    def test_health_has_database_field(self):
        resp = client.get("/health")
        self.assertIn("database", resp.json())


class TestAuthEndpoints(TestSetup):

    def test_register_success(self):
        resp = client.post("/api/v1/auth/register", json={
            "email": "newuser@test.com",
            "password": "NewUser1!",
            "full_name": "New User",
            "tenant_id": "tenant-test",
        }, headers=TENANT_HEADERS)
        self.assertEqual(resp.status_code, 201)
        data = resp.json()
        self.assertEqual(data["email"], "newuser@test.com")
        self.assertIn("id", data)

    def test_register_duplicate_email(self):
        payload = {"email": "dup@test.com", "password": "DupUser1!", "full_name": "Dup"}
        client.post("/api/v1/auth/register", json=payload, headers=TENANT_HEADERS)
        resp = client.post("/api/v1/auth/register", json=payload, headers=TENANT_HEADERS)
        self.assertEqual(resp.status_code, 409)

    def test_login_returns_tokens(self):
        client.post("/api/v1/auth/register", json={
            "email": ADMIN_EMAIL, "password": ADMIN_PASSWORD,
            "full_name": "Admin", "tenant_id": "tenant-test",
        }, headers=TENANT_HEADERS)
        resp = client.post("/api/v1/auth/login", json={
            "email": ADMIN_EMAIL, "password": ADMIN_PASSWORD, "tenant_id": "tenant-test",
        }, headers=TENANT_HEADERS)
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertIn("access_token", data)
        self.assertIn("refresh_token", data)

    def test_login_wrong_password(self):
        resp = client.post("/api/v1/auth/login", json={
            "email": ADMIN_EMAIL, "password": "wrongpass", "tenant_id": "tenant-test",
        }, headers=TENANT_HEADERS)
        self.assertEqual(resp.status_code, 401)

    def test_me_requires_auth(self):
        resp = client.get("/api/v1/auth/me", headers=TENANT_HEADERS)
        self.assertEqual(resp.status_code, 401)  # no bearer token = 401 Unauthorized

    def test_me_with_token(self):
        # Ensure user exists
        client.post("/api/v1/auth/register", json={
            "email": ADMIN_EMAIL, "password": ADMIN_PASSWORD,
            "full_name": "Admin", "tenant_id": "tenant-test",
        }, headers=TENANT_HEADERS)
        token = _login(ADMIN_EMAIL, ADMIN_PASSWORD)
        resp = client.get("/api/v1/auth/me",
                          headers={**TENANT_HEADERS, "Authorization": f"Bearer {token}"})
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.json()["email"], ADMIN_EMAIL)


class TestProductEndpoints(TestSetup):

    def setUp(self):
        # Ensure admin user exists and is logged in
        client.post("/api/v1/auth/register", json={
            "email": ADMIN_EMAIL, "password": ADMIN_PASSWORD,
            "full_name": "Admin", "tenant_id": "tenant-test",
        }, headers=TENANT_HEADERS)
        token = _login(ADMIN_EMAIL, ADMIN_PASSWORD)

        # Manually upgrade role to admin for product write permissions
        from src.database.database import get_db_context
        from src.models.models import User, UserRole
        with get_db_context() as db:
            user = db.query(User).filter(User.email == ADMIN_EMAIL).first()
            if user:
                user.role = UserRole.ADMIN
                db.commit()

        self.token = _login(ADMIN_EMAIL, ADMIN_PASSWORD)
        self.auth_headers = {**TENANT_HEADERS, "Authorization": f"Bearer {self.token}"}

    def _create_product(self, name="Widget", price=19.99):
        return client.post("/api/v1/products/", json={
            "sku": f"SKU-{name[:4].upper()}", "name": name,
            "price": price, "stock": 50, "category": "electronics",
        }, headers=self.auth_headers)

    def test_create_product(self):
        resp = self._create_product("Gadget Pro")
        self.assertEqual(resp.status_code, 201)
        data = resp.json()
        self.assertEqual(data["name"], "Gadget Pro")
        self.assertIn("id", data)

    def test_list_products(self):
        self._create_product("Listed Item")
        resp = client.get("/api/v1/products/", headers=self.auth_headers)
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertIn("items", data)
        self.assertIn("total", data)

    def test_get_product_by_id(self):
        created = self._create_product("Fetchable").json()
        resp = client.get(f"/api/v1/products/{created['id']}", headers=self.auth_headers)
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.json()["id"], created["id"])

    def test_get_nonexistent_product(self):
        resp = client.get("/api/v1/products/doesnotexist", headers=self.auth_headers)
        self.assertEqual(resp.status_code, 404)

    def test_update_product(self):
        created = self._create_product("To Update").json()
        resp = client.patch(f"/api/v1/products/{created['id']}",
                            json={"price": 29.99}, headers=self.auth_headers)
        self.assertEqual(resp.status_code, 200)
        self.assertAlmostEqual(resp.json()["price"], 29.99)

    def test_delete_product(self):
        created = self._create_product("To Delete").json()
        resp = client.delete(f"/api/v1/products/{created['id']}", headers=self.auth_headers)
        self.assertEqual(resp.status_code, 204)


class TestOrderEndpoints(TestSetup):

    def setUp(self):
        client.post("/api/v1/auth/register", json={
            "email": ADMIN_EMAIL, "password": ADMIN_PASSWORD,
            "full_name": "Admin", "tenant_id": "tenant-test",
        }, headers=TENANT_HEADERS)

        from src.database.database import get_db_context
        from src.models.models import User, UserRole
        with get_db_context() as db:
            user = db.query(User).filter(User.email == ADMIN_EMAIL).first()
            if user:
                user.role = UserRole.ADMIN
                db.commit()

        self.token = _login(ADMIN_EMAIL, ADMIN_PASSWORD)
        self.auth_headers = {**TENANT_HEADERS, "Authorization": f"Bearer {self.token}"}

        # Create product for orders
        resp = client.post("/api/v1/products/", json={
            "sku": "ORD-SKU", "name": "Order Product",
            "price": 10.0, "stock": 100, "category": "test",
        }, headers=self.auth_headers)
        self.product_id = resp.json()["id"]

    def test_place_order(self):
        resp = client.post("/api/v1/orders/", json={
            "items": [{"product_id": self.product_id, "quantity": 2}],
        }, headers=self.auth_headers)
        self.assertEqual(resp.status_code, 201)
        data = resp.json()
        self.assertAlmostEqual(data["total"], 20.0)
        self.assertEqual(data["status"], "pending")

    def test_order_reduces_stock(self):
        # Get initial stock
        p = client.get(f"/api/v1/products/{self.product_id}", headers=self.auth_headers).json()
        initial_stock = p["stock"]

        client.post("/api/v1/orders/", json={
            "items": [{"product_id": self.product_id, "quantity": 5}],
        }, headers=self.auth_headers)

        p_after = client.get(f"/api/v1/products/{self.product_id}", headers=self.auth_headers).json()
        self.assertEqual(p_after["stock"], initial_stock - 5)

    def test_list_orders(self):
        resp = client.get("/api/v1/orders/", headers=self.auth_headers)
        self.assertEqual(resp.status_code, 200)
        self.assertIn("items", resp.json())


if __name__ == "__main__":
    unittest.main(verbosity=2)
