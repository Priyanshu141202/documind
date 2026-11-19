from app.services.code_analyzer import analyze_project

FILES = {
    "app/main.py": (
        '"""Entry point."""\n'
        "from fastapi import FastAPI\n"
        "from app.routers import items\n"
        "app = FastAPI()\n"
        "app.include_router(items.router)\n"
    ),
    "app/routers/items.py": (
        "from fastapi import APIRouter\n"
        "from app.models import Item\n"
        'router = APIRouter(prefix="/items")\n'
        '@router.get("/{item_id}")\n'
        "def get_item(item_id: int):\n    return item_id\n"
        '@router.post("")\n'
        "async def create_item():\n    return {}\n"
    ),
    "app/models.py": (
        "from sqlalchemy import Column, Integer, String\n"
        "from sqlalchemy.orm import DeclarativeBase\n"
        "class Base(DeclarativeBase): pass\n"
        "class Item(Base):\n"
        '    __tablename__ = "items"\n'
        "    id = Column(Integer, primary_key=True)\n"
        "    name = Column(String)\n"
    ),
}


def test_routes_models_and_dependencies_are_found():
    chunks = analyze_project(FILES)
    text = "\n".join(c.content for c in chunks)
    assert "GET /items/{item_id}" in text
    assert "POST /items" in text
    assert "table 'items'" in text and "id, name" in text
    assert "app/routers/items.py -> app/models.py" in text
    assert "fastapi" in text and "sqlalchemy" in text
