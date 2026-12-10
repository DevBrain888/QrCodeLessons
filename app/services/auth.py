from fastapi import Request
from fastapi.responses import RedirectResponse


def current_role(request: Request) -> str | None:
    role = request.session.get("role")
    return role if role in {"teacher", "curator"} else None


def current_user_id(request: Request) -> int | None:
    user_id = request.session.get("user_id")
    return user_id if isinstance(user_id, int) else None


def require_teacher(request: Request) -> int | RedirectResponse:
    if current_role(request) != "teacher":
        return RedirectResponse("/login", status_code=303)
    user_id = current_user_id(request)
    if user_id is None:
        return RedirectResponse("/login", status_code=303)
    return user_id


def require_curator(request: Request) -> int | RedirectResponse:
    if current_role(request) != "curator":
        return RedirectResponse("/login", status_code=303)
    user_id = current_user_id(request)
    if user_id is None:
        return RedirectResponse("/login", status_code=303)
    return user_id
