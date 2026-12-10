import secrets
from datetime import date, datetime, time, timedelta

from fastapi import Depends, FastAPI, Form, HTTPException, Request
from fastapi.responses import RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from starlette.middleware.sessions import SessionMiddleware
from sqlalchemy.orm import Session

from app.database import engine, get_db, migrate_lesson_creator_schema
from app.models import Attendance, Base, Curator, Lesson, Student, Teacher
from app.services.attendance import AttendanceError, mark_attendance
from app.services.auth import current_role, current_user_id, require_curator, require_teacher
from app.services.clock import now
from app.services.csv_export import (
    csv_response,
    curator_csv_rows,
    lesson_csv_rows,
    xlsx_response,
)
from app.services.qr import qr_png


app = FastAPI(title="QR-посещаемость")
app.add_middleware(SessionMiddleware, secret_key="hackathon-secret-123")

app.mount("/static", StaticFiles(directory="app/static"), name="static")
templates = Jinja2Templates(directory="app/templates")


@app.on_event("startup")
def create_database() -> None:
    Base.metadata.create_all(bind=engine)
    migrate_lesson_creator_schema(engine)


def parse_group_names(group_names: str) -> set[str]:
    return {name.strip() for name in group_names.split(",") if name.strip()}


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/")
def dashboard(request: Request, db: Session = Depends(get_db)):
    role = request.session.get("role")
    if role == "teacher":
        result = require_teacher(request)
        if isinstance(result, RedirectResponse):
            return result
        teacher = db.query(Teacher).filter(Teacher.id == result).first()
        if teacher is None:
            request.session.clear()
            return RedirectResponse("/login", status_code=303)
        lessons = db.query(Lesson).filter(Lesson.teacher_id == result).all()
        return templates.TemplateResponse(
            request,
            "teacher_dashboard.html",
            {"teacher": teacher, "lessons": lessons},
        )

    if role == "curator":
        result = require_curator(request)
        if isinstance(result, RedirectResponse):
            return result
        curator = db.query(Curator).filter(Curator.id == result).first()
        if curator is None:
            request.session.clear()
            return RedirectResponse("/login", status_code=303)
        group_names = [name.strip() for name in curator.group_names.split(",") if name.strip()]
        lessons = db.query(Lesson).filter(Lesson.group_name.in_(group_names)).all()
        return templates.TemplateResponse(
            request,
            "curator_dashboard.html",
            {
                "curator": curator,
                "group_names": ", ".join(group_names),
                "groups": group_names,
                "lessons": lessons,
                "default_from_date": now().replace(day=1).date().isoformat(),
                "default_to_date": now().date().isoformat(),
            },
        )

    return RedirectResponse("/login", status_code=303)


@app.get("/login")
def login_page(request: Request, db: Session = Depends(get_db)):
    if request.session.get("role") in {"teacher", "curator"}:
        return RedirectResponse("/", status_code=303)
    return templates.TemplateResponse(
        request,
        "login.html",
        {
            "teachers": db.query(Teacher).order_by(Teacher.full_name).all(),
            "curators": db.query(Curator).order_by(Curator.full_name).all(),
        },
    )


@app.post("/login")
def login(
    request: Request,
    role: str = Form(...),
    user_id: int | None = Form(None),
    curator_id: int | None = Form(None),
    db: Session = Depends(get_db),
):
    if role == "curator":
        user_id = curator_id
    if role == "teacher":
        user = db.query(Teacher).filter(Teacher.id == user_id).first()
    elif role == "curator":
        user = db.query(Curator).filter(Curator.id == user_id).first()
    else:
        user = None

    if user is None:
        return RedirectResponse("/login", status_code=303)

    request.session["role"] = role
    request.session["user_id"] = user.id
    return RedirectResponse("/", status_code=303)


@app.get("/logout")
def logout(request: Request):
    request.session.clear()
    return RedirectResponse("/login", status_code=303)


@app.get("/lessons/new")
def new_lesson_page(request: Request, db: Session = Depends(get_db)):
    teacher_id = require_teacher(request)
    if isinstance(teacher_id, RedirectResponse):
        return teacher_id
    teacher = db.query(Teacher).filter(Teacher.id == teacher_id).first()
    if teacher is None:
        request.session.clear()
        return RedirectResponse("/login", status_code=303)
    group_names = [name.strip() for name in teacher.group_names.split(",") if name.strip()]
    return templates.TemplateResponse(
        request,
        "lesson_new.html",
        {
            "teacher": teacher,
            "group_names": group_names,
            "default_start": now().strftime("%Y-%m-%dT%H:%M"),
        },
    )


