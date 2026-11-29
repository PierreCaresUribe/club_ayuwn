"""Operador de datos ficticios: API real y solo altas de grupos por SQL.

No expone endpoints ni altera esquemas. El llamador custodia las credenciales
y valida el proyecto/base antes de proporcionar una conexión operativa directa.
Las altas, activaciones, tutelas y asignaciones usan la API y su auditoría.
"""
import json
import secrets
import ssl
from urllib.error import HTTPError
from urllib.request import HTTPRedirectHandler, HTTPSHandler, Request, build_opener
from uuid import NAMESPACE_URL, uuid5, uuid4

import certifi
from psycopg.rows import dict_row

DATASET = "club-ayuwn-demo-v1"
ORIGIN = "https://club-ayuwn.onrender.com"
ACTOR = "admin_demo"
PEOPLE = (
    ("camila", "Camila", "Solís Leiva", "guardian", "camila.solis"),
    ("valentina", "Valentina", "Muñoz Araya", "guardian", "valentina.munoz"),
    ("daniela", "Daniela", "Contreras Soto", "guardian", "daniela.contreras"),
    ("natalia", "Natalia", "Ferrada Rivas", "teacher", "natalia.ferrada"),
    ("fernanda", "Fernanda", "Lagos Morales", "teacher", "fernanda.lagos"),
)
GROUPS = {"morning": "Grupo Mañana", "afternoon": "Grupo Tarde"}
STUDENTS = (
    ("emilia", "Emilia Rojas Solís", "camila", "morning"),
    ("martina", "Martina Rojas Solís", "camila", "afternoon"),
    ("antonia", "Antonia Rojas Solís", "camila", "morning"),
    ("sofia", "Sofía Pérez Muñoz", "valentina", "afternoon"),
    ("isidora", "Isidora Pérez Muñoz", "valentina", "morning"),
    ("florencia", "Florencia Pérez Muñoz", "valentina", "afternoon"),
    ("julieta", "Julieta Fuentes Contreras", "daniela", "morning"),
    ("amanda", "Amanda Fuentes Contreras", "daniela", "afternoon"),
    ("catalina", "Catalina Fuentes Contreras", "daniela", "morning"),
)
TEACHING = (("natalia", "morning"), ("fernanda", "afternoon"))


class DemoPopulationError(RuntimeError):
    pass


def request_id(kind, key):
    return uuid5(NAMESPACE_URL, f"{ORIGIN}/fixtures/{DATASET}/{kind}/{key}")


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class DemoAPI:
    def __init__(self, origin):
        if origin != ORIGIN:
            raise DemoPopulationError("El destino no es el servicio de demostración confirmado.")
        self.origin = origin.rstrip("/")
        self.opener = build_opener(_NoRedirect(), HTTPSHandler(context=ssl.create_default_context(cafile=certifi.where())))

    def call(self, method, path, data=None, *, token=None, expected=(200,)):
        if not path.startswith("/api/") or "?" in path or "#" in path:
            raise DemoPopulationError("Ruta de operador no admitida.")
        headers = {"Content-Type": "application/json"}
        if token:
            headers["Authorization"] = "Bearer " + token
        payload = None if data is None else json.dumps(data).encode("utf-8")
        req = Request(self.origin + path, data=payload, headers=headers, method=method)
        try:
            response = self.opener.open(req, timeout=45)
        except HTTPError as error:
            response = error
        with response:
            status = response.status
            if status not in expected:
                # Never include response bodies, tokens, passwords or codes.
                raise DemoPopulationError(f"La operación {method} {path} devolvió HTTP {status}.")
            body = response.read(1_048_577)
            if len(body) > 1_048_576:
                raise DemoPopulationError("Respuesta del operador demasiado grande.")
        return json.loads(body) if body else None

    def login(self, username, password, role):
        result = self.call("POST", "/api/auth/login/", {"username": username, "password": password})
        if result.get("role") != role:
            raise DemoPopulationError("El inicio de sesión no corresponde al rol esperado.")
        return result["access"]


