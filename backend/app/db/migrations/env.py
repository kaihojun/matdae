"""Alembic 실행 설정. DB 주소는 DATABASE_URL에서 읽는다."""

from alembic import context
from sqlalchemy import Connection, create_engine

from app.config import database_url
from app.db.models import Base


def run(connection: Connection) -> None:
    context.configure(connection=connection, target_metadata=Base.metadata)
    with context.begin_transaction():
        context.run_migrations()


if context.is_offline_mode():
    context.configure(url=database_url(), target_metadata=Base.metadata, literal_binds=True)
    with context.begin_transaction():
        context.run_migrations()
else:
    # 테스트는 자기 연결을 넘긴다
    given: Connection | None = context.config.attributes.get("connection")
    if given is not None:
        run(given)
    else:
        engine = create_engine(database_url())
        with engine.connect() as connection:
            run(connection)
        engine.dispose()
