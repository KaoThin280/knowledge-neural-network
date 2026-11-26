"""Local-only HTTP adapter for the PostgreSQL repository workbench."""
from pathlib import Path
from urllib.parse import urlsplit
from uuid import uuid4

import psycopg
from flask import Flask, g, jsonify, request, send_from_directory
from psycopg.rows import dict_row
from werkzeug.exceptions import HTTPException

from knn.modules import workbench as service

app = Flask(__name__, static_folder=None)
# Configurable request size cap (1 MiB) for local JSON payloads.
app.config["MAX_CONTENT_LENGTH"] = 1_048_576
UI = Path("/app/ui")
PASSWORD = Path("/run/secrets/workbench_password").read_text().strip()


@app.before_request
def check_local_request():
    g.request_id = str(uuid4())
    if request.host.split(":")[0].lower() not in {"localhost", "127.0.0.1"}:
        raise service.WorkbenchError(403, "Giao diện chỉ dùng trên máy cá nhân.")
    if request.method in {"POST", "PUT", "DELETE"}:
        origin = request.headers.get("Origin")
        if origin and urlsplit(origin).netloc != request.host:
            raise service.WorkbenchError(403, "Nguồn gửi yêu cầu không hợp lệ.")
        if not request.is_json:
            raise service.WorkbenchError(415, "Yêu cầu cần nội dung JSON.")


@app.after_request
def response_headers(response):
    response.headers["X-Request-ID"] = g.request_id
    response.headers["Cache-Control"] = "no-store"
    response.headers["X-Content-Type-Options"] = "nosniff"
    return response


@app.errorhandler(service.WorkbenchError)
def domain_error(error):
    return jsonify(error=error.message), error.status


@app.errorhandler(HTTPException)
def http_error(error):
    return jsonify(error=error.description), error.code


@app.errorhandler(psycopg.Error)
def database_error(error):
    app.logger.error("Database failure request=%s sqlstate=%s", g.request_id, error.sqlstate)
    if isinstance(error, psycopg.IntegrityError):
        return jsonify(error="Dữ liệu trùng hoặc liên kết không hợp lệ."), 409
    return jsonify(error="Không thể xử lý yêu cầu PostgreSQL."), 503


def payload():
    value = request.get_json()
    if not isinstance(value, dict):
        raise service.WorkbenchError(400, "Dữ liệu phải là một đối tượng JSON.")
    return value


def dispatch(operation, *args, status=200):
    with psycopg.connect(password=PASSWORD, row_factory=dict_row, connect_timeout=5) as conn:
        result = operation(conn, *args)
    return jsonify(result), status


@app.get("/")
def index():
    return send_from_directory(UI, "index.html")


@app.get("/<any(app.js,style.css):filename>")
def asset(filename):
    return send_from_directory(UI, filename)


@app.route("/api/repos", methods=["GET", "POST"])
def repositories():
    if request.method == "POST":
        return dispatch(service.create_repo, payload(), status=201)
    return dispatch(service.list_repos)


@app.route("/api/repos/<uuid:rid>", methods=["GET", "PUT", "DELETE"])
def repository(rid):
    if request.method == "GET":
        return dispatch(service.get_repo, str(rid))
    operation = service.update_repo if request.method == "PUT" else service.delete_repo
    return dispatch(operation, str(rid), payload())


@app.post("/api/repos/<uuid:rid>/nodes")
def add_node(rid):
    return dispatch(service.create_node, str(rid), payload(), status=201)


@app.route("/api/repos/<uuid:rid>/nodes/<uuid:nid>", methods=["PUT", "DELETE"])
def node(rid, nid):
    operation = service.update_node if request.method == "PUT" else service.delete_node
    return dispatch(operation, str(rid), str(nid), payload())


@app.post("/api/repos/<uuid:rid>/nodes/<uuid:nid>/auto-link")
def auto_link(rid, nid):
    return dispatch(service.auto_link_node, str(rid), str(nid))


@app.post("/api/repos/<uuid:rid>/unlink")
def unlink(rid):
    return dispatch(service.unlink_edges, str(rid), payload())
