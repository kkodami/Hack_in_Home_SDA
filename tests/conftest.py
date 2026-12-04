"""Общие фикстуры: каждый тест начинается с пустых счётчиков обращений к модели и лимитов частоты."""
import pytest

from architect import api, llm


@pytest.fixture(autouse=True)
def _fresh_limits():
    llm.budget.reset()
    api.limiter.reset()
    api.ai_limiter.reset()
    yield
