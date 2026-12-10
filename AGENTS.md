
> Контекст для разработчика/ИИ-агента, который подхватывает проект.
> Читается один раз перед началом работы. Всё, что здесь — либо обязательно, либо экономит тебе часы.

---

## 1. Что за проект

**«QR-посещаемость»** — прототип веб-системы учёта посещаемости занятий через QR-код.

**Проблема:** преподаватели тратят время на ручную перекличку, данные фиксируются в разных форматах, кураторы видят картину с задержкой.

**Решение:** преподаватель создаёт занятие → генерируется QR → студент сканирует и отмечается из браузера → статусы «вовремя/опоздал/отсутствует» → куратор выгружает CSV.

**Формат работы:** хакатон, Приоритет — рабочий сквозной сценарий, а не количество функций.

---

## 2. Стек (зафиксирован, не меняем без причины)

| Слой | Технология | Зачем |
|---|---|---|
| Язык | Python 3.11+ | — |
| Веб-фреймворк | **FastAPI** + uvicorn | async, автодоки `/docs`, знакомый стек |
| БД | **SQLAlchemy + SQLite** | без инфраструктуры, файл `attendance.db` |
| Шаблоны | **Jinja2** | обычный HTML + подстановки |
| Стили | **Bootstrap 5 через CDN** + локальная копия `bootstrap.min.css` в `static/` на случай падения Wi-Fi на защите | — |
| QR | `qrcode[pil]` | если не ставится — `segno` |
| Формы | `python-multipart` | нужно для `Form(...)` в FastAPI |
| CSV | stdlib `csv` + `io` | без сторонних библиотек |
| Сессии | `starlette.middleware.sessions.SessionMiddleware` + `itsdangerous` | простая авторизация через `request.session` |

Зависимости проекта описываются в `pyproject.toml`, а точные разрешённые версии фиксируются в `uv.lock`. Для добавления и удаления зависимостей используйте `uv add <package>` и `uv remove <package>`.

---

## 3. Структура проекта

```
app/
  main.py                # FastAPI, подключение middleware, роутеры, статика, шаблоны
  database.py            # engine, SessionLocal, Base, get_db()
  models.py              # SQLAlchemy-модели
  services/
    auth.py              # login_required, role_required (обёртки над session)
    attendance.py        # логика статусов, защита от дублей
    qr.py                # генерация PNG
    csv_export.py        # сборка CSV-ответа
  templates/
    base.html
    login.html
    teacher_dashboard.html
    curator_dashboard.html
    lesson_new.html
    curator_lesson_new.html
    lesson_detail.html
    mark.html
    mark_result.html
  static/
    style.css
    bootstrap.min.css
    flatpickr.min.css
    flatpickr.min.js
    flatpickr-ru.js
    flatpickr.LICENSE.md
    tom-select.bootstrap5.min.css
    tom-select.complete.min.js
seed.py                  # демо-данные
pyproject.toml           # метаданные проекта и прямые зависимости
uv.lock                  # зафиксированные версии зависимостей
.python-version          # версия Python для uv
README.md
AGENTS.md
```

Можно чуть слить, но `services/attendance.py` выносить обязательно — там основная логика и её будут трогать.

---

## 4. Запуск

```bash
uv sync
uv run python seed.py              # создаёт attendance.db и демо-данные
uv run uvicorn app.main:app --reload
```

Проверка: `GET /health` → `{"status": "ok"}`.

---

## 5. Роли и доступ

Три роли. Вход — **простой выбор роли + ФИО из списка**, без паролей и регистрации. Данные кладутся в сессию.

| Роль | Как входит | Что видит | Что может |
|---|---|---|---|
| **Студент** | без входа, открывает `/mark/{qr_token}` | страницу отметки | выбрать себя из списка своей группы и отметиться |
| **Преподаватель** | `/login`: роль + ФИО из списка | свои занятия | создать занятие, показать QR, список отметившихся, CSV по занятию |
| **Куратор** | `/login`: роль + ФИО из списка | занятия и отметки **своих групп** по всем предметам | провести классный час для своей группы, показать QR и скачать CSV |

