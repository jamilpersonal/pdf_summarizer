import uuid


def test_health(client):
    response = client.get("/api/health")
    assert response.status_code == 200
    assert response.json()["status"] == "ok"


def test_public_config(client):
    data = client.get("/api/config").json()
    assert data["ai_enabled"] is False
    assert data["max_upload_mb"] == 1


def test_security_headers(client):
    headers = client.get("/api/health").headers
    assert headers["x-content-type-options"] == "nosniff"
    assert "default-src 'self'" in headers["content-security-policy"]


def test_frontend_is_served(client):
    response = client.get("/")
    assert response.status_code == 200
    assert "PDF Summarizer" in response.text


class TestAuth:
    def test_signup_and_login(self, client):
        email = f"a-{uuid.uuid4().hex[:6]}@example.com"
        created = client.post("/api/auth/signup", json={"email": email, "password": "longenough1"})
        assert created.status_code == 201
        assert "password" not in created.text
        login = client.post("/api/auth/login", data={"username": email, "password": "longenough1"})
        assert login.status_code == 200
        me = client.get("/api/auth/me", headers={"Authorization": f"Bearer {login.json()['access_token']}"})
        assert me.json()["email"] == email

    def test_duplicate_email_is_rejected_case_insensitively(self, client):
        email = f"dup-{uuid.uuid4().hex[:6]}@example.com"
        assert client.post("/api/auth/signup", json={"email": email, "password": "longenough1"}).status_code == 201
        again = client.post("/api/auth/signup", json={"email": email.upper(), "password": "longenough1"})
        assert again.status_code == 409

    def test_short_password_is_rejected(self, client):
        response = client.post("/api/auth/signup", json={"email": "x@example.com", "password": "short"})
        assert response.status_code == 422

    def test_wrong_password_is_rejected(self, client, auth_headers):
        response = client.post("/api/auth/login", data={"username": "nobody@example.com", "password": "whatever123"})
        assert response.status_code == 401

    def test_protected_routes_need_a_token(self, client):
        assert client.get("/api/auth/me").status_code == 401
        assert client.get("/api/documents").status_code == 401
        assert client.post("/api/documents/upload", files={"file": ("a.pdf", b"%PDF-1.4")}).status_code == 401

    def test_invalid_token_is_rejected(self, client):
        assert client.get("/api/auth/me", headers={"Authorization": "Bearer nonsense"}).status_code == 401


class TestDocuments:
    def test_full_flow(self, client, auth_headers, pdf_factory):
        upload = client.post(
            "/api/documents/upload",
            headers=auth_headers,
            files={"file": ("photosynthesis.pdf", pdf_factory(pages=2), "application/pdf")},
        )
        assert upload.status_code == 201
        doc = upload.json()
        assert doc["filename"] == "photosynthesis.pdf"
        assert doc["page_count"] == 2
        assert doc["summary"] and doc["notes"] and doc["key_terms"]
        assert doc["engine"] == "extractive"

        listing = client.get("/api/documents", headers=auth_headers).json()
        assert [d["id"] for d in listing] == [doc["id"]]
        assert client.get(f"/api/documents/{doc['id']}", headers=auth_headers).status_code == 200

        assert client.delete(f"/api/documents/{doc['id']}", headers=auth_headers).status_code == 204
        assert client.get(f"/api/documents/{doc['id']}", headers=auth_headers).status_code == 404

    def test_users_cannot_see_each_others_documents(self, client, auth_headers, pdf_factory):
        doc_id = client.post(
            "/api/documents/upload", headers=auth_headers, files={"file": ("a.pdf", pdf_factory())}
        ).json()["id"]

        email = f"other-{uuid.uuid4().hex[:6]}@example.com"
        client.post("/api/auth/signup", json={"email": email, "password": "longenough1"})
        token = client.post("/api/auth/login", data={"username": email, "password": "longenough1"}).json()["access_token"]
        other = {"Authorization": f"Bearer {token}"}

        assert client.get(f"/api/documents/{doc_id}", headers=other).status_code == 404
        assert client.delete(f"/api/documents/{doc_id}", headers=other).status_code == 404
        assert client.get("/api/documents", headers=other).json() == []

    def test_non_pdf_is_rejected(self, client, auth_headers):
        response = client.post(
            "/api/documents/upload", headers=auth_headers, files={"file": ("notes.pdf", b"just some text")}
        )
        assert response.status_code == 400

    def test_oversized_file_is_rejected(self, client, auth_headers):
        big = b"%PDF-1.4\n" + b"0" * (2 * 1024 * 1024)
        response = client.post("/api/documents/upload", headers=auth_headers, files={"file": ("big.pdf", big)})
        assert response.status_code == 413

    def test_scanned_pdf_gets_a_helpful_error(self, client, auth_headers, pdf_factory):
        response = client.post(
            "/api/documents/upload", headers=auth_headers, files={"file": ("scan.pdf", pdf_factory(blank=True))}
        )
        assert response.status_code == 422
        assert "scanned" in response.json()["detail"]


