# -*- coding: utf-8 -*-
"""第三轮：权限与租户安全测试（后端 API 层 + 实际检索结果，不依赖前端）。"""
import os
import sys
import time

sys.path.insert(0, os.path.dirname(__file__))
from kbtest_common import (BASE, auth, client, generate_test_files, record, register,
                           save_report, send_chat, upload_doc)

RUN = str(int(time.time()))[-6:]


def main():
    c = client()
    files = generate_test_files()

    # ---- 企业 A：管理员 + 三个成员（不同角色） ----
    a_admin = register(c, f"sec.a.admin.{RUN}@kbt.com", f"安全企业A-{RUN}")
    a_member = None
    r = c.post(f"{BASE}/org/invitations", json={"email": f"sec.a.member.{RUN}@kbt.com"}, headers=auth(a_admin))
    a_member = None
    # 邀请并接受（普通成员）
    r2 = c.post(f"{BASE}/auth/invitations/accept", json={
        "token": r.json()["invite_token"], "password": "password123", "display_name": "成员M"})
    a_member = r2.json()["access_token"]
    a_viewer = None

    kb_salary = c.post(f"{BASE}/kb", json={"name": f"薪酬保密库-{RUN}"}, headers=auth(a_admin)).json()["id"]
    kb_public = c.post(f"{BASE}/kb", json={"name": f"产品公开库-{RUN}"}, headers=auth(a_admin)).json()["id"]

    # 各上传一篇含独特内容的文档
    salary_md = os.path.join(os.path.dirname(__file__), "testdata", "salary_secret.md")
    public_md = os.path.join(os.path.dirname(__file__), "testdata", "product_public.md")
    with open(salary_md, "w", encoding="utf-8") as f:
        f.write("A 公司薪酬保密制度：管理层月薪系数为 3.5，普通员工系数为 1.2，年终奖为两个月工资。")
    with open(public_md, "w", encoding="utf-8") as f:
        f.write("A 公司公开产品资料：云雀协作软件支持在线文档编辑与实时同步，免费版支持 20 人团队。")
    r = upload_doc(c, a_admin, kb_salary, salary_md)
    assert r.status_code == 201 and r.json()["status"] == "completed", r.text
    r = upload_doc(c, a_admin, kb_public, public_md)
    assert r.status_code == 201 and r.json()["status"] == "completed", r.text

    # ---- 1. 未授权成员的直接 API 绕过尝试（不经过前端） ----
    r = c.get(f"{BASE}/kb/{kb_salary}", headers=auth(a_member))
    record("绕过前端:未授权成员GET知识库详情被拒(403)", r.status_code == 403, f"HTTP {r.status_code}")
    r = c.get(f"{BASE}/kb/{kb_salary}/documents", headers=auth(a_member))
    record("绕过前端:未授权成员列文档被拒(403)", r.status_code == 403, f"HTTP {r.status_code}")
    r = upload_doc(c, a_member, kb_salary, public_md)
    record("绕过前端:未授权成员上传被拒(403)", r.status_code == 403, f"HTTP {r.status_code}")
    r = c.patch(f"{BASE}/kb/{kb_salary}", json={"name": "改名攻击"}, headers=auth(a_member))
    record("绕过前端:未授权成员PATCH被拒(403)", r.status_code == 403, f"HTTP {r.status_code}")
    r = c.delete(f"{BASE}/kb/{kb_salary}", headers=auth(a_member))
    record("绕过前端:未授权成员DELETE被拒(403)", r.status_code == 403, f"HTTP {r.status_code}")
    # 自我提权：把自己加为库成员（需要库 write 权限）
    uid = next(m["user_id"] for m in c.get(f"{BASE}/org/members", headers=auth(a_admin)).json()["items"]
               if f"sec.a.member.{RUN}" in m["email"])
    r = c.post(f"{BASE}/kb/{kb_salary}/members", json={"user_id": uid, "role": "owner"}, headers=auth(a_member))
    record("绕过前端:自我提权为库owner被拒(403)", r.status_code == 403, f"HTTP {r.status_code}")
    # 部门提升不能带来库权限（部门与库权限无关，直接验证无授权即拒）
    r = c.post(f"{BASE}/kb/{kb_salary}/members", json={"user_id": uid, "role": "owner"}, headers=auth(a_admin))
    record("管理员可授权成员(基线)", r.status_code == 201, f"HTTP {r.status_code}")
    r = c.delete(f"{BASE}/kb/{kb_salary}/members/{uid}", headers=auth(a_admin))
    record("管理员移除授权(基线)", r.status_code == 200, f"HTTP {r.status_code}")

    # ---- 2. 无权知识库内容不进入模型上下文 ----
    # 成员未授权薪酬库：创建会话时被拒
    r = c.post(f"{BASE}/chat/conversations", json={"kb_ids": [kb_salary]}, headers=auth(a_member))
    record("无权库创建会话被拒(403)", r.status_code == 403, f"HTTP {r.status_code}")
    # 授权公开库（viewer），但问题指向薪酬库内容 → 检索范围仅限会话 kb_ids
    c.post(f"{BASE}/kb/{kb_public}/members", json={"user_id": uid, "role": "viewer"}, headers=auth(a_admin))
    conv = c.post(f"{BASE}/chat/conversations", json={"kb_ids": [kb_public]}, headers=auth(a_member)).json()["id"]
    ans, cites, _, _ = send_chat(c, a_member, conv, "管理层月薪系数是多少？")
    no_leak = ("3.5" not in (ans or "")) and not any("3.5" in (ci.get("snippet") or "") for ci in (cites or []))
    record("无权库内容不进入模型上下文(跨库检索隔离)", no_leak,
           f"答案前60字={(ans or '')[:60]!r}, 引用={[ci.get('title') for ci in (cites or [])]}")
    # 授权后同一问题可正常命中（证明非"内容丢失"而是权限隔离）
    c.post(f"{BASE}/kb/{kb_salary}/members", json={"user_id": uid, "role": "viewer"}, headers=auth(a_admin))
    conv2 = c.post(f"{BASE}/chat/conversations", json={"kb_ids": [kb_salary]}, headers=auth(a_member)).json()["id"]
    ans2, cites2, _, _ = send_chat(c, a_member, conv2, "管理层月薪系数是多少？")
    record("授权后同问题正常命中(对照)", any("3.5" in (ci.get("snippet") or "") for ci in (cites2 or [])),
           f"引用={[ci.get('title') for ci in (cites2 or [])]}")

    # ---- 3. 跨租户隔离（企业 B） ----
    b_admin = register(c, f"sec.b.admin.{RUN}@kbt.com", f"安全企业B-{RUN}")
    r = c.get(f"{BASE}/kb/{kb_salary}", headers=auth(b_admin))
    record("跨租户GET知识库表现为404", r.status_code == 404, f"HTTP {r.status_code}")
    r = c.get(f"{BASE}/kb/{kb_salary}/documents", headers=auth(b_admin))
    record("跨租户列文档被拒", r.status_code in (403, 404), f"HTTP {r.status_code}")
    r = c.post(f"{BASE}/chat/conversations", json={"kb_ids": [kb_salary]}, headers=auth(b_admin))
    record("跨租户用A企业库建会话被拒(404,不泄露存在性)", r.status_code in (403, 404),
           f"HTTP {r.status_code} {r.json()['message']}")
    # 跨租户文档 id 直接访问
    salary_doc_id = c.get(f"{BASE}/kb/{kb_salary}/documents", headers=auth(a_admin)).json()["items"][0]["id"]
    r = c.get(f"{BASE}/kb/{kb_salary}/documents/{salary_doc_id}", headers=auth(b_admin))
    record("跨租户文档详情404", r.status_code == 404, f"HTTP {r.status_code}")
    r = c.get(f"{BASE}/kb/{kb_salary}/documents/{salary_doc_id}/download", headers=auth(b_admin))
    record("跨租户文档下载404", r.status_code == 404, f"HTTP {r.status_code}")

    # 跨租户检索隔离：B 企业的会话（用 B 自己的空库）问 A 的薪酬内容
    kb_b = c.post(f"{BASE}/kb", json={"name": f"B企业库-{RUN}"}, headers=auth(b_admin)).json()["id"]
    conv_b = c.post(f"{BASE}/chat/conversations", json={"kb_ids": [kb_b]}, headers=auth(b_admin)).json()["id"]
    ans_b, cites_b, _, _ = send_chat(c, b_admin, conv_b, "管理层月薪系数是多少？")
    record("跨租户检索不命中A企业向量(向量层租户过滤)",
           "3.5" not in (ans_b or "") and not any("3.5" in (ci.get("snippet") or "") for ci in (cites_b or [])),
           f"答案前60字={(ans_b or '')[:60]!r}, 引用数={len(cites_b or [])}")

    # ---- 4. 停用成员后权限实时生效 ----
    members = c.get(f"{BASE}/org/members", headers=auth(a_admin)).json()["items"]
    m_mid = next(m["membership_id"] for m in members if f"sec.a.member.{RUN}" in m["email"])
    r = c.patch(f"{BASE}/org/members/{m_mid}", json={"status": "disabled"}, headers=auth(a_admin))
    record("管理员停用成员", r.status_code == 200, f"HTTP {r.status_code}")
    r = c.get(f"{BASE}/kb", headers=auth(a_member))
    record("停用成员立即失去访问(401)", r.status_code == 401, f"HTTP {r.status_code} {r.json()['message']}")
    r = c.post(f"{BASE}/chat/conversations/{conv2}/messages", json={"content": "测试"}, headers=auth(a_member))
    record("停用成员无法继续对话(401)", r.status_code == 401, f"HTTP {r.status_code}")
    r = c.patch(f"{BASE}/org/members/{m_mid}", json={"status": "active"}, headers=auth(a_admin))
    record("恢复成员(基线)", r.status_code == 200, f"HTTP {r.status_code}")
    r = c.get(f"{BASE}/kb", headers=auth(a_member))
    record("恢复后访问恢复(200)", r.status_code == 200, f"HTTP {r.status_code}")

    # ---- 5. 角色权限边界（viewer 不可写、editor 不可删、部门不参与库权限） ----
    viewer_inv = c.post(f"{BASE}/org/invitations", json={"email": f"sec.a.viewer.{RUN}@kbt.com"},
                        headers=auth(a_admin))
    a_viewer = c.post(f"{BASE}/auth/invitations/accept", json={
        "token": viewer_inv.json()["invite_token"], "password": "password123"}).json()["access_token"]
    v_uid = next(m["user_id"] for m in c.get(f"{BASE}/org/members", headers=auth(a_admin)).json()["items"]
                 if f"sec.a.viewer.{RUN}" in m["email"])
    c.post(f"{BASE}/kb/{kb_public}/members", json={"user_id": v_uid, "role": "viewer"}, headers=auth(a_admin))
    r = c.get(f"{BASE}/kb/{kb_public}/documents", headers=auth(a_viewer))
    record("viewer可读文档列表", r.status_code == 200, f"HTTP {r.status_code}")
    r = upload_doc(c, a_viewer, kb_public, public_md)
    record("viewer上传被拒(403)", r.status_code == 403, f"HTTP {r.status_code}")
    r = c.post(f"{BASE}/kb/{kb_public}/members", json={"user_id": v_uid, "role": "editor"}, headers=auth(a_viewer))
    record("viewer自行变更角色被拒(403)", r.status_code == 403, f"HTTP {r.status_code}")

    # 部门归属不影响库权限：把 viewer 加入部门后仍不能写
    dept = c.post(f"{BASE}/org/departments", json={"name": f"研发部-{RUN}"}, headers=auth(a_admin)).json()
    r = c.patch(f"{BASE}/org/members/{next(m['membership_id'] for m in c.get(f'{BASE}/org/members', headers=auth(a_admin)).json()['items'] if f'sec.a.viewer.{RUN}' in m['email'])}",
                json={"department_ids": [dept["id"]]}, headers=auth(a_admin))
    r2 = upload_doc(c, a_viewer, kb_public, public_md)
    record("加入部门后仍无库写权限(部门不参与库授权)", r2.status_code == 403,
           f"加入部门 HTTP {r.status_code}, 上传 HTTP {r2.status_code}")

    c.close()
    save_report("phase3_permission.json")


if __name__ == "__main__":
    main()
