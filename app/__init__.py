import os

from flask import Flask, current_app, g, render_template, session

from . import db
from .csrf import init_csrf

# Menu per role: (endpoint, label). A link is shown only after its endpoint exists,
# so later phases add pages without touching base.html.
NAV = {
    "student": [("student.lessons", "My Lessons"), ("student.book", "Book a Lesson"),
                ("student.payment", "Registration Fee")],
    "teacher": [("teacher.lessons", "My Lessons"), ("teacher.subjects", "My Subjects")],
    "principal": [("admin.program", "Daily Schedule"), ("admin.teachers", "Teachers"),
                  ("admin.subjects", "Subjects"), ("admin.classrooms", "Classrooms"),
                  ("admin.students", "Students"), ("admin.analytics", "Analytics"),
                  ("demo.transaction", "Transaction Demo")],
}


def create_app():
    app = Flask(__name__)
    app.secret_key = os.environ["SECRET_KEY"]       # from .env (flask loads it when python-dotenv is installed)
    app.teardown_appcontext(db.close_conn)
    init_csrf(app)                                  # K26: every POST needs a valid token

    from . import admin, assistant, auth, demo, student, teacher
    for module in (auth, student, teacher, admin, demo, assistant):
        app.register_blueprint(module.bp)

    @app.context_processor
    def nav_items():
        if g.get("user") is None:
            return {"nav_items": []}
        return {"nav_items": [(ep, label) for ep, label in NAV[g.user["role"]]
                              if ep in current_app.view_functions]}

    @app.context_processor
    def assistant_box():
        if g.get("user") is None:
            return {}
        from .assistant import history
        return {"assistant_messages": history.get(session.get("assistant_id", "")),
                "assistant_open": session.pop("assistant_open", False)}

    @app.errorhandler(403)
    def forbidden(_):
        return render_template("403.html"), 403      # "Access denied"

    # the other errors share one page; 400 also covers a missing CSRF token (K26)
    errors = {400: ("Bad request", "The form could not be accepted. Reload the page and try again."),
              404: ("Page not found", "There is no page at this address."),
              405: ("Not allowed", "This address does not accept this kind of request."),
              500: ("Something went wrong", "The server could not finish the request.")}
    for code, (title, message) in errors.items():
        app.register_error_handler(
            code, lambda _, c=code, t=title, m=message: (render_template("error.html", title=t, message=m), c))

    return app