@app.get("/curator/lessons/new")
def curator_new_lesson_page(
    request: Request,
    group_name: str,
    db: Session = Depends(get_db),
):
    curator_id = require_curator(request)
    if isinstance(curator_id, RedirectResponse):
        return curator_id
    curator = db.query(Curator).filter(Curator.id == curator_id).first()
    if curator is None:
        request.session.clear()
        return RedirectResponse("/login", status_code=303)

    allowed_groups = parse_group_names(curator.group_names)
    if group_name not in allowed_groups:
        raise HTTPException(status_code=403, detail="Нет доступа к этой группе")

    return templates.TemplateResponse(
        request,
        "curator_lesson_new.html",
        {
            "group_name": group_name,
            "default_start": now().strftime("%Y-%m-%dT%H:%M"),
        },
    )


@app.post("/lessons")
def create_lesson(
    request: Request,
    group_name: str = Form(...),
    starts_at: datetime = Form(...),
    db: Session = Depends(get_db),
):
    teacher_id = require_teacher(request)
    if isinstance(teacher_id, RedirectResponse):
        return teacher_id
    teacher = db.query(Teacher).filter(Teacher.id == teacher_id).first()
    if teacher is None:
        request.session.clear()
        return RedirectResponse("/login", status_code=303)
    allowed_groups = parse_group_names(teacher.group_names)
    if group_name not in allowed_groups:
        request.session["flash"] = "Выберите группу, которую ведёт преподаватель."
        return RedirectResponse("/lessons/new", status_code=303)

    lesson = Lesson(
        teacher_id=teacher.id,
        discipline=teacher.discipline,
        group_name=group_name,
        starts_at=starts_at,
        qr_token=secrets.token_urlsafe(16),
    )
    db.add(lesson)
    db.commit()
    db.refresh(lesson)
    return RedirectResponse(f"/lessons/{lesson.id}", status_code=303)


@app.post("/curator/lessons")
def create_curator_lesson(
    request: Request,
    group_name: str = Form(...),
    starts_at: datetime = Form(...),
    db: Session = Depends(get_db),
):
    curator_id = require_curator(request)
    if isinstance(curator_id, RedirectResponse):
        return curator_id
    curator = db.query(Curator).filter(Curator.id == curator_id).first()
    if curator is None:
        request.session.clear()
        return RedirectResponse("/login", status_code=303)

    allowed_groups = parse_group_names(curator.group_names)
    if group_name not in allowed_groups:
        raise HTTPException(status_code=403, detail="Нет доступа к этой группе")

    lesson = Lesson(
        teacher_id=None,
        created_by_curator_id=curator.id,
        discipline="Классный час",
        group_name=group_name,
        starts_at=starts_at,
        qr_token=secrets.token_urlsafe(16),
    )
    db.add(lesson)
    db.commit()
    db.refresh(lesson)
    return RedirectResponse(f"/lessons/{lesson.id}", status_code=303)


@app.get("/lessons/{lesson_id}")
def lesson_detail(lesson_id: int, request: Request, db: Session = Depends(get_db)):
    role = current_role(request)
    user_id = current_user_id(request)
    if role is None or user_id is None:
        return RedirectResponse("/login", status_code=303)

    lesson = db.query(Lesson).filter(Lesson.id == lesson_id).first()
    if lesson is None:
        raise HTTPException(status_code=404, detail="Занятие не найдено")

    can_manage = role == "teacher" and lesson.teacher_id == user_id
    if role == "curator":
        curator = db.query(Curator).filter(Curator.id == user_id).first()
        allowed_groups = (
            {name.strip() for name in curator.group_names.split(",") if name.strip()}
            if curator is not None
            else set()
        )
        if lesson.group_name not in allowed_groups:
            raise HTTPException(status_code=403, detail="Нет доступа к этому занятию")
        can_manage = lesson.created_by_curator_id == user_id
    elif not can_manage:
        raise HTTPException(status_code=403, detail="Нет доступа к этому занятию")

    mark_url = f"{str(request.base_url).rstrip('/')}/mark/{lesson.qr_token}"
    students = (
        db.query(Student)
        .filter(Student.group_name == lesson.group_name)
        .order_by(Student.full_name)
        .all()
    )
    attendance_by_student = {
        attendance.student_id: attendance
        for attendance in db.query(Attendance).filter(Attendance.lesson_id == lesson.id).all()
    }
    present_rows = [
        (student, attendance_by_student[student.id])
        for student in students
        if student.id in attendance_by_student
    ]
    present_rows.sort(key=lambda row: row[1].marked_at)
    absent_rows = [
        (student, None)
        for student in students
        if student.id not in attendance_by_student
    ]
    attendance_rows = present_rows + absent_rows
    return templates.TemplateResponse(
        request,
        "lesson_detail.html",
        {
            "lesson": lesson,
            "can_manage": can_manage,
            "mark_url": mark_url,
            "attendance_rows": attendance_rows,
            "present_count": len(present_rows),
            "absent_count": len(absent_rows),
        },
    )


