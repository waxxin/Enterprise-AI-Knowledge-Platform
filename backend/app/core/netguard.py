"""SSRF 防护：出站 URL 校验。

规则：
1. 仅允许 http/https；
2. 禁止携带用户信息的 URL；
3. 解析域名到 IP 后，禁止私网/环回/链路本地/保留/组播地址；
4. 重定向逐跳校验（由调用方在每次跳转时再次调用 validate_outbound_url）；
5. 禁止常见内网主机名与云元数据地址。

仅测试环境可通过 SSRF_ALLOW_PRIVATE=true 放开（生产禁止）。
"""
from __future__ import annotations

import ipaddress
import socket
from urllib.parse import urlparse

from app.core.config import get_settings
from app.core.exceptions import ValidationError

_BLOCKED_HOSTNAMES = {
    "localhost",
    "localhost.localdomain",
    "metadata",
    "metadata.google.internal",
}
_BLOCKED_SUFFIXES = (".localhost", ".internal", ".local", ".in-addr.arpa")


def resolve_ips(host: str) -> list[str]:
    """解析域名到 IP 列表（独立函数便于测试替换）。"""
    try:
        infos = socket.getaddrinfo(host, None)
    except socket.gaierror as exc:
        raise ValidationError(f"域名解析失败: {host}") from exc
    return sorted({info[4][0] for info in infos})


def is_forbidden_ip(ip: str) -> bool:
    try:
        addr = ipaddress.ip_address(ip)
    except ValueError:
        return True
    return any(
        [
            addr.is_private,
            addr.is_loopback,
            addr.is_link_local,
            addr.is_multicast,
            addr.is_reserved,
            addr.is_unspecified,
        ]
    )


def validate_outbound_url(url: str) -> str:
    """校验外部请求地址，返回规范化 URL。非法地址抛出 ValidationError。"""
    settings = get_settings()
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https"):
        raise ValidationError("仅支持 http/https 协议")
    if parsed.username or parsed.password:
        raise ValidationError("URL 中禁止携带账号密码")
    if not parsed.hostname:
        raise ValidationError("URL 缺少主机名")

    host = parsed.hostname.lower()
    if host in _BLOCKED_HOSTNAMES or host.endswith(_BLOCKED_SUFFIXES):
        raise ValidationError("禁止访问内网/本机地址")

    if settings.SSRF_ALLOW_PRIVATE:
        return url

    # 直接使用 IP 时不做 DNS 查询
    try:
        ipaddress.ip_address(host)
        ips = [host]
    except ValueError:
        ips = resolve_ips(host)

    for ip in ips:
        if is_forbidden_ip(ip):
            raise ValidationError(f"目标地址 {ip} 属于私有/保留网段，已阻止")
    return url


def normalize_base_url(url: str) -> str:
    """规范化基础地址：校验并把路径去掉尾部斜杠。"""
    validate_outbound_url(url)
    return url.rstrip("/")