**Авторизация — только через `SessionMiddleware` и `if/else`.** Никаких JWT, OAuth, DI-контейнеров, хеширования паролей. В презентации прямо говорим: «в продакшене — нормальная аутентификация, в прототипе — упрощённая».

### Как это устроено

В `main.py` один раз:
```python
from starlette.middleware.sessions import SessionMiddleware
app.add_middleware(SessionMiddleware, secret_key="hackathon-secret-123")
```

`POST /login`:
```python
request.session["role"] = role          # "teacher" | "curator"
request.session["user_id"] = user_id    # id из таблицы teachers/curators
return RedirectResponse("/", status_code=303)
```

В защищённых хендлерах — первая строка:
```python
role = request.session.get("role")
if role != "teacher":
    return RedirectResponse("/login", status_code=303)
```

Проверка «свой/чужой» — тоже if/else:
- преподаватель видит только `Lesson.teacher_id == request.session["user_id"]`;
- куратор видит и создаёт занятия только для `Lesson.group_name IN curator.group_names`;
- занятие куратора хранит `created_by_curator_id`, не привязано к преподавателю, дисциплина всегда `Классный час`.

`GET /logout` → `request.session.clear()`.

**Хелперы** (`services/auth.py`):
```python
def current_role(request: Request) -> str | None: ...
def current_user_id(request: Request) -> int | None: ...
def require_teacher(request: Request) -> int: ...   # возвращает teacher_id или кидает Redirect
def require_curator(request: Request) -> int: ...
```

---

## 6. Модель данных

```
Student
- id           PK
- full_name    str
- group_name   str        # "ИС-201"

Teacher
- id           PK
- full_name    str
- discipline   str        # один предмет
- group_names  str        # CSV или JSON: "ИС-201,ИС-202"

Curator
- id           PK
- full_name    str
- group_names  str        # CSV или JSON

Lesson
- id             PK
- teacher_id     FK -> Teacher.id, nullable для занятия куратора
- created_by_curator_id FK -> Curator.id, nullable для занятия преподавателя
- discipline     str   # предмет преподавателя или "Классный час" для занятия куратора
- group_name     str
- starts_at      datetime
- window_minutes int  = 15   # общее окно отметки
- on_time_minutes int = 10   # граница «вовремя»
- qr_token       str  unique, secrets.token_urlsafe(16)
- created_at     datetime

Attendance
- id          PK
- lesson_id   FK -> Lesson.id
- student_id  FK -> Student.id
- marked_at   datetime
- status      str   # "вовремя" | "опоздал"
- UniqueConstraint(lesson_id, student_id)   # ЗАЩИТА ОТ ДУБЛЕЙ
```

Для занятия заполнено ровно одно поле владельца: `teacher_id` для занятия преподавателя или `created_by_curator_id` для занятия куратора. Куратор выбирает только свою группу; предмет для классного часа не выбирается.

**Почему `student_id`, а не ФИО-строка:** студент выбирает себя из dropdown → сохраняется id → уникальный constraint ловит дубли железно. Нормализация строк не нужна, свободного ввода ФИО нет.

---

## 7. Бизнес-правила

### Окно отметки

Отсчитывается от `Lesson.starts_at`:

| Время | Поведение |
|---|---|
| `now < starts_at` | отказ: «отметка ещё не открыта» |
| `starts_at ≤ now < starts_at + 10 мин` | сохраняется, статус **«вовремя»** |
| `starts_at + 10 ≤ now ≤ starts_at + 15 мин` | сохраняется, статус **«опоздал»** |
| `now > starts_at + 15 мин` | отказ: «окно отметки закрыто» |

Границы — включительно/исключительно как в таблице. Числа берём из полей занятия, не хардкодим.

### Защита от повторной отметки — два уровня

1. Перед вставкой: `SELECT` по `(lesson_id, student_id)` → если есть, отказ с сообщением «вы уже отметились на этом занятии».
2. На уровне БД: `UniqueConstraint` → ловим `IntegrityError` → отдаём ту же ошибку. Это страховка от гонки.

### Отсутствующие

Студенты группы без записи в `Attendance` для этого занятия отображаются как **«отсутствует»**, время пустое.