@app.get("/lessons/{lesson_id}/qr.png")
def lesson_qr(lesson_id: int, request: Request, db: Session = Depends(get_db)):
    role = current_role(request)
    user_id = current_user_id(request)
    if role is None or user_id is None:
        return RedirectResponse("/login", status_code=303)

    lesson = db.query(Lesson).filter(Lesson.id == lesson_id).first()
    if lesson is None:
        raise HTTPException(status_code=404, detail="Занятие не найдено")

    if role == "teacher":
        if lesson.teacher_id != user_id:
            raise HTTPException(status_code=403, detail="Нет доступа к этому занятию")
    else:
        curator = db.query(Curator).filter(Curator.id == user_id).first()
        allowed_groups = (
            {name.strip() for name in curator.group_names.split(",") if name.strip()}
            if curator is not None
            else set()
        )
        if (
            lesson.created_by_curator_id != user_id
            or lesson.group_name not in allowed_groups
        ):
            raise HTTPException(status_code=403, detail="Нет доступа к этому QR-коду")

    mark_url = f"{str(request.base_url).rstrip('/')}/mark/{lesson.qr_token}"
    return qr_png(mark_url)


@app.get("/lessons/{lesson_id}/export.csv")
def export_lesson(lesson_id: int, request: Request, db: Session = Depends(get_db)):
    role = current_role(request)
    user_id = current_user_id(request)
    if role is None or user_id is None:
        return RedirectResponse("/login", status_code=303)

    lesson = db.query(Lesson).filter(Lesson.id == lesson_id).first()
    if lesson is None:
        raise HTTPException(status_code=404, detail="Занятие не найдено")

    if role == "teacher":
        if lesson.teacher_id != user_id:
            raise HTTPException(status_code=403, detail="Нет доступа к этому занятию")
    else:
        curator = db.query(Curator).filter(Curator.id == user_id).first()
        allowed_groups = (
            {name.strip() for name in curator.group_names.split(",") if name.strip()}
            if curator is not None
            else set()
        )
        if lesson.group_name not in allowed_groups:
            raise HTTPException(status_code=403, detail="Нет доступа к этому занятию")

    rows = lesson_csv_rows(db, lesson)
    return csv_response(rows, f"attendance_lesson_{lesson.id}.csv")


@app.get("/lessons/{lesson_id}/export.xlsx")
def export_lesson_xlsx(lesson_id: int, request: Request, db: Session = Depends(get_db)):
    role = current_role(request)
    user_id = current_user_id(request)
    if role is None or user_id is None:
        return RedirectResponse("/login", status_code=303)

    lesson = db.query(Lesson).filter(Lesson.id == lesson_id).first()
    if lesson is None:
        raise HTTPException(status_code=404, detail="Занятие не найдено")

    if role == "teacher":
        if lesson.teacher_id != user_id:
            raise HTTPException(status_code=403, detail="Нет доступа к этому занятию")
    else:
        curator = db.query(Curator).filter(Curator.id == user_id).first()
        allowed_groups = (
            {name.strip() for name in curator.group_names.split(",") if name.strip()}
            if curator is not None
            else set()
        )
        if lesson.group_name not in allowed_groups:
            raise HTTPException(status_code=403, detail="Нет доступа к этому занятию")

    rows = lesson_csv_rows(db, lesson)
    return xlsx_response(rows, f"attendance_lesson_{lesson.id}.xlsx")


