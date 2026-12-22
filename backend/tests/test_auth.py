from __future__ import annotations

from typing import Annotated
from uuid import UUID, uuid4

import httpx
import pytest
from fastapi import Depends, FastAPI, HTTPException
from sqlalchemy import text

from app.shared.database import AppSessionLocal
from app.shared.security import (
    TenantContext,
    create_access_token,
    decode_access_token,
    hash_password,
    require_roles,
    verify_password,
)


def test_password_hashing_roundtrip() -> None:
    hashed = hash_password("S3cur3-P@ssword!")
    assert hashed != "S3cur3-P@ssword!"
    assert verify_password("S3cur3-P@ssword!", hashed) is True
    assert verify_password("wrong-password", hashed) is False
    assert verify_password("anything", "not-a-valid-bcrypt-hash") is False


def test_jwt_roundtrip_and_invalid_tokens() -> None:
    ctx = TenantContext(
        user_id=uuid4(),
        tenant_id=uuid4(),
        role="editor",
        acl_groups=["general", "finance"],
    )
    token = create_access_token(ctx, expires_minutes=15)
    decoded = decode_access_token(token)
    assert decoded == ctx

    expired_token = create_access_token(ctx, expires_minutes=-1)
    with pytest.raises(HTTPException) as exc_expired:
        decode_access_token(expired_token)
    assert exc_expired.value.status_code == 401

    with pytest.raises(HTTPException) as exc_bad:
        decode_access_token("not.a.valid.jwt")
    assert exc_bad.value.status_code == 401


