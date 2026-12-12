import pytest

from bookshop.settings import Settings


def test_missing_variables_keep_the_defaults():
    assert Settings.from_env({}) == Settings()


def test_variables_override_the_defaults():
    settings = Settings.from_env({"BOOKSHOP_PAGE_SIZE": "5", "BOOKSHOP_NAME": "shop"})
    assert (settings.page_size, settings.service_name) == (5, "shop")


@pytest.mark.parametrize("raw", ["0", "-3", "ten"])
def test_a_size_that_is_not_a_positive_number_is_refused_by_name(raw):
    with pytest.raises(ValueError, match="BOOKSHOP_PAGE_SIZE"):
        Settings.from_env({"BOOKSHOP_PAGE_SIZE": raw})
