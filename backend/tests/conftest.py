import uuid
from datetime import datetime, timezone
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Update
from sqlalchemy.exc import SQLAlchemyError

from app.db.base import Base
from app.db.session import get_db
from app.main import app


class MemorySession:
    """Small isolated async session double used to exercise API transactions."""

    def __init__(self):
        self.tables = {name: {} for name in Base.metadata.tables}
        self.pending = []
        self.original = {}
        self.fail_commit = False
        self.rollback_count = 0

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc, traceback):
        if exc_type is not None:
            await self.rollback()

    @staticmethod
    def _table_name(model_or_name):
        return model_or_name if isinstance(model_or_name, str) else model_or_name.__tablename__

    def add(self, instance):
        if getattr(instance, "id", None) is None:
            instance.id = uuid.uuid4()
        self.tables[instance.__tablename__][instance.id] = instance
        self.pending.append(instance)

    async def flush(self):
        for instance in self.pending:
            if getattr(instance, "id", None) is None:
                instance.id = uuid.uuid4()

    async def commit(self):
        if self.fail_commit:
            raise SQLAlchemyError("database details must not escape")
        self.pending.clear()
        self.original.clear()

    async def refresh(self, instance):
        now = datetime.now(timezone.utc)
        for field in ("created_at", "uploaded_at"):
            if hasattr(instance, field) and getattr(instance, field) is None:
                setattr(instance, field, now)
        if hasattr(instance, "updated_at"):
            instance.updated_at = now

    async def rollback(self):
        self.rollback_count += 1
        for instance in self.pending:
            self.tables[instance.__tablename__].pop(instance.id, None)
        self.pending.clear()
        for instance, state in self.original.values():
            for key, value in state.items():
                setattr(instance, key, value)
        self.original.clear()

    async def delete(self, instance):
        self.tables[instance.__tablename__].pop(instance.id, None)

    async def get(self, model, identity):
        return self.tables[model.__tablename__].get(identity)

    async def execute(self, statement):
        if isinstance(statement, Update):
            table_name = statement.table.name
            models = {model.__tablename__: model for model in Base.registry.mappers for model in [model.class_]}
            model = models[table_name]
            conditions = self._conditions(statement)
            values = {column.key: value.value if hasattr(value, "value") else value
                      for column, value in statement._values.items()}
            for item in self.tables[table_name].values():
                if self._matches(item, conditions):
                    self._remember(item)
                    for key, value in values.items():
                        setattr(item, key, value)
            return SimpleNamespace(rowcount=0)

        description = statement.column_descriptions[0]
        model = description["entity"]
        rows = list(self.tables[model.__tablename__].values())
        conditions = self._conditions(statement)
        rows = [item for item in rows if self._matches(item, conditions)]
        for item in rows:
            self._remember(item)
        expression = description["expr"]
        selected_column = getattr(expression, "key", None) if expression is not model else None
        selected = [getattr(item, selected_column) for item in rows] if selected_column else rows
        if statement._order_by_clauses:
            selected.sort(key=lambda item: getattr(item, "created_at", None) or datetime.min.replace(tzinfo=timezone.utc), reverse=True)
        result = SimpleNamespace(
            scalar_one_or_none=lambda: selected[0] if selected else None,
            scalars=lambda: SimpleNamespace(all=lambda: selected),
        )
        return result

    def _remember(self, instance):
        key = id(instance)
        if key not in self.original:
            state = {k: v for k, v in instance.__dict__.items() if k != "_sa_instance_state"}
            self.original[key] = (instance, state)

    @staticmethod
    def _conditions(statement):
        conditions = []
        for clause in getattr(statement, "_where_criteria", ()):
            left = getattr(clause, "left", None)
            right = getattr(clause, "right", None)
            if left is not None and hasattr(left, "key"):
                conditions.append((left.key, getattr(right, "value", None), clause.operator.__name__))
        return conditions

    @staticmethod
    def _matches(instance, conditions):
        for key, expected, operation in conditions:
            actual = getattr(instance, key)
            if operation in {"is_", "is_not"}:
                matched = actual is expected
            else:
                matched = actual == expected
            if not matched:
                return False
        return True


@pytest.fixture
def api():
    session = MemorySession()

    async def override_get_db():
        yield session

    app.dependency_overrides[get_db] = override_get_db
    with TestClient(app) as client:
        yield client, session
    app.dependency_overrides.clear()
