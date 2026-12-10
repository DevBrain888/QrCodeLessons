from datetime import timedelta

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models import Attendance, Lesson, Student
from app.services.clock import now


class AttendanceError(Exception):
    pass


def mark_attendance(db: Session, lesson: Lesson, student_id: int) -> Attendance:
    student = db.query(Student).filter(Student.id == student_id).first()
    if student is None or student.group_name != lesson.group_name:
        raise AttendanceError("Выберите студента из группы этого занятия.")

    existing = (
        db.query(Attendance)
        .filter(
            Attendance.lesson_id == lesson.id,
            Attendance.student_id == student.id,
        )
        .first()
    )
    if existing is not None:
        raise AttendanceError("Вы уже отметились на этом занятии.")

    current_time = now()
    if current_time < lesson.starts_at:
        raise AttendanceError(
            f"Отметка ещё не открыта. Занятие начнётся "
            f"{lesson.starts_at.strftime('%d.%m.%Y в %H:%M')}."
        )

    closes_at = lesson.starts_at + timedelta(minutes=lesson.window_minutes)
    if current_time > closes_at:
        raise AttendanceError("Окно отметки закрыто. Попросите преподавателя уточнить посещаемость.")

    on_time_until = lesson.starts_at + timedelta(minutes=lesson.on_time_minutes)
    status = "вовремя" if current_time < on_time_until else "опоздал"
    attendance = Attendance(
        lesson_id=lesson.id,
        student_id=student.id,
        marked_at=current_time,
        status=status,
    )
    db.add(attendance)
    try:
        db.commit()
    except IntegrityError as error:
        db.rollback()
        duplicate = (
            db.query(Attendance)
            .filter(
                Attendance.lesson_id == lesson.id,
                Attendance.student_id == student.id,
            )
            .first()
        )
        if duplicate is not None:
            raise AttendanceError("Вы уже отметились на этом занятии.") from error
        raise

    db.refresh(attendance)
    return attendance
