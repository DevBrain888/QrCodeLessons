from collections.abc import Generator

from sqlalchemy import create_engine, inspect
from sqlalchemy.engine import Engine
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker


DATABASE_URL = "sqlite:///./attendance.db"

engine = create_engine(DATABASE_URL, connect_args={"check_same_thread": False})
SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)


class Base(DeclarativeBase):
    pass


def migrate_lesson_creator_schema(database_engine: Engine) -> None:
    if database_engine.dialect.name != "sqlite":
        raise RuntimeError("Lesson creator migration supports SQLite only.")

    with database_engine.connect() as connection:
        connection.exec_driver_sql("PRAGMA foreign_keys = OFF")
        connection.commit()
        try:
            columns = {
                column["name"]: column
                for column in inspect(connection).get_columns("lessons")
            }
            connection.commit()
            if (
                "created_by_curator_id" in columns
                and columns["teacher_id"]["nullable"]
            ):
                return

            with connection.begin():
                connection.exec_driver_sql(
                    """
                    CREATE TABLE lessons_new (
                        id INTEGER NOT NULL,
                        teacher_id INTEGER,
                        created_by_curator_id INTEGER,
                        discipline VARCHAR NOT NULL,
                        group_name VARCHAR NOT NULL,
                        starts_at DATETIME NOT NULL,
                        window_minutes INTEGER NOT NULL,
                        on_time_minutes INTEGER NOT NULL,
                        qr_token VARCHAR NOT NULL,
                        created_at DATETIME NOT NULL,
                        PRIMARY KEY (id),
                        FOREIGN KEY(teacher_id) REFERENCES teachers (id),
                        FOREIGN KEY(created_by_curator_id) REFERENCES curators (id),
                        UNIQUE (qr_token),
                        CONSTRAINT ck_lesson_creator CHECK (
                            (teacher_id IS NOT NULL AND created_by_curator_id IS NULL)
                            OR (teacher_id IS NULL AND created_by_curator_id IS NOT NULL)
                        )
                    )
                    """
                )
                connection.exec_driver_sql(
                    """
                    INSERT INTO lessons_new (
                        id, teacher_id, created_by_curator_id, discipline,
                        group_name, starts_at, window_minutes, on_time_minutes,
                        qr_token, created_at
                    )
                    SELECT
                        id, teacher_id, NULL, discipline, group_name, starts_at,
                        window_minutes, on_time_minutes, qr_token, created_at
                    FROM lessons
                    """
                )
                connection.exec_driver_sql("DROP TABLE lessons")
                connection.exec_driver_sql("ALTER TABLE lessons_new RENAME TO lessons")
                violations = connection.exec_driver_sql("PRAGMA foreign_key_check").all()
                if violations:
                    raise RuntimeError(
                        f"Database migration left foreign key violations: {violations}"
                    )
        finally:
            connection.exec_driver_sql("PRAGMA foreign_keys = ON")
            connection.commit()


def get_db() -> Generator[Session, None, None]:
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