@app.get("/curator/export.csv")
def export_curator_group(
    request: Request,
    group_name: str,
    from_date: date,
    to_date: date,
    db: Session = Depends(get_db),
):
    curator_id = require_curator(request)
    if isinstance(curator_id, RedirectResponse):
        return curator_id
    curator = db.query(Curator).filter(Curator.id == curator_id).first()
    if curator is None:
        request.session.clear()
        return RedirectResponse("/login", status_code=303)

    allowed_groups = {name.strip() for name in curator.group_names.split(",") if name.strip()}
    if group_name not in allowed_groups:
        raise HTTPException(status_code=403, detail="Нет доступа к этой группе")
    if from_date > to_date:
        raise HTTPException(status_code=400, detail="Начало периода не может быть позже его окончания.")

    start_at = datetime.combine(from_date, time.min)
    end_at = datetime.combine(to_date + timedelta(days=1), time.min)
    lessons = (
        db.query(Lesson)
        .filter(
            Lesson.group_name == group_name,
            Lesson.starts_at >= start_at,
            Lesson.starts_at < end_at,
        )
        .order_by(Lesson.starts_at)
        .all()
    )
    rows = curator_csv_rows(db, lessons)
    filename = f"attendance_{group_name}_{from_date.isoformat()}_{to_date.isoformat()}.csv"
    return csv_response(rows, filename)


@app.get("/curator/export.xlsx")
def export_curator_group_xlsx(
    request: Request,
    group_name: str,
    from_date: date,
    to_date: date,
    db: Session = Depends(get_db),
):
    curator_id = require_curator(request)
    if isinstance(curator_id, RedirectResponse):
        return curator_id
    curator = db.query(Curator).filter(Curator.id == curator_id).first()
    if curator is None:
        request.session.clear()
        return RedirectResponse("/login", status_code=303)

    allowed_groups = {name.strip() for name in curator.group_names.split(",") if name.strip()}
    if group_name not in allowed_groups:
        raise HTTPException(status_code=403, detail="Нет доступа к этой группе")
    if from_date > to_date:
        raise HTTPException(status_code=400, detail="Начало периода не может быть позже его окончания.")

    start_at = datetime.combine(from_date, time.min)
    end_at = datetime.combine(to_date + timedelta(days=1), time.min)
    lessons = (
        db.query(Lesson)
        .filter(
            Lesson.group_name == group_name,
            Lesson.starts_at >= start_at,
            Lesson.starts_at < end_at,
        )
        .order_by(Lesson.starts_at)
        .all()
    )
    rows = curator_csv_rows(db, lessons)
    filename = f"attendance_{group_name}_{from_date.isoformat()}_{to_date.isoformat()}.xlsx"
    return xlsx_response(rows, filename)


@app.get("/mark/{qr_token}")
def mark_page(qr_token: str, request: Request, db: Session = Depends(get_db)):
    lesson = db.query(Lesson).filter(Lesson.qr_token == qr_token).first()
    if lesson is None:
        raise HTTPException(status_code=404, detail="Ссылка на занятие недействительна.")

    current_time = now()
    closes_at = lesson.starts_at + timedelta(minutes=lesson.window_minutes)
    if current_time < lesson.starts_at:
        window_message = f"Отметка ещё не открыта. Начало занятия: {lesson.starts_at.strftime('%d.%m.%Y в %H:%M')}."
        window_open = False
    elif current_time > closes_at:
        window_message = "Окно отметки закрыто. Попросите преподавателя уточнить посещаемость."
        window_open = False
    else:
        window_message = f"Отметка открыта до {closes_at.strftime('%H:%M')}."
        window_open = True

    students = (
        db.query(Student)
        .filter(Student.group_name == lesson.group_name)
        .order_by(Student.full_name)
        .all()
    )
    return templates.TemplateResponse(
        request,
        "mark.html",
        {
            "lesson": lesson,
            "students": students,
            "window_open": window_open,
            "window_message": window_message,
        },
    )


@app.post("/mark/{qr_token}")
def submit_mark(
    qr_token: str,
    request: Request,
    student_id: int = Form(...),
    db: Session = Depends(get_db),
):
    lesson = db.query(Lesson).filter(Lesson.qr_token == qr_token).first()
    if lesson is None:
        raise HTTPException(status_code=404, detail="Ссылка на занятие недействительна.")

    student = db.query(Student).filter(Student.id == student_id).first()
    try:
        attendance = mark_attendance(db, lesson, student_id)
    except AttendanceError as error:
        return templates.TemplateResponse(
            request,
            "mark_result.html",
            {
                "lesson": lesson,
                "success": False,
                "title": "Не удалось отметить посещение",
                "message": str(error),
            },
        )

    return templates.TemplateResponse(
        request,
        "mark_result.html",
        {
            "lesson": lesson,
            "student": student,
            "attendance": attendance,
            "success": True,
            "title": "Вы успешно отметились",
            "message": f"Статус: {attendance.status}. Время: {attendance.marked_at.strftime('%H:%M')}.",
        },
    )
