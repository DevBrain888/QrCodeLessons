import secrets
from datetime import timedelta

from app.database import SessionLocal, engine, migrate_lesson_creator_schema
from app.models import Attendance, Base, Curator, Lesson, Student, Teacher
from app.services.clock import now


def seed() -> None:
    Base.metadata.create_all(bind=engine)
    migrate_lesson_creator_schema(engine)
    db = SessionLocal()
    try:
        db.query(Attendance).delete()
        db.query(Lesson).delete()
        db.query(Student).delete()
        db.query(Teacher).delete()
        db.query(Curator).delete()
        db.commit()

        teachers = [
            Teacher(full_name="Иванова Анна Сергеевна", discipline="Программирование", group_names="ИС-201,ИС-202"),
            Teacher(full_name="Петров Михаил Андреевич", discipline="Базы данных", group_names="ИС-201"),
        ]
        db.add_all(teachers)

        curator = Curator(full_name="Соколова Елена Викторовна", group_names="ИС-201,ИС-202")
        db.add(curator)

        students = []
        names = {
            "ИС-201": [
                "Алексеев Иван", "Борисова Мария", "Волков Дмитрий",
                "Григорьева Анна", "Демин Никита", "Егорова Софья",
            ],
            "ИС-202": [
                "Жуков Артём", "Захарова Алиса", "Кириллов Максим",
                "Лебедева Виктория", "Морозов Сергей", "Новикова Дарья",
            ],
        }
        for group_name, full_names in names.items():
            for full_name in full_names:
                students.append(Student(full_name=full_name, group_name=group_name))
        db.add_all(students)
        db.flush()

        current_time = now()
        lessons = [
            Lesson(
                teacher_id=teachers[0].id,
                discipline="Программирование",
                group_name="ИС-201",
                starts_at=current_time,
                window_minutes=15,
                on_time_minutes=10,
                qr_token=secrets.token_urlsafe(16),
            ),
            Lesson(
                teacher_id=teachers[0].id,
                discipline="Программирование",
                group_name="ИС-201",
                starts_at=current_time - timedelta(minutes=12),
                window_minutes=15,
                on_time_minutes=10,
                qr_token=secrets.token_urlsafe(16),
            ),
            Lesson(
                teacher_id=teachers[1].id,
                discipline="Базы данных",
                group_name="ИС-202",
                starts_at=current_time - timedelta(minutes=20),
                window_minutes=15,
                on_time_minutes=10,
                qr_token=secrets.token_urlsafe(16),
            ),
        ]
        db.add_all(lessons)
        db.commit()
    finally:
        db.close()


if __name__ == "__main__":
    seed()
    print("Demo data created.")