class DemoPopulation:
    def __init__(self, database, api, state, save_state):
        if state.get("dataset") != DATASET:
            raise DemoPopulationError("El archivo privado no pertenece a este conjunto de demostración.")
        if not database.autocommit:
            raise DemoPopulationError("El operador requiere una conexión directa en autocommit.")
        self.db, self.api, self.state, self.save = database, api, state, save_state

    def one(self, query, params=()):
        with self.db.cursor(row_factory=dict_row) as cursor:
            cursor.execute(query, params)
            return cursor.fetchone()

    def person(self, person):
        key, first, last, role, username = person
        row = self.one(
            "SELECT u.id,u.username,u.role,u.is_active,u.is_staff,u.is_superuser, "
            "left(u.password,1)<>'!' AS usable,r.payload FROM accounts_accountregistration r "
            "JOIN accounts_user u ON u.id=r.target_id WHERE r.actor_id=%s AND r.request_id=%s",
            [self.actor, request_id("account", key)],
        )
        if row:
            payload = row["payload"]
            if any(payload.get(k) != v for k, v in (("first_name", first), ("last_name", last), ("role", role))):
                raise DemoPopulationError("Una petición del conjunto pertenece a otros datos.")
            if row["role"] != role or row["is_staff"] or row["is_superuser"] or (row["usable"] and not row["is_active"]):
                raise DemoPopulationError("Una cuenta del conjunto requiere revisión; no se cambiará su acceso.")
        elif self.one("SELECT id FROM accounts_user WHERE lower(username)=lower(%s)", [username]):
            raise DemoPopulationError("Un nombre de usuario ya existe fuera de esta carga.")
        return row

    def groups(self):
        known = dict(self.state.get("groups", {}))
        # Recover stable IDs from immutable original registration payloads.
        for key, _, _, group in STUDENTS:
            row = self.one("SELECT payload FROM club_studentregistration WHERE actor_id=%s AND request_id=%s",
                           [self.actor, request_id("student", key)])
            if row:
                previous = known.setdefault(group, row["payload"]["group_id"])
                if previous != row["payload"]["group_id"]:
                    raise DemoPopulationError("Las referencias de grupos requieren revisión.")
        if known:
            if set(known) != set(GROUPS) or any(not self.one("SELECT id FROM club_traininggroup WHERE id=%s", [pk]) for pk in known.values()):
                raise DemoPopulationError("Falta un grupo previamente registrado; no se reemplazará automáticamente.")
            self.state["groups"] = known
            self.save()
            return known
        # Initial atomic group creation. No updates or adoption of unrelated rows.
        with self.db.transaction():
            for key, name in GROUPS.items():
                if self.one("SELECT id FROM club_traininggroup WHERE name=%s", [name]):
                    raise DemoPopulationError("Existe un grupo homónimo sin referencia del conjunto.")
                known[key] = self.one("INSERT INTO club_traininggroup(name) VALUES(%s) RETURNING id", [name])["id"]
            self.state["groups"] = known
            self.save()
        return known

    def run(self, root_password):
        self.db.execute("SELECT pg_advisory_lock(%s)", [792420180513])
        token = None
        try:
            actor = self.one("SELECT id,role,is_active,is_staff,is_superuser FROM accounts_user WHERE username=%s", [ACTOR])
            if not actor or actor["role"] != "super_admin" or not all(actor[k] for k in ("is_active", "is_staff", "is_superuser")):
                raise DemoPopulationError("Falta el administrador autorizado de la demostración.")
            self.actor = actor["id"]
            registrations = {}
            for key, _, _, _ in STUDENTS:
                previous = self.one("SELECT payload FROM club_studentregistration WHERE actor_id=%s AND request_id=%s",
                                    [self.actor, request_id("student", key)])
                registrations[key] = previous["payload"] if previous else None
                if previous is None and self.state.get("initial_categories", {}).get(key) not in (
                    "INICIO", "INTERMEDIO", "PREPARACION", "FEDERADA",
                ):
                    raise DemoPopulationError("Falta confirmar la categoría inicial de las nuevas alumnas ficticias; no se deducirá del grupo.")
                if previous is None and not all(self.state.get("student_profiles", {}).get(key, {}).get(field) for field in ("birth_date", "contact_phone")):
                    raise DemoPopulationError("Faltan nacimiento y contacto explícitos para las nuevas alumnas ficticias.")
            for person in PEOPLE:
                row = self.person(person)  # Check every collision before mutation.
                if row and row["is_active"] and person[0] not in self.state.get("people", {}):
                    raise DemoPopulationError("Falta el archivo privado de una cuenta activa; no se restablecerá su contraseña.")
            token = self.api.login(ACTOR, root_password, "super_admin")
            groups = self.groups()
            people = self.state.setdefault("people", {})
            active = {}
            activated = []
            for person in PEOPLE:
                key, first, last, role, username = person
                row = self.person(person)
                credential = people.setdefault(key, {"username": username, "password": secrets.token_urlsafe(24)})
                self.save()
                activation = None
                if row is None:
                    created = self.api.call("POST", "/api/accounts/registro-pendiente/", {
                        "request_id": str(request_id("account", key)), "first_name": first, "last_name": last, "role": role,
                        "contact_phone": f"+5690000000{PEOPLE.index(person)}",
                    }, token=token, expected=(200, 201))
                    activation = created.get("activation")
                    row = self.person(person)
                if not row["is_active"]:
                    if activation is None:
                        emitted = self.api.call("POST", f"/api/accounts/{row['id']}/codigo-activacion/", {
                            "request_id": str(uuid4()),
                        }, token=token, expected=(201,))
                        activation = emitted["activation"]
                    self.api.call("POST", "/api/auth/activate/", {
                        "username": row["username"], "code": activation["code"], "new_password": credential["password"],
                    })
                    activated.append(key)
                    row = self.person(person)
                credential["username"] = row["username"]
                active[key] = row["id"]
                self.save()
            students = {}
            for key, name, guardian, group in STUDENTS:
                payload = registrations[key]
                if payload is None:
                    payload = {"display_name": name, "guardian_id": active[guardian],
                               "group_id": groups[group], "category": self.state["initial_categories"][key],
                               **self.state["student_profiles"][key]}
                created = self.api.call("POST", "/api/alumnas/registro/", {
                    "identity_verified": True,
                    "request_id": str(request_id("student", key)), **payload,
                }, token=token, expected=(200, 201))
                students[key] = created["id"]
            assignments = self.state.setdefault("assignments", {})
            for teacher, group in TEACHING:
                old = self.one("SELECT id FROM club_teachingassignment WHERE teacher_id=%s AND group_id=%s ORDER BY id LIMIT 1",
                               [active[teacher], groups[group]])
                if old:
                    assignments[teacher] = old["id"]  # Preserve edits or revocation.
                else:
                    at = self.one("SELECT clock_timestamp() AS instant")["instant"].isoformat()
                    created = self.api.call("POST", "/api/asignaciones-docentes/", {
                        "teacher_id": active[teacher], "group_id": groups[group], "starts_at": at,
                        "ends_at": None, "is_substitution": False,
                    }, token=token, expected=(200, 201))
                    assignments[teacher] = created["id"]
                self.save()
            self.state["students"] = students
            self.save()
            result = {"dataset": DATASET, "guardians": 3, "teachers": 2, "students": 9, "groups": 2,
                      "newly_activated": len(activated), "additional_administrators_created": False}
            return result
        finally:
            try:
                if token:
                    self.api.call("POST", "/api/auth/logout/", token=token, expected=(204, 401))
            finally:
                self.db.execute("SELECT pg_advisory_unlock(%s)", [792420180513])
