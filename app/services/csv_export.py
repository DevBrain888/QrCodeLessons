import csv
from io import BytesIO, StringIO
from urllib.parse import quote

from fastapi.responses import Response, StreamingResponse
from openpyxl import Workbook
from sqlalchemy.orm import Session

from app.models import Attendance, Lesson, Student


HEADERS = ["ФИО", "Группа", "Дисциплина", "Дата", "Время отметки", "Статус"]
XLSX_MEDIA_TYPE = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def _lesson_rows(db: Session, lesson: Lesson) -> list[list[str]]:
    students = (
        db.query(Student)
        .filter(Student.group_name == lesson.group_name)
        .all()
    )
    attendance_by_student = {
        record.student_id: record
        for record in db.query(Attendance).filter(Attendance.lesson_id == lesson.id).all()
    }

    present = sorted(
        (student for student in students if student.id in attendance_by_student),
        key=lambda student: attendance_by_student[student.id].marked_at,
    )
    absent = sorted(
        (student for student in students if student.id not in attendance_by_student),
        key=lambda student: student.full_name,
    )
    rows = []
    lesson_date = lesson.starts_at.strftime("%d.%m.%Y")
    for student in present:
        record = attendance_by_student[student.id]
        rows.append(
            [
                student.full_name,
                student.group_name,
                lesson.discipline,
                lesson_date,
                record.marked_at.strftime("%H:%M"),
                record.status,
            ]
        )
    for student in absent:
        rows.append(
            [
                student.full_name,
                student.group_name,
                lesson.discipline,
                lesson_date,
                "",
                "отсутствует",
            ]
        )
    return rows


def lesson_csv_rows(db: Session, lesson: Lesson) -> list[list[str]]:
    return _lesson_rows(db, lesson)


def curator_csv_rows(db: Session, lessons: list[Lesson]) -> list[list[str]]:
    rows: list[list[str]] = []
    for lesson in sorted(lessons, key=lambda item: item.starts_at):
        rows.extend(_lesson_rows(db, lesson))
    return rows


def csv_response(rows: list[list[str]], filename: str) -> StreamingResponse:
    buffer = StringIO()
    writer = csv.writer(buffer, delimiter=";")
    writer.writerow(HEADERS)
    writer.writerows(rows)
    content = "\ufeff" + buffer.getvalue()
    encoded_filename = quote(filename, safe="")
    return StreamingResponse(
        iter([content]),
        media_type="text/csv; charset=utf-8",
        headers={
            "Content-Disposition": (
                'attachment; filename="attendance.csv"; '
                f"filename*=UTF-8''{encoded_filename}"
            )
        },
    )


def xlsx_response(rows: list[list[str]], filename: str) -> Response:
    workbook = Workbook()
    worksheet = workbook.active
    worksheet.title = "Посещаемость"
    worksheet.append(HEADERS)
    for row in rows:
        worksheet.append(row)

    buffer = BytesIO()
    workbook.save(buffer)
    encoded_filename = quote(filename, safe="")
    return Response(
        buffer.getvalue(),
        media_type=XLSX_MEDIA_TYPE,
        headers={
            "Content-Disposition": (
                'attachment; filename="attendance.xlsx"; '
                f"filename*=UTF-8''{encoded_filename}"
            )
        },
    )
