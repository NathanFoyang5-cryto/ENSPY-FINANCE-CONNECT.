from tests.conftest import login

ANDROID = "Mozilla/5.0 (Linux; Android 13; SM-A145F) AppleWebKit/537.36 Chrome/120.0 Mobile Safari/537.36"


def _register(client, email, mat, pwd="Etude2026", **kw):
    body = {"full_name": "Nadège Ateba", "matricule": mat, "email": email, "role": "student",
            "department": "Génie informatique", "password": pwd, "password_confirm": pwd, "accept_terms": True,
            "payment_pin": "73915", "payment_pin_confirm": "73915"}
    body.update(kw)
    return client.post("/api/auth/register", json=body, headers={"X-Client-User-Agent": ANDROID})


def test_register_rules(client):
    assert _register(client, "a@exemple.cm", "ENSPY25A001", accept_terms=False).status_code == 422
    assert _register(client, "a@exemple.cm", "ENSPY25A001", password_confirm="Autre2026").status_code == 422
    assert _register(client, "a@exemple.cm", "ENSPY25A001", pwd="motdepasse").status_code == 422
    assert _register(client, "a@exemple.cm", "ENSPY25A001", role="finance_manager").status_code == 422
    r = _register(client, "a@exemple.cm", "ENSPY25A001")
    assert r.status_code == 201 and r.json()["user"]["created_via"] == "inscription" and r.json()["access_token"]
    assert _register(client, "A@exemple.cm", "ENSPY25A002").status_code == 409  # adresse déjà prise
    assert _register(client, "b@exemple.cm", "enspy25a001").status_code == 409  # matricule déjà pris


def test_change_password_closes_other_sessions(client):
    r = _register(client, "c@exemple.cm", "ENSPY25C001")
    h1 = {"Authorization": "Bearer " + r.json()["access_token"]}
    t2 = client.post("/api/auth/login", json={"email": "c@exemple.cm", "password": "Etude2026"}).json()["access_token"]
    h2 = {"Authorization": "Bearer " + t2}
    assert client.post("/api/auth/change-password", headers=h1, json={
        "current_password": "faux", "new_password": "Nouveau2026", "new_password_confirm": "Nouveau2026"}).status_code == 403
    assert client.post("/api/auth/change-password", headers=h1, json={
        "current_password": "Etude2026", "new_password": "Nouveau2026", "new_password_confirm": "Nouveau2026"}).status_code == 200
    assert client.get("/api/auth/me", headers=h1).status_code == 200
    assert client.get("/api/auth/me", headers=h2).status_code == 401  # autre appareil déconnecté


def test_admin_sees_accounts_sessions_and_closes_one(client, admin_tech, student):
    r = _register(client, "d@exemple.cm", "ENSPY25D001")
    h = {"Authorization": "Bearer " + r.json()["access_token"]}
    for _ in range(3):
        client.post("/api/auth/login", json={"email": "d@exemple.cm", "password": "faux1234"})
    acc = {a["email"]: a for a in client.get("/api/admin/accounts", headers=admin_tech).json()}
    d = acc["d@exemple.cm"]
    assert d["created_via"] == "inscription" and d["logins"] == 1 and d["online"] and d["devices"] == ["Téléphone Android"]
    s = client.get("/api/admin/sessions", headers=admin_tech).json()
    assert any("d@exemple.cm" in a for a in s["alerts"]) and s["kpis"]["failed_24h"] >= 3
    sid = next(x["id"] for x in s["online"] if x["email"] == "d@exemple.cm")
    assert client.post(f"/api/admin/sessions/{sid}/close", headers=admin_tech).json()["state"] == "Fermée par l'administrateur"
    me = client.get("/api/auth/me", headers=h)
    assert me.status_code == 401 and "fermée" in me.json()["detail"]
    assert client.get("/api/admin/sessions", headers=student).status_code == 403


def test_logout_and_deactivation(client, admin_tech):
    r = _register(client, "e@exemple.cm", "ENSPY25E001")
    h, uid = {"Authorization": "Bearer " + r.json()["access_token"]}, r.json()["user"]["id"]
    client.post(f"/api/admin/users/{uid}/toggle", headers=admin_tech)
    assert client.get("/api/auth/me", headers=h).status_code == 401
    assert client.post("/api/auth/login", json={"email": "e@exemple.cm", "password": "Etude2026"}).status_code == 403
    client.post(f"/api/admin/users/{uid}/toggle", headers=admin_tech)
    t = client.post("/api/auth/login", json={"email": "e@exemple.cm", "password": "Etude2026"}).json()["access_token"]
    hh = {"Authorization": "Bearer " + t}
    assert client.post("/api/auth/logout", headers=hh).status_code == 200
    assert client.get("/api/auth/me", headers=hh).status_code == 401


def test_receipt_has_school_logo():
    import os
    assert os.path.exists(os.path.join(os.path.dirname(__file__), "..", "assets", "enspy_logo.png"))
