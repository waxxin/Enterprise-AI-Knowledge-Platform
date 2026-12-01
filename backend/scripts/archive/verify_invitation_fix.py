# -*- coding: utf-8 -*-
"""邀请权限修复的运行态 HTTP 验证（独立临时数据库，验证后删除）。"""
import sys

import httpx

BASE = "http://127.0.0.1:8001/api"
results = []


def step(name, ok, detail):
    results.append((name, ok, detail))
    print(f"{'PASS' if ok else 'FAIL'} | {name} | {detail}")


def register(client, email, company):
    r = client.post(f"{BASE}/auth/register", json={
        "company_name": company, "email": email, "password": "password123"})
    assert r.status_code == 200, r.text
    return r.json()["access_token"]


def auth(token):
    return {"Authorization": f"Bearer {token}"}


def main():
    c = httpx.Client(timeout=10)
    a = register(c, "verify.a@example.com", "验证企业A")
    b_raw = "verify.b@example.com"

    # 管理员邀请普通成员 B 并接受
    r = c.post(f"{BASE}/org/invitations", json={"email": b_raw}, headers=auth(a))
    assert r.status_code == 201, r.text
    r = c.post(f"{BASE}/auth/invitations/accept",
               json={"token": r.json()["invite_token"], "password": "password123"})
    assert r.status_code == 200, r.text
    b = r.json()["access_token"]

    # 创建仅含 org:invite 的自定义角色并分配给 B
    perms = c.get(f"{BASE}/org/permissions", headers=auth(a)).json()["items"]
    invite_perm = next(p["id"] for p in perms if p["code"] == "org:invite")
    r = c.post(f"{BASE}/org/roles", json={"name": "HR专员", "permission_ids": [invite_perm]}, headers=auth(a))
    role_id = r.json()["id"]
    members = c.get(f"{BASE}/org/members", headers=auth(a)).json()["items"]
    b_mid = next(m["membership_id"] for m in members if m["email"] == b_raw)
    r = c.patch(f"{BASE}/org/members/{b_mid}", json={"role_ids": [role_id]}, headers=auth(a))
    assert r.status_code == 200, r.text

    roles = c.get(f"{BASE}/org/roles", headers=auth(a)).json()["items"]
    admin_role = next(x["id"] for x in roles if x["code"] == "admin")
    member_role = next(x["id"] for x in roles if x["code"] == "member")

    # 1. B 直接构造请求提交 admin role_id → 403
    r = c.post(f"{BASE}/org/invitations", json={"email": "verify.v1@example.com", "role_id": admin_role}, headers=auth(b))
    step("普通邀请人提交 admin role_id", r.status_code == 403, f"HTTP {r.status_code} body={r.json()}")

    # 2. B 提交普通角色 → 201，接受成功且仅获 member 角色
    r = c.post(f"{BASE}/org/invitations", json={"email": "verify.v2@example.com", "role_id": member_role}, headers=auth(b))
    ok_create = r.status_code == 201
    it = r.json()["invite_token"]
    r2 = c.post(f"{BASE}/auth/invitations/accept", json={"token": it, "password": "password123"})
    ok_accept = r2.status_code == 200
    v2_token = r2.json().get("access_token") if ok_accept else None
    roles_v2 = c.get(f"{BASE}/auth/me", headers=auth(v2_token)).json() if v2_token else {}
    step("普通邀请人提交普通角色", ok_create and ok_accept,
         f"create HTTP {r.status_code}, accept HTTP {r2.status_code}, me.roles={roles_v2.get('roles')}")

    # 3. 管理员合法邀请 admin 角色 → 201，接受成功
    r = c.post(f"{BASE}/org/invitations", json={"email": "verify.v3@example.com", "role_id": admin_role}, headers=auth(a))
    ok_create = r.status_code == 201
    r2 = c.post(f"{BASE}/auth/invitations/accept", json={"token": r.json()["invite_token"], "password": "password123"})
    v3_email = "verify.v3@example.com"
    members3 = c.get(f"{BASE}/org/members", headers=auth(a)).json()["items"]
    v3 = next((m for m in members3 if m["email"] == v3_email), None)
    has_admin = bool(v3 and any(x["id"] == admin_role for x in v3.get("roles", [])))
    step("管理员合法邀请 admin 角色", ok_create and r2.status_code == 200 and has_admin,
         f"create HTTP {r.status_code}, accept HTTP {r2.status_code}, 新成员为管理员={has_admin}")

    # 4. 已使用邀请重放 → 422
    r = c.post(f"{BASE}/auth/invitations/accept", json={"token": it, "password": "password123"})
    step("已使用的邀请重放被拒", r.status_code == 422, f"HTTP {r.status_code} body={r.json()}")

    # 5. 跨租户 role_id → 404
    t2 = register(c, "verify.t2@example.com", "验证企业B")
    roles2 = c.get(f"{BASE}/org/roles", headers=auth(t2)).json()["items"]
    other_admin_role = next(x["id"] for x in roles2 if x["code"] == "admin")
    r = c.post(f"{BASE}/org/invitations", json={"email": "verify.v4@example.com", "role_id": other_admin_role}, headers=auth(a))
    step("跨租户 role_id 创建邀请被拒", r.status_code == 404, f"HTTP {r.status_code} body={r.json()}")

    # 6. 健康检查
    r = c.get(f"{BASE}/health")
    step("服务健康检查", r.status_code == 200 and r.json()["status"] == "ok", f"HTTP {r.status_code} {r.json()['status']}")

    failed = [x for x in results if not x[1]]
    print(f"\n{len(results) - len(failed)}/{len(results)} 项通过" + (f"，失败 {len(failed)} 项" if failed else ""))
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