class TestChatAndNotes:
    def _upload(self, client, headers, pdf_factory):
        response = client.post(
            "/api/documents/upload", headers=headers, files={"file": ("bio.pdf", pdf_factory(pages=2), "application/pdf")}
        )
        assert response.status_code == 201
        return response.json()

    def test_chat_flow(self, client, auth_headers, pdf_factory):
        doc = self._upload(client, auth_headers, pdf_factory)
        url = f"/api/documents/{doc['id']}/chat"
        assert client.get(url, headers=auth_headers).json() == []

        turn = client.post(url, headers=auth_headers, json={"message": "What does Rubisco do?"})
        assert turn.status_code == 200
        body = turn.json()
        assert body["user"]["role"] == "user" and body["assistant"]["role"] == "assistant"
        assert "Rubisco" in body["assistant"]["content"]
        assert body["assistant"]["sources"] and body["assistant"]["sources"][0]["page"] in (1, 2)

        assert len(client.get(url, headers=auth_headers).json()) == 2
        assert client.delete(url, headers=auth_headers).status_code == 204
        assert client.get(url, headers=auth_headers).json() == []

    def test_chat_validates_input_and_ownership(self, client, auth_headers, pdf_factory):
        doc = self._upload(client, auth_headers, pdf_factory)
        url = f"/api/documents/{doc['id']}/chat"
        assert client.post(url, headers=auth_headers, json={"message": "   "}).status_code == 422
        assert client.post(url, headers=auth_headers, json={"message": "x" * 1001}).status_code == 422
        assert client.post(url, json={"message": "hi"}).status_code == 401

        email = f"chat-{uuid.uuid4().hex[:6]}@example.com"
        client.post("/api/auth/signup", json={"email": email, "password": "longenough1"})
        token = client.post("/api/auth/login", data={"username": email, "password": "longenough1"}).json()["access_token"]
        other = {"Authorization": f"Bearer {token}"}
        assert client.post(url, headers=other, json={"message": "hello there"}).status_code == 404
        assert client.get(url, headers=other).status_code == 404

    def test_notes_can_be_edited(self, client, auth_headers, pdf_factory):
        doc = self._upload(client, auth_headers, pdf_factory)
        url = f"/api/documents/{doc['id']}/notes"
        edited = {"notes": [{"heading": "My notes", "points": [{"text": "Remember ATP", "done": True, "starred": True}]}]}
        response = client.put(url, headers=auth_headers, json=edited)
        assert response.status_code == 200
        assert response.json()["notes"][0]["points"][0] == {"text": "Remember ATP", "done": True, "starred": True}
        again = client.get(f"/api/documents/{doc['id']}", headers=auth_headers).json()
        assert again["notes"][0]["heading"] == "My notes"
        assert client.put(url, headers=auth_headers, json={"notes": [{"heading": "", "points": []}]}).status_code == 422

    def test_flashcards(self, client, auth_headers, pdf_factory):
        doc = self._upload(client, auth_headers, pdf_factory)
        response = client.post(f"/api/documents/{doc['id']}/flashcards", headers=auth_headers)
        assert response.status_code == 200
        data = response.json()
        assert data["engine"] == "extractive" and data["cards"]
        assert "_____" in data["cards"][0]["question"]

    def test_deleting_a_document_removes_its_chat(self, client, auth_headers, pdf_factory):
        doc = self._upload(client, auth_headers, pdf_factory)
        url = f"/api/documents/{doc['id']}/chat"
        client.post(url, headers=auth_headers, json={"message": "What is photosynthesis?"})
        assert client.delete(f"/api/documents/{doc['id']}", headers=auth_headers).status_code == 204
        assert client.get(url, headers=auth_headers).status_code == 404
