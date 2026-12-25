import pytest

from store import Store


def test_get_returns_saved_value():
    store = Store()
    store.set("name", "Ada")
    assert store.get("name") == "Ada"


def test_set_replaces_old_value():
    store = Store()
    store.set("name", "Ada")
    store.set("name", "Grace")
    assert store.get("name") == "Grace"


def test_missing_key_raises_key_error():
    with pytest.raises(KeyError):
        Store().get("missing")


def test_empty_string_is_a_real_value():
    store = Store()
    store.set("name", "")
    assert store.get("name") == ""


def test_stores_do_not_share_data():
    first = Store()
    second = Store()
    first.set("name", "Ada")
    with pytest.raises(KeyError):
        second.get("name")