### Неверные данные

- `qr_token` не найден → 404.
- Студент не из группы занятия → отказ.
- Преподаватель открывает чужое занятие → 403 / редирект.

---

## 8. Маршруты

| Метод | URL | Доступ | Назначение |
|---|---|---|---|
| GET | `/health` | все | проверка живости |
| GET | `/` | teacher/curator | дашборд по роли; иначе редирект `/login` |
| GET | `/login` | все | форма входа |
| POST | `/login` | все | сохранить роль в сессию |
| GET | `/logout` | все | очистить сессию |
| GET | `/lessons/new` | teacher | форма создания занятия |
| POST | `/lessons` | teacher | создать занятие + `qr_token` |
| GET | `/curator/lessons/new?group_name=...` | curator (своя группа) | форма создания занятия |
| POST | `/curator/lessons` | curator (своя группа) | создать занятие от имени куратора |
| GET | `/lessons/{id}` | teacher (своё), curator (свои группы) | QR + список + экспорт CSV/XLSX |
| GET | `/lessons/{id}/qr.png` | teacher (своё), curator (своё созданное занятие) | PNG QR-кода |
| GET | `/lessons/{id}/export.csv` | teacher (своё), curator (свои группы) | CSV по занятию |
| GET | `/lessons/{id}/export.xlsx` | teacher (своё), curator (свои группы) | Excel по занятию |
| GET | `/curator/export.csv` | curator | CSV по группе за период |
| GET | `/curator/export.xlsx` | curator | Excel по группе за период |
| GET | `/mark/{qr_token}` | все | страница отметки (dropdown группы) |
| POST | `/mark/{qr_token}` | все | обработка отметки |

QR содержит **полный URL** вида `http://<host>/mark/<qr_token>` — не просто токен, чтобы сканирование сразу открывало страницу.

Генерация QR на лету:
```python
import qrcode
from io import BytesIO
from fastapi.responses import Response

def qr_png(url: str) -> Response:
    img = qrcode.make(url)
    buf = BytesIO()
    img.save(buf, format="PNG")
    return Response(buf.getvalue(), media_type="image/png")
```

---

## 9. CSV и Excel-экспорт

Форматы отчёта — CSV и `.xlsx`. PDF **не делаем**.

- CSV использует разделитель `;` и UTF-8 с BOM для корректного открытия в Excel.
- Заголовки обоих форматов: `ФИО`, `Группа`, `Дисциплина`, `Дата`, `Время отметки`, `Статус`.
- Отсутствующие: время пустое, статус `отсутствует`.
- XLSX содержит те же данные и порядок строк, что и CSV.
- Имена файлов: `attendance_lesson_{id}.csv` / `.xlsx` и `attendance_{group}_{from}_{to}.csv` / `.xlsx`.

```python
import csv, io
from fastapi.responses import StreamingResponse

def csv_response(rows: list[list[str]], filename: str) -> StreamingResponse:
    buf = io.StringIO()
    writer = csv.writer(buf, delimiter=";")
    writer.writerow(["ФИО", "Группа", "Дисциплина", "Дата", "Время отметки", "Статус"])
    writer.writerows(rows)
    content = "\ufeff" + buf.getvalue()
    return StreamingResponse(
        iter([content]),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )
```

Порядок строк: сначала отметившиеся (по времени), потом отсутствующие (по алфавиту).

---

## 10. Код-конвенции

- **Стиль:** PEP 8, тип-хинты по возможности, короткие функции.
- **Слои:** роуты в `main.py` тонкие — вся логика в `services/`. Шаблоны не содержат запросов к БД.
- **БД:** доступ только через `get_db()` (FastAPI dependency). Не держим глобальные сессии SQLAlchemy.
- **Ошибки пользователю:** flash через сессию (`request.session["flash"] = "..."`) + редирект назад, не голый HTML.
- **Время:** везде `datetime.now()` из одного места, чтобы не было рассинхрона. Для демо удобно вынести в `services/clock.py` функцию `now()`, чтобы можно было подменить в тестах.
- **Секреты/токены:** `secrets.token_urlsafe(16)`. Никакого `random`.
- **Логи:** `print` допустим для хакатона, но лучше `logging.getLogger(__name__)`.
- **Имена:** модели — PascalCase, поля — snake_case, шаблоны — snake_case.html.

