"""pytest fixtures in a ``conftest.py``, as pytest's documentation writes
them: scoped, yielding, parametrised and factory fixtures."""

import sqlite3

import pytest


@pytest.fixture(scope="session")
def database(tmp_path_factory):
    path = tmp_path_factory.mktemp("data") / "test.db"
    connection = sqlite3.connect(path)
    yield connection
    connection.close()


@pytest.fixture
def cursor(database):
    cursor = database.cursor()
    yield cursor
    database.rollback()


@pytest.fixture(params=["sqlite", "memory"])
def backend(request):
    return request.param


@pytest.fixture
def make_customer():
    created = []

    def _make_customer(name, orders=0):
        customer = {"name": name, "orders": orders}
        created.append(customer)
        return customer

    yield _make_customer
    created.clear()