async def test_require_roles_guard() -> None:
    guard_app = FastAPI()

    @guard_app.get("/admin-or-editor")
    async def protected(
        ctx: Annotated[TenantContext, Depends(require_roles("admin", "editor"))],
    ) -> dict[str, str]:
        return {"role": ctx.role}

    transport = httpx.ASGITransport(app=guard_app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as ac:
        # Missing token -> 401
        resp_missing = await ac.get("/admin-or-editor")
        assert resp_missing.status_code == 401

        # Viewer -> 403
        viewer_token = create_access_token(
            TenantContext(
                user_id=uuid4(),
                tenant_id=uuid4(),
                role="viewer",
                acl_groups=["general"],
            )
        )
        resp_viewer = await ac.get(
            "/admin-or-editor",
            headers={"Authorization": f"Bearer {viewer_token}"},
        )
        assert resp_viewer.status_code == 403

        # Editor -> 200
        editor_token = create_access_token(
            TenantContext(
                user_id=uuid4(),
                tenant_id=uuid4(),
                role="editor",
                acl_groups=["general"],
            )
        )
        resp_editor = await ac.get(
            "/admin-or-editor",
            headers={"Authorization": f"Bearer {editor_token}"},
        )
        assert resp_editor.status_code == 200
        assert resp_editor.json() == {"role": "editor"}


async def test_register_login_me_flow(client: httpx.AsyncClient) -> None:
    suffix = uuid4().hex[:8]
    slug = f"org-{suffix}"
    email = f"admin-{suffix}@example.com"
    password = "strong-password-123"
    created_tenant_id: UUID | None = None

    try:
        # Register new tenant + admin user
        reg_resp = await client.post(
            "/api/v1/auth/register",
            json={
                "tenant_name": f"Org {suffix}",
                "tenant_slug": slug,
                "email": email,
                "password": password,
            },
        )
        assert reg_resp.status_code == 201
        reg_data = reg_resp.json()
        created_tenant_id = UUID(reg_data["tenant"]["id"])
        assert reg_data["token_type"] == "bearer"
        assert reg_data["user"]["email"] == email
        assert reg_data["user"]["role"] == "admin"
        assert set(reg_data["user"]["acl_groups"]) == {"general", "admin"}
        assert reg_data["tenant"]["slug"] == slug

        # Duplicate slug -> 409
        dup_slug = await client.post(
            "/api/v1/auth/register",
            json={
                "tenant_name": "Another Org",
                "tenant_slug": slug,
                "email": f"other-{suffix}@example.com",
                "password": password,
            },
        )
        assert dup_slug.status_code == 409

        # Duplicate email -> 409
        dup_email = await client.post(
            "/api/v1/auth/register",
            json={
                "tenant_name": "Another Org",
                "tenant_slug": f"other-{suffix}",
                "email": email,
                "password": password,
            },
        )
        assert dup_email.status_code == 409

        # Login with valid credentials
        login_resp = await client.post(
            "/api/v1/auth/login",
            json={"email": email, "password": password},
        )
        assert login_resp.status_code == 200
        token = login_resp.json()["access_token"]

        # Login with bad password -> 401
        bad_login = await client.post(
            "/api/v1/auth/login",
            json={"email": email, "password": "wrong-password"},
        )
        assert bad_login.status_code == 401

        # /me with valid token -> 200
        me_resp = await client.get(
            "/api/v1/auth/me",
            headers={"Authorization": f"Bearer {token}"},
        )
        assert me_resp.status_code == 200
        me_data = me_resp.json()
        assert me_data["user"]["email"] == email
        assert me_data["tenant"]["slug"] == slug

        # /me without token -> 401
        me_missing = await client.get("/api/v1/auth/me")
        assert me_missing.status_code == 401

        # /me with invalid token -> 401
        me_bad = await client.get(
            "/api/v1/auth/me",
            headers={"Authorization": "Bearer invalid.jwt.token"},
        )
        assert me_bad.status_code == 401
    finally:
        if created_tenant_id is not None:
            async with AppSessionLocal() as session:
                await session.execute(
                    text("DELETE FROM tenants WHERE id = :tid"),
                    {"tid": created_tenant_id},
                )
                await session.commit()


async def test_demo_tenant_switcher(client: httpx.AsyncClient) -> None:
    list_resp = await client.get("/api/v1/auth/demo-tenants")
    assert list_resp.status_code == 200
    tenants = list_resp.json()
    slugs = {t["slug"] for t in tenants}
    assert slugs == {"acme-fintech", "nova-healthtech"}
    for t in tenants:
        assert {p["role"] for p in t["personas"]} == {"admin", "editor", "viewer"}

    # Switch to Acme FinTech admin
    acme_resp = await client.post(
        "/api/v1/auth/demo-switch",
        json={"tenant_slug": "acme-fintech", "role": "admin"},
    )
    assert acme_resp.status_code == 200
    acme_data = acme_resp.json()
    acme_ctx = decode_access_token(acme_data["access_token"])
    assert acme_ctx.role == "admin"
    assert "finance" in acme_ctx.acl_groups

    # Switch to Nova HealthTech editor
    nova_resp = await client.post(
        "/api/v1/auth/demo-switch",
        json={"tenant_slug": "nova-healthtech", "role": "editor"},
    )
    assert nova_resp.status_code == 200
    nova_data = nova_resp.json()
    nova_ctx = decode_access_token(nova_data["access_token"])
    assert nova_ctx.role == "editor"
    assert "clinical" in nova_ctx.acl_groups
    assert "finance" not in nova_ctx.acl_groups
    assert acme_ctx.tenant_id != nova_ctx.tenant_id

    # Verify /me reflects Nova HealthTech context
    me_resp = await client.get(
        "/api/v1/auth/me",
        headers={"Authorization": f"Bearer {nova_data['access_token']}"},
    )
    assert me_resp.status_code == 200
    assert me_resp.json()["tenant"]["slug"] == "nova-healthtech"
    assert me_resp.json()["user"]["email"] == "editor@nova.demo"

    # Unknown demo tenant -> 404
    missing_resp = await client.post(
        "/api/v1/auth/demo-switch",
        json={"tenant_slug": "unknown-corp", "role": "admin"},
    )
    assert missing_resp.status_code == 404