---

## 11. Чего НЕ делаем (жёстко)

- Telegram-бота (вне MVP; страница закрывает требование «веб-страница или бот»).
- PDF-отчёты.
- JWT, OAuth, DI-контейнеры, хеширование паролей, регистрацию.
- Админку, графики, аналитику, дашборды со статистикой.
- Мобильное приложение.
- Свободный ввод ФИО студентом (только dropdown).
- Фоновые задачи, очереди, Redis.
- Тесты (для хакатона — ручной прогон сценариев, тесты только если останется время).

Каждый пункт из этого списка — потенциальные часы, которых у команды нет. Если очень хочется — сначала полный сквозной сценарий, потом бонусы.

---

## 12. Демо-данные (`seed.py`)

Должно быть готово после `python seed.py`:

- **2 группы:** `ИС-201`, `ИС-202`, по 6 студентов в каждой.
- **2 преподавателя:** по одному предмету у каждого, каждый ведёт обе группы или одну.
- **1 куратор:** отвечает за `ИС-201` и `ИС-202`.
- **3 занятия** для показа сценариев:
  1. `starts_at = now` — для отметки «вовремя».
  2. `starts_at = now − 12 мин` — для статуса «опоздал».
  3. `starts_at = now − 20 мин` — для отказа «окно закрыто».

Это позволяет показать всё на защите без ожидания реального времени.

---

## 13. Чек-лист приёмки

- [ ] `/health` отвечает.
- [ ] `/login` сохраняет роль в сессию, `/logout` очищает.
- [ ] Преподаватель видит только свои занятия; куратор — только свои группы.
- [ ] Преподаватель создаёт занятие → `qr_token` генерируется.
- [ ] Куратор создаёт классный час только для своей группы и получает QR-код.
- [ ] QR на карточке занятия и `/lessons/{id}/qr.png` отдают корректное изображение.
- [ ] Ссылка из QR открывает `/mark/{qr_token}`.
- [ ] Dropdown на странице отметки содержит студентов нужной группы.
- [ ] До `starts_at` — «отметка не открыта».
- [ ] 0–10 мин — «вовремя»; 10–15 — «опоздал»; >15 — отказ.
- [ ] Повторная отметка отклоняется (и проверкой, и constraint).
- [ ] Список занятия: ФИО, время, статус; отсутствующие — «отсутствует».
- [ ] CSV и XLSX открываются в Excel; поля и строки соответствуют §9.
- [ ] Куратор выгружает CSV или XLSX по группе за период.
- [ ] Локальная `bootstrap.min.css` лежит в `static/`, страница не «голая» без интернета.
- [ ] Демо-сценарий (см. §14) проходит без падений.

---

## 14. Демо-сценарий (для защиты)

Порядок показа, отрепетировать заранее:

1. Открыть `/login`, войти преподавателем.
2. Создать занятие «сейчас» → открыть карточку → показать QR на экране.
3. Сканировать телефоном → выбрать себя из dropdown → «Отметиться».
4. Показать список: один отметился «вовремя», остальные — «отсутствует».
5. Попробовать отметиться повторно → ошибка «вы уже отметились».
6. Открыть занятие «12 минут назад» → отметиться → статус «опоздал».
7. Открыть занятие «20 минут назад» → попытаться отметиться → «окно закрыто».
8. Войти куратором → открыть CSV по группе → показать в Excel.
9. Слайд-финал: «перекличка заменена, дубли исключены, куратор получает данные сразу».

---

## 15. Принцип работы

1. Сначала — **рабочий сквозной сценарий**: создать занятие → QR → отметка → список → CSV.
2. Потом — красота, стили, дополнительные проверки.
3. Каждое новое «хочется добавить» сверять с §11. Если это там — не добавляем.

Если что-то в этом файле противоречит коду — **прав файл**, код приводим в соответствие. Если понадобилось изменить правила (границы времени, набор ролей, формат CSV) — сначала обновить этот файл, потом код.