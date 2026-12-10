"""Tests for the local dashboard API."""

from __future__ import annotations

import hashlib
import io
import json
import os
import sqlite3
import subprocess
import sys
import threading
from collections.abc import Iterator
from http.server import ThreadingHTTPServer
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlsplit
from urllib.request import Request, urlopen

import pytest
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec, utils

from blockchain import Block, Blockchain
from blockchain import server as blockchain_server
from blockchain.transactions import (
    normalize_transaction,
    signing_message,
    wallet_ownership_message,
)


@pytest.fixture
def api_server(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[str]:
    chain_file = tmp_path / "blockchain.json"
    monkeypatch.setattr(blockchain_server, "CHAIN_FILE", chain_file)
    monkeypatch.setattr(
        blockchain_server, "MEMPOOL_FILE", tmp_path / "blockchain.mempool.json"
    )
    monkeypatch.setattr(blockchain_server, "ACCOUNT_DB_FILE", tmp_path / "accounts.sqlite3")
    httpd: ThreadingHTTPServer = blockchain_server.BlockchainHTTPServer(
        ("127.0.0.1", 0), Blockchain()
    )
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{httpd.server_address[1]}"
    finally:
        httpd.shutdown()
        httpd.server_close()
        thread.join(timeout=2)


def register_user(
    api_server: str, email: str, password: str, role: str | None = None
) -> tuple[dict[str, object], str]:
    request_payload: dict[str, str] = {"email": email, "password": password}
    if role is not None:
        request_payload["role"] = role
    request = Request(
        f"{api_server}/api/auth/register",
        data=json.dumps(request_payload).encode(),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urlopen(request) as response:
        return json.load(response)["user"], response.headers["Set-Cookie"].split(";", 1)[0]


def register_admin(api_server: str, email: str = "admin@example.test") -> str:
    _, cookie = register_user(api_server, email, "correct horse battery")
    blockchain_server.promote_user_to_admin(email)
    return cookie


def request_json(
    api_server: str, path: str, method: str = "GET", cookie: str | None = None
) -> tuple[int, dict[str, object]]:
    headers = {"Cookie": cookie} if cookie is not None else {}
    request = Request(f"{api_server}{path}", headers=headers, method=method)
    try:
        with urlopen(request) as response:
            return response.status, json.load(response)
    except HTTPError as error:
        return error.code, json.load(error)


def request_json_payload(
    api_server: str,
    path: str,
    payload: dict[str, object],
    cookie: str | None = None,
) -> tuple[int, dict[str, object]]:
    headers = {"Content-Type": "application/json"}
    if cookie is not None:
        headers["Cookie"] = cookie
    request = Request(
        f"{api_server}{path}",
        data=json.dumps(payload).encode(),
        headers=headers,
        method="POST",
    )
    try:
        with urlopen(request) as response:
            return response.status, json.load(response)
    except HTTPError as error:
        return error.code, json.load(error)


def new_test_wallet() -> tuple[ec.EllipticCurvePrivateKey, str, str]:
    private_key = ec.generate_private_key(ec.SECP256R1())
    public_bytes = private_key.public_key().public_bytes(
        serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint
    )
    return private_key, public_bytes.hex(), hashlib.sha256(public_bytes).hexdigest()


def signed_wallet_proof(
    private_key: ec.EllipticCurvePrivateKey, user_id: int, address: str
) -> str:
    signature = private_key.sign(
        wallet_ownership_message(user_id, address).encode("utf-8"),
        ec.ECDSA(hashes.SHA256()),
    )
    r, s = utils.decode_dss_signature(signature)
    return r.to_bytes(32, "big").hex() + s.to_bytes(32, "big").hex()


def signed_wallet_transaction(
    private_key: ec.EllipticCurvePrivateKey,
    public_key: str,
    sender: str,
    receiver: str,
    operation: str,
    amount: int,
) -> dict[str, object]:
    transaction = normalize_transaction({
        "sender": sender,
        "receiver": receiver,
        "amount": amount,
        "currency": "EUR",
        "operation": operation,
    })
    signature = private_key.sign(
        signing_message(transaction, public_key).encode("utf-8"),
        ec.ECDSA(hashes.SHA256()),
    )
    r, s = utils.decode_dss_signature(signature)
    return {
        **transaction,
        "public_key": public_key,
        "signature": r.to_bytes(32, "big").hex() + s.to_bytes(32, "big").hex(),
    }


def signed_faucet_transaction() -> dict[str, object]:
    private_key = ec.generate_private_key(ec.SECP256R1())
    public_bytes = private_key.public_key().public_bytes(
        serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint
    )
    public_key = public_bytes.hex()
    address = hashlib.sha256(public_bytes).hexdigest()
    transaction = normalize_transaction({
        "sender": address,
        "receiver": address,
        "amount": 100,
        "currency": "EUR",
        "operation": "faucet",
    })
    signature = private_key.sign(
        signing_message(transaction, public_key).encode("utf-8"),
        ec.ECDSA(hashes.SHA256()),
    )
    r, s = utils.decode_dss_signature(signature)
    return {
        **transaction,
        "public_key": public_key,
        "signature": r.to_bytes(32, "big").hex() + s.to_bytes(32, "big").hex(),
    }


def test_homepage_dashboard_and_api_serve_live_chain(api_server: str) -> None:
    with urlopen(f"{api_server}/") as response:
        assert response.status == 200
        assert response.url.endswith("/explorer")
        explorer = response.read()
        assert b'id="explorer-block-count"' in explorer
        assert b"Mon portefeuille" not in explorer
        assert b"Mon historique" not in explorer
        assert b'id="send-form"' not in explorer
    with urlopen(f"{api_server}/index.html") as response:
        assert response.status == 200
        assert response.url.endswith("/explorer")
        assert b'id="explorer-block-count"' in response.read()
        assert b"data-theme=\"dark\"" in urlopen(f"{api_server}/home.css").read()
        assert b"strate-theme" in urlopen(f"{api_server}/home.js").read()

    admin_cookie = register_admin(api_server)
    legacy_request = Request(
        f"{api_server}/legacy-dashboard",
        headers={"Cookie": admin_cookie},
    )
    with urlopen(legacy_request) as response:
        assert response.status == 200
        dashboard = response.read()
        assert b"Carte des n\xc5\x93uds" in dashboard
        assert b"Coin Blockchain" not in dashboard
        assert b'class="home-link" href="/admin"' in dashboard
        assert b"Retour \xc3\xa0 l\xe2\x80\x99administration" in dashboard
        assert b'id="theme-toggle"' in dashboard
        assert b'value="payment">Paiement' in dashboard
        assert b'value="genesis">Cr\xc3\xa9ation du registre' in dashboard
        assert b'value="refund">Remboursement' in dashboard
        assert b'value="deposit">D\xc3\xa9p\xc3\xb4t' in dashboard
        assert b'value="withdrawal">Retrait' in dashboard
        assert b'id="personal-space"' not in dashboard
        assert b'id="account-dialog"' not in dashboard
        assert b'id="transaction-form"' not in dashboard
        assert b'id="wallet-backup-dialog"' not in dashboard
        assert b"Historique des op\xc3\xa9rations" in dashboard
        assert b"Depuis le genesis" not in dashboard
        assert b'id="graph-stage-frame"' in dashboard
        assert b'id="geo-map"' in dashboard
        assert b'id="map-locate"' in dashboard
        assert b'id="map-consent-checkbox"' in dashboard
        assert b"aucune donn\xc3\xa9e de la blockchain" in dashboard.lower()
        assert b"block-node" not in dashboard
        assert b'href="/legacy-dashboard?view=graph"' in dashboard
        assert b'new URLSearchParams(location.search).get("view") === "graph"' in dashboard
        assert b'location.pathname === "/map"' in dashboard
        assert b"oscillo-caption" not in dashboard
        assert b"link-proof-copy" not in dashboard
        assert b"integrity-summary" not in dashboard

    embedded_request = Request(
        f"{api_server}/legacy-dashboard?embed=1",
        headers={"Cookie": admin_cookie},
    )
    with urlopen(embedded_request) as response:
        assert response.status == 200
        assert b'dataset.adminEmbed = "true"' in response.read()

    map_request = Request(
        f"{api_server}/map",
        headers={"Cookie": admin_cookie},
    )
    with urlopen(map_request) as response:
        assert response.status == 200
        assert response.read() == dashboard

    graph_request = Request(
        f"{api_server}/legacy-dashboard?view=graph",
        headers={"Cookie": admin_cookie},
    )
    with urlopen(graph_request) as response:
        assert response.status == 200
        assert response.read() == dashboard
    old_graph_request = Request(
        f"{api_server}/dashboard?view=graph",
        headers={"Cookie": admin_cookie},
    )
    with urlopen(old_graph_request) as response:
        assert response.status == 200
        assert response.read() == dashboard

    for path in ("/home.css", "/home.js", "/styles.css", "/app.js"):
        with urlopen(f"{api_server}{path}") as response:
            assert response.status == 200
            content = response.read()
            assert content
            if path == "/styles.css":
                assert b'data-graph-view="true"' in content
                assert b".geo-map-tile" in content
                assert b"background-size: 24px 24px" not in content
            if path == "/app.js":
                assert b"strate-theme" in content
                assert b"function countUp" in content
                assert b"Cr\xc3\xa9ation du registre et initialisation" in content
                assert b'geoMapMarkers.addEventListener("click"' in content
                assert b"navigator.geolocation.getCurrentPosition" in content
                assert b"https://tile.openstreetmap.org" in content
                assert b'tile.referrerPolicy = "strict-origin-when-cross-origin"' in content
                assert b'no-referrer' not in content
                assert b"function renderNetworkMap" in content

    with urlopen(f"{api_server}/api/state") as response:
        state = json.load(response)

    assert state["valid"] is True
    assert len(state["chain"]) == 1
    assert state["chain"][0]["data"]["type"] == "genesis"
    assert state["mempool"] == []
    assert state["pending_count"] == 0

    status, nodes = request_json(api_server, "/api/nodes")
    assert status == 401
    assert "nodes" not in nodes


def test_interface_pages_and_legacy_routes_follow_session_roles(api_server: str) -> None:
    for path, destination in (
        ("/user", "/user"),
        ("/user.html", "/user"),
        ("/admin", "/admin"),
        ("/admin.html", "/admin"),
        ("/admin/blockchain", "/admin/blockchain"),
        ("/admin/transactions", "/admin/transactions"),
        ("/admin/mempool", "/admin/mempool"),
        ("/admin/validation", "/admin/validation"),
        ("/admin/nodes", "/admin/nodes"),
        ("/admin/users", "/admin/users"),
    ):
        with urlopen(f"{api_server}{path}") as response:
            redirect = urlsplit(response.url)
            assert redirect.path == "/explorer"
            assert parse_qs(redirect.query) == {
                "login": ["1"],
                "next": [destination],
            }

    _, user_cookie = register_user(
        api_server, "interface-user@example.test", "correct horse battery"
    )
    _, admin_cookie = register_user(
        api_server, "interface-admin@example.test", "correct horse battery"
    )
    blockchain_server.promote_user_to_admin("interface-admin@example.test")

    explorer_page = Request(f"{api_server}/explorer", headers={"Cookie": user_cookie})
    with urlopen(explorer_page) as response:
        explorer_content = response.read()
        assert b"interface-user@example.test" not in explorer_content
        assert explorer_content.index(b"/auth-navigation.js") < explorer_content.index(
            b"/auth.js"
        )
    with urlopen(f"{api_server}/auth.js") as response:
        auth_script = response.read()
        assert b"user.email" not in auth_script
        assert b"Connexion" in auth_script

    user_page = Request(f"{api_server}/user", headers={"Cookie": user_cookie})
    with urlopen(user_page) as response:
        assert response.status == 200
        user_content = response.read()
        assert b'id="send-form"' in user_content
        assert b"Recevoir des fonds" in user_content
        assert b'id="user-wallet-address"' in user_content
        assert b'id="copy-wallet"' in user_content
        assert b"Mon historique" in user_content
    user_html_page = Request(f"{api_server}/user.html", headers={"Cookie": user_cookie})
    with urlopen(user_html_page) as response:
        assert response.status == 200
        assert b'id="wallet-backup-dialog"' in response.read()

    admin_page = Request(f"{api_server}/admin", headers={"Cookie": admin_cookie})
    with urlopen(admin_page) as response:
        assert response.status == 200
        admin_content = response.read()
        assert b'data-admin-page="dashboard"' in admin_content
        assert b'id="admin-block-rows"' in admin_content
        assert b'id="admin-transaction-rows"' in admin_content
        assert b'href="/admin/blockchain"' in admin_content
        assert b'href="/admin/nodes"' in admin_content
    admin_html_page = Request(f"{api_server}/admin.html", headers={"Cookie": admin_cookie})
    with urlopen(admin_html_page) as response:
        assert response.status == 200
        assert b'data-admin-page="dashboard"' in response.read()

    admin_pages = (
        ("/admin", "dashboard", "/admin.js"),
        ("/admin/blockchain", "blockchain", "/admin-blockchain.js"),
        ("/admin/transactions", "transactions", "/admin-transactions.js"),
        ("/admin/mempool", "mempool", "/admin-mempool.js"),
        ("/admin/validation", "validation", "/admin-validation.js"),
        ("/admin/nodes", "nodes", "/admin-nodes.js"),
        ("/admin/users", "users", "/admin-users.js"),
    )
    for path, page_name, page_script in admin_pages:
        page = Request(f"{api_server}{path}", headers={"Cookie": admin_cookie})
        with urlopen(page) as response:
            assert response.status == 200
            content = response.read()
            assert f'data-admin-page="{page_name}"'.encode() in content
            assert page_script.encode() in content
            assert b"/admin-shell.js" in content
            assert b"/admin-common.js" in content
            if page_name == "nodes":
                assert b'id="admin-network-frame"' in content
                assert b'src="/legacy-dashboard?embed=1"' in content

    for path in (
        "/auth-navigation.js",
        "/auth.js",
        "/user.js",
        "/admin-shell.js",
        "/admin-common.js",
        "/admin.js",
        "/admin-blockchain.js",
        "/admin-transactions.js",
        "/admin-mempool.js",
        "/admin-validation.js",
        "/admin-nodes.js",
        "/admin-users.js",
    ):
        with urlopen(f"{api_server}{path}") as response:
            assert response.status == 200
            assert response.read()

    protected_admin_paths = (
        "/admin",
        "/admin.html",
        *(route for route, _, _ in admin_pages[1:]),
        "/legacy-dashboard",
    )
    for path in protected_admin_paths:
        request = Request(f"{api_server}{path}", headers={"Cookie": user_cookie})
        with pytest.raises(HTTPError) as error:
            urlopen(request)
        assert error.value.code == 403

    with urlopen(f"{api_server}/admin-shell.js") as response:
        shell_script = response.read()
    for path, _, _ in admin_pages:
        assert path.encode() in shell_script

    for path in ("/admin/roles", "/admin/simulations", "/admin/logs", "/admin/settings"):
        with pytest.raises(HTTPError) as error:
            urlopen(Request(f"{api_server}{path}", headers={"Cookie": admin_cookie}))
        assert error.value.code == 404

    for path in ("/dashboard", "/dashboard.html"):
        with urlopen(f"{api_server}{path}") as response:
            assert response.url.endswith("/explorer")
        with urlopen(Request(f"{api_server}{path}", headers={"Cookie": user_cookie})) as response:
            assert response.url.endswith("/user")
        with urlopen(Request(f"{api_server}{path}", headers={"Cookie": admin_cookie})) as response:
            assert response.url.endswith("/admin")


def test_nodes_api_is_admin_only(api_server: str) -> None:
    status, anonymous = request_json(api_server, "/api/nodes")
    assert status == 401
    assert "nodes" not in anonymous

    _, user_cookie = register_user(
        api_server, "network-user@example.test", "correct horse battery"
    )
    status, user_result = request_json(
        api_server, "/api/nodes", cookie=user_cookie
    )
    assert status == 403
    assert "nodes" not in user_result

    admin_cookie = register_admin(api_server)
    status, admin_result = request_json(
        api_server, "/api/nodes", cookie=admin_cookie
    )
    assert status == 200
    assert {"local_id", "nodes", "links"}.issubset(admin_result)
    assert {"id", "address", "host", "port"}.issubset(
        admin_result["nodes"][0]
    )


def test_nodes_api_includes_live_peer_and_connection(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    peer_state = {
        "chain": [{"hash": "a" * 64}],
        "valid": True,
        "difficulty": 2,
        "pending_count": 1,
    }

    def fake_urlopen(url: str, timeout: float) -> io.BytesIO:
        assert url == "http://127.0.0.1:8081/api/state"
        assert timeout == 1.0
        return io.BytesIO(json.dumps(peer_state).encode())

    monkeypatch.setattr(
        blockchain_server,
        "urlopen",
        fake_urlopen,
    )
    monkeypatch.setattr(blockchain_server, "CHAIN_FILE", tmp_path / "chain.json")
    monkeypatch.setattr(
        blockchain_server, "MEMPOOL_FILE", tmp_path / "chain.mempool.json"
    )
    monkeypatch.setattr(
        blockchain_server, "ACCOUNT_DB_FILE", tmp_path / "accounts.sqlite3"
    )
    httpd = blockchain_server.BlockchainHTTPServer(
        ("127.0.0.1", 0), Blockchain()
    )
    httpd.peer_urls = ["http://127.0.0.1:8081"]
    httpd.peer_token = "test-token"
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    try:
        api_server = f"http://127.0.0.1:{httpd.server_port}"
        admin_cookie = register_admin(api_server)
        request = Request(
            f"{api_server}/api/nodes",
            headers={"Cookie": admin_cookie},
        )
        with urlopen(request) as response:
            nodes = json.load(response)
    finally:
        httpd.shutdown()
        httpd.server_close()
        thread.join(timeout=2)

    assert nodes["p2p_enabled"] is True
    assert nodes["configured_peer_count"] == 1
    assert len(nodes["nodes"]) == 2
    peer = nodes["nodes"][1]
    assert peer["status"] == "online"
    assert peer["address"] == "127.0.0.1:8081"
    assert peer["valid"] is True
    assert peer["block_count"] == 1
    assert peer["tip_hash"] == "a" * 64
    assert peer["pending_count"] == 1
    assert nodes["links"] == [{
        "source": nodes["local_id"],
        "target": "http://127.0.0.1:8081",
        "status": "online",
    }]


def test_homepage_file_is_removed_and_routes_redirect_to_explorer(api_server: str) -> None:
    assert not (blockchain_server.PROJECT_ROOT / "index.html").exists()
    for path in ("/", "/index.html"):
        with urlopen(f"{api_server}{path}") as response:
            assert response.status == 200
            assert response.url.endswith("/explorer")
            assert b'id="explorer-block-count"' in response.read()


def test_transactions_are_batched_into_one_block_when_mined(api_server: str) -> None:
    private_key, public_key, sender = new_test_wallet()
    _, _, first_receiver = new_test_wallet()
    _, _, second_receiver = new_test_wallet()
    transactions = [
        signed_wallet_transaction(
            private_key, public_key, sender, sender, "faucet", 100
        ),
        signed_wallet_transaction(
            private_key, public_key, sender, first_receiver, "payment", 12
        ),
        signed_wallet_transaction(
            private_key, public_key, sender, second_receiver, "transfer", 8
        ),
    ]
    for index, transaction in enumerate(transactions, start=1):
        request = Request(
            f"{api_server}/api/transactions",
            data=json.dumps(transaction).encode(),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urlopen(request) as response:
            result = json.load(response)
            assert response.status == 202
            assert result["pending_count"] == index

    with urlopen(f"{api_server}/api/state") as response:
        state = json.load(response)
    assert len(state["chain"]) == 1
    assert len(state["mempool"]) == 3

    admin_cookie = register_admin(api_server)
    request = Request(
        f"{api_server}/api/mine", headers={"Cookie": admin_cookie}, method="POST"
    )
    with urlopen(request) as response:
        result = json.load(response)
        assert response.status == 201
        assert result["transactions_mined"] == 3

    with urlopen(f"{api_server}/api/state") as response:
        state = json.load(response)

    assert state["valid"] is True
    assert len(state["chain"]) == 2
    assert state["mempool"] == []
    assert state["chain"][1]["previous_hash"] == state["chain"][0]["hash"]
    assert state["chain"][1]["data"]["type"] == "transaction_batch"
    assert [tx["operation"] for tx in state["chain"][1]["data"]["transactions"]] == [
        "faucet",
        "payment",
        "transfer",
    ]
    assert all(
        len(tx["sender"]) == 64 and len(tx["receiver"]) == 64
        for tx in state["chain"][1]["data"]["transactions"]
    )
    assert all(
        "private_key" not in tx and "private_jwk" not in tx
        for tx in state["chain"][1]["data"]["transactions"]
    )
    assert blockchain_server.load_blockchain().is_valid()


def test_peer_block_revalidates_conflicting_pending_transactions(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(blockchain_server, "CHAIN_FILE", tmp_path / "chain.json")
    monkeypatch.setattr(blockchain_server, "MEMPOOL_FILE", tmp_path / "mempool.json")
    monkeypatch.setattr(
        blockchain_server, "ACCOUNT_DB_FILE", tmp_path / "accounts.sqlite3"
    )
    private_key, public_key, sender = new_test_wallet()
    _, _, pending_receiver = new_test_wallet()
    _, _, block_receiver = new_test_wallet()
    _, _, next_receiver = new_test_wallet()
    faucet = signed_wallet_transaction(
        private_key, public_key, sender, sender, "faucet", 100
    )
    chain = Blockchain()
    chain.add_block({"type": "transaction_batch", "transactions": [faucet]})
    httpd = blockchain_server.BlockchainHTTPServer(("127.0.0.1", 0), chain)
    httpd.peer_token = "test-peer-token"
    httpd.peer_ips.add("127.0.0.1")
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    try:
        base_url = f"http://127.0.0.1:{httpd.server_address[1]}"

        def submit_peer_block(block: Block) -> int:
            request = Request(
                f"{base_url}/api/peer/block",
                data=json.dumps({"block": block.to_dict()}).encode(),
                headers={
                    "Content-Type": "application/json",
                    "X-Blockchain-Token": "test-peer-token",
                },
                method="POST",
            )
            try:
                with urlopen(request) as response:
                    return response.status
            except HTTPError as error:
                return error.code

        invalid_signature = signed_wallet_transaction(
            private_key, public_key, sender, block_receiver, "transfer", 5
        )
        invalid_signature["signature"] = "0" * 128
        invalid_chain = Blockchain.from_dict(chain.to_dict())
        invalid_block = invalid_chain.add_block({
            "type": "transaction_batch",
            "transactions": [invalid_signature],
        })
        assert submit_peer_block(invalid_block) == 409
        assert len(httpd.chain) == 2

        overdraw = signed_wallet_transaction(
            private_key, public_key, sender, block_receiver, "transfer", 101
        )
        overdraw_chain = Blockchain.from_dict(chain.to_dict())
        overdraw_block = overdraw_chain.add_block({
            "type": "transaction_batch",
            "transactions": [overdraw],
        })
        assert submit_peer_block(overdraw_block) == 409
        assert len(httpd.chain) == 2

        pending = signed_wallet_transaction(
            private_key, public_key, sender, pending_receiver, "transfer", 75
        )
        status, _ = request_json_payload(base_url, "/api/transactions", pending)
        assert status == 202

        competing = signed_wallet_transaction(
            private_key, public_key, sender, block_receiver, "transfer", 80
        )
        peer_chain = Blockchain.from_dict(chain.to_dict())
        incoming_block = peer_chain.add_block({
            "type": "transaction_batch",
            "transactions": [competing],
        })
        assert submit_peer_block(incoming_block) == 201

        status, state = request_json(base_url, "/api/state")
        assert status == 200
        assert state["pending_count"] == 0
        assert state["valid"] is True

        next_transaction = signed_wallet_transaction(
            private_key, public_key, sender, next_receiver, "transfer", 10
        )
        status, result = request_json_payload(
            base_url, "/api/transactions", next_transaction
        )
        assert status == 202
        assert result["pending_count"] == 1
    finally:
        httpd.shutdown()
        httpd.server_close()
        thread.join(timeout=2)


def test_mining_an_empty_mempool_is_rejected(api_server: str) -> None:
    admin_cookie = register_admin(api_server)
    status, _ = request_json(api_server, "/api/mine", "POST", admin_cookie)
    assert status == 409


def test_transaction_updates_and_persists_chain(api_server: str) -> None:
    transaction = signed_faucet_transaction()
    request = Request(
        f"{api_server}/api/transactions",
        data=json.dumps(transaction).encode(),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urlopen(request) as response:
        result = json.load(response)
        assert response.status == 202
        assert result["pending_count"] == 1

    with urlopen(f"{api_server}/api/state") as response:
        state = json.load(response)

    assert len(state["chain"]) == 1
    assert len(state["mempool"]) == 1
    assert result["transaction"]["sender"] == transaction["sender"]

    admin_cookie = register_admin(api_server)
    with urlopen(Request(
        f"{api_server}/api/mine",
        headers={"Cookie": admin_cookie},
        method="POST",
    )) as response:
        mined = json.load(response)

    assert (
        mined["block"]["data"]["transactions"][0]["sender"]
        == transaction["sender"]
    )
    with urlopen(f"{api_server}/api/state") as response:
        state = json.load(response)
    assert state["valid"] is True
    assert len(state["chain"]) == 2
    assert blockchain_server.load_blockchain().is_valid()


def test_accounts_migrate_without_losing_users_wallets_or_sessions(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    database = tmp_path / "legacy-accounts.sqlite3"
    with sqlite3.connect(database) as db:
        db.execute(
            "CREATE TABLE users (id INTEGER PRIMARY KEY, email TEXT NOT NULL "
            "UNIQUE COLLATE NOCASE, password_hash BLOB NOT NULL, "
            "password_salt BLOB NOT NULL, wallet_address TEXT UNIQUE, "
            "created_at INTEGER NOT NULL)"
        )
        db.execute(
            "CREATE TABLE sessions (token_hash TEXT PRIMARY KEY, user_id INTEGER "
            "NOT NULL REFERENCES users(id) ON DELETE CASCADE, expires_at INTEGER NOT NULL)"
        )
        db.execute(
            "INSERT INTO users VALUES(1, ?, ?, ?, ?, ?)",
            ("existing@example.test", b"hash", b"salt", "a" * 64, 123),
        )
        db.execute("INSERT INTO sessions VALUES(?, ?, ?)", ("token-hash", 1, 456))
    monkeypatch.setattr(blockchain_server, "ACCOUNT_DB_FILE", database)

    blockchain_server.initialize_account_db()
    blockchain_server.initialize_account_db()

    with sqlite3.connect(database) as db:
        user = db.execute(
            "SELECT id, email, password_hash, password_salt, wallet_address, "
            "created_at, role, wallet_verified FROM users"
        ).fetchone()
        sessions = db.execute("SELECT token_hash, user_id, expires_at FROM sessions").fetchall()
    assert user == (
        1, "existing@example.test", b"hash", b"salt", "a" * 64, 123, "user", 0
    )
    assert sessions == [("token-hash", 1, 456)]


def test_authentication_roles_admin_access_and_sensitive_response_fields(
    api_server: str,
) -> None:
    status, anonymous_result = request_json(api_server, "/api/admin/users")
    assert status == 401
    assert "users" not in anonymous_result

    user, user_cookie = register_user(
        api_server, "user@example.test", "correct horse battery", role="admin"
    )
    assert user["role"] == "user"
    assert user["email"] == "user@example.test"

    status, user_result = request_json(
        api_server, "/api/admin/users", cookie=user_cookie
    )
    assert status == 403
    assert "users" not in user_result

    status, me_result = request_json(api_server, "/api/auth/me", cookie=user_cookie)
    assert status == 200
    assert me_result["user"]["role"] == "user"

    login_request = Request(
        f"{api_server}/api/auth/login",
        data=json.dumps({
            "email": "user@example.test",
            "password": "correct horse battery",
            "role": "admin",
        }).encode(),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urlopen(login_request) as response:
        login_result = json.load(response)
        login_cookie = response.headers["Set-Cookie"].split(";", 1)[0]
    assert login_result["user"]["role"] == "user"

    status, role_change_result = request_json(
        api_server, "/api/admin/users/1/role", "POST", login_cookie
    )
    assert status == 404
    assert "role" not in role_change_result

    admin_cookie = register_admin(api_server)
    status, admin_result = request_json(
        api_server, "/api/admin/users", cookie=admin_cookie
    )
    assert status == 200
    assert admin_result["users"][-1]["role"] == "admin"

    sensitive_fields = {
        "password",
        "password_hash",
        "password_salt",
        "session",
        "session_token",
        "token",
        "token_hash",
        "private_key",
        "private_jwk",
    }
    for payload in (user, login_result["user"], me_result["user"], *admin_result["users"]):
        assert sensitive_fields.isdisjoint(payload)


def test_only_admin_can_mine(api_server: str) -> None:
    status, _ = request_json(api_server, "/api/mine", "POST")
    assert status == 401

    _, user_cookie = register_user(
        api_server, "miner-user@example.test", "correct horse battery"
    )
    status, _ = request_json(api_server, "/api/mine", "POST", user_cookie)
    assert status == 403

    transaction_request = Request(
        f"{api_server}/api/transactions",
        data=json.dumps(signed_faucet_transaction()).encode(),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urlopen(transaction_request) as response:
        assert response.status == 202

    admin_cookie = register_admin(api_server)
    status, result = request_json(api_server, "/api/mine", "POST", admin_cookie)
    assert status == 201
    assert result["transactions_mined"] == 1


def test_last_administrator_cannot_be_demoted(api_server: str) -> None:
    register_admin(api_server)
    with pytest.raises(ValueError, match="dernier administrateur"):
        blockchain_server.set_user_role("admin@example.test", "user")


def test_terminal_command_promotes_an_existing_account(tmp_path: Path) -> None:
    database = tmp_path / "accounts.sqlite3"
    with sqlite3.connect(database) as db:
        db.execute(
            "CREATE TABLE users (id INTEGER PRIMARY KEY, email TEXT NOT NULL "
            "UNIQUE COLLATE NOCASE, password_hash BLOB NOT NULL, "
            "password_salt BLOB NOT NULL, wallet_address TEXT UNIQUE, "
            "created_at INTEGER NOT NULL)"
        )
        db.execute(
            "INSERT INTO users VALUES(1, ?, ?, ?, NULL, ?)",
            ("existing@example.test", b"hash", b"salt", 123),
        )

    environment = os.environ.copy()
    environment["BLOCKCHAIN_ACCOUNT_DB"] = str(database)
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "blockchain.server",
            "promote-admin",
            "existing@example.test",
        ],
        capture_output=True,
        check=False,
        cwd=blockchain_server.PROJECT_ROOT,
        env=environment,
        text=True,
    )

    assert result.returncode == 0
    assert "promu administrateur" in result.stdout
    with sqlite3.connect(database) as db:
        assert db.execute("SELECT role FROM users WHERE id=1").fetchone() == ("admin",)

def test_unknown_transaction_operation_is_rejected(api_server: str) -> None:
    request = Request(
        f"{api_server}/api/transactions",
        data=json.dumps(
            {
                "sender": "Alice",
                "receiver": "Bob",
                "amount": 12.5,
                "operation": "unknown",
            }
        ).encode(),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with pytest.raises(HTTPError) as error:
        urlopen(request)

    assert error.value.code == 400
    with urlopen(f"{api_server}/api/state") as response:
        state = json.load(response)
    assert len(state["chain"]) == 1
    assert state["mempool"] == []


def test_legacy_chain_migrates_difficulty_without_rewriting_saved_blocks(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    chain_file = tmp_path / "blockchain.json"
    original = Blockchain()
    original.add_transaction("Alice", "Bob", 1.0)
    original.add_transaction("Bob", "Chloe", 2.0)
    saved_blocks = [block.to_dict() for block in original.chain]
    legacy_data = original.to_dict()
    legacy_data.pop("difficulty")
    legacy_data.pop("difficulty_schedule")
    chain_file.write_text(json.dumps(legacy_data), encoding="utf-8")
    monkeypatch.setattr(blockchain_server, "CHAIN_FILE", chain_file)

    loaded = blockchain_server.load_blockchain()

    assert [block.to_dict() for block in loaded.chain] == saved_blocks
    assert [block.nonce for block in loaded.chain] == [0, 0, 0]
    assert loaded.difficulty == 2
    assert loaded.difficulty_schedule == [(1, 0), (3, 2)]
    assert loaded.is_valid()

    next_block = loaded.add_block({
        "type": "transaction_batch",
        "transactions": [
            {"sender": "Chloe", "receiver": "David", "amount": 3.0},
            {"sender": "David", "receiver": "Eva", "amount": 4.0},
            {"sender": "Eva", "receiver": "Frank", "amount": 5.0},
        ],
    })
    assert next_block.hash.startswith("0000")
    assert loaded.is_valid()
    blockchain_server.save_blockchain(loaded)

    restored = blockchain_server.load_blockchain()
    assert [block.to_dict() for block in restored.chain] == [
        *saved_blocks,
        next_block.to_dict(),
    ]


def test_invalid_transaction_is_rejected_without_changing_chain(api_server: str) -> None:
    request = Request(
        f"{api_server}/api/transactions",
        data=json.dumps(
            {"sender": "Alice", "receiver": "Bob", "amount": -1, "currency": "EUR"}
        ).encode(),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with pytest.raises(HTTPError) as error:
        urlopen(request)

    assert error.value.code == 400
    with urlopen(f"{api_server}/api/state") as response:
        state = json.load(response)
    assert len(state["chain"]) == 1


def test_transaction_admission_verifies_signatures_and_pending_balances(
    api_server: str,
) -> None:
    private_key, public_key, sender = new_test_wallet()
    _, _, receiver = new_test_wallet()
    unsigned_transfer = {
        "operation": "transfer",
        "sender": sender,
        "receiver": receiver,
        "amount": "1.00",
        "currency": "EUR",
    }
    status, _ = request_json_payload(
        api_server, "/api/transactions", unsigned_transfer
    )
    assert status == 400

    faucet = signed_wallet_transaction(
        private_key, public_key, sender, sender, "faucet", 100
    )
    invalid_signature = {**faucet, "signature": "0" * 128}
    status, _ = request_json_payload(
        api_server, "/api/transactions", invalid_signature
    )
    assert status == 400

    status, result = request_json_payload(api_server, "/api/transactions", faucet)
    assert status == 202
    assert result["pending_count"] == 1

    first_spend = signed_wallet_transaction(
        private_key, public_key, sender, receiver, "transfer", 70
    )
    status, result = request_json_payload(
        api_server, "/api/transactions", first_spend
    )
    assert status == 202
    assert result["pending_count"] == 2

    status, _ = request_json_payload(api_server, "/api/transactions", first_spend)
    assert status == 409
    second_spend = signed_wallet_transaction(
        private_key, public_key, sender, receiver, "transfer", 40
    )
    status, _ = request_json_payload(
        api_server, "/api/transactions", second_spend
    )
    assert status == 400

    status, state = request_json(api_server, "/api/state")
    assert status == 200
    assert state["pending_count"] == 2
    assert len(state["chain"]) == 1


def test_public_explorer_lists_searches_and_opens_blocks_and_transactions(
    api_server: str,
) -> None:
    transaction = signed_faucet_transaction()
    request = Request(
        f"{api_server}/api/transactions",
        data=json.dumps(transaction).encode(),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urlopen(request) as response:
        assert response.status == 202

    admin_cookie = register_admin(api_server)
    with urlopen(Request(
        f"{api_server}/api/mine",
        headers={"Cookie": admin_cookie},
        method="POST",
    )) as response:
        assert response.status == 201

    status, summary = request_json(api_server, "/api/explorer/summary")
    assert status == 200
    assert summary["block_count"] == 2
    assert summary["transaction_count"] == 1
    assert summary["latest_block"]["index"] == 1
    assert summary["valid"] is True

    status, nodes = request_json(api_server, "/api/explorer/nodes")
    assert status == 200
    assert len(nodes["nodes"]) == 1
    assert set(nodes) == {"nodes"}
    assert set(nodes["nodes"][0]) == {
        "name", "status", "block_count", "valid"
    }
    assert not any(character.isdigit() for character in nodes["nodes"][0]["name"])
    assert nodes["nodes"][0]["status"] == "online"
    assert nodes["nodes"][0]["valid"] is True

    status, latest_page = request_json(api_server, "/api/explorer/blocks?limit=1")
    assert status == 200
    assert [block["index"] for block in latest_page["blocks"]] == [1]
    assert isinstance(latest_page["blocks"][0]["difficulty"], int)
    assert latest_page["next_before"] == 1
    status, earlier_page = request_json(
        api_server, f"/api/explorer/blocks?limit=1&before={latest_page['next_before']}"
    )
    assert status == 200
    assert [block["index"] for block in earlier_page["blocks"]] == [0]
    assert earlier_page["next_before"] is None

    status, block_details = request_json(api_server, "/api/explorer/blocks/1")
    assert status == 200
    block = block_details["block"]
    assert block["hash_valid"] is True
    assert block["previous_link_valid"] is True
    assert block["proof_of_work_valid"] is True
    assert block["previous_hash"] == summary["latest_block"]["previous_hash"]
    status, block_by_hash = request_json(
        api_server, f"/api/explorer/blocks/{block['hash']}"
    )
    assert status == 200
    assert block_by_hash["block"]["index"] == 1
    status, search_by_height = request_json(
        api_server, "/api/explorer/search?q=1"
    )
    assert status == 200
    assert search_by_height["matches"][0]["kind"] == "block"
    status, invalid_page = request_json(api_server, "/api/explorer/blocks?limit=0")
    assert status == 400
    assert "error" in invalid_page
    status, missing_block = request_json(api_server, "/api/explorer/blocks/999")
    assert status == 404
    assert "error" in missing_block

    status, transaction_page = request_json(api_server, "/api/explorer/transactions")
    assert status == 200
    record = transaction_page["transactions"][0]
    assert record["transaction"]["sender"] == transaction["sender"]
    assert record["transaction"]["receiver"] == transaction["receiver"]
    assert record["transaction"]["signature"] == transaction["signature"]

    status, search_by_hash = request_json(
        api_server, f"/api/explorer/search?q={block['hash']}"
    )
    assert status == 200
    assert search_by_hash["matches"][0]["kind"] == "block"
    status, search_by_txid = request_json(
        api_server, f"/api/explorer/search?q={record['txid']}"
    )
    assert status == 200
    assert search_by_txid["matches"][0]["kind"] == "transaction"
    status, transaction_details = request_json(
        api_server, f"/api/explorer/transactions/{record['txid']}"
    )
    assert status == 200
    assert transaction_details["transaction"]["txid"] == record["txid"]

    with urlopen(f"{api_server}/explorer") as response:
        assert response.status == 200
        assert b"Explorateur public" in response.read()
    with urlopen(f"{api_server}/explorer/blocks/1") as response:
        assert response.status == 200
        assert b"explorer.js" in response.read()


def test_public_state_and_remote_node_state_redact_unknown_fields(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr(blockchain_server, "CHAIN_FILE", tmp_path / "chain.json")
    monkeypatch.setattr(
        blockchain_server, "MEMPOOL_FILE", tmp_path / "chain.mempool.json"
    )
    monkeypatch.setattr(
        blockchain_server, "ACCOUNT_DB_FILE", tmp_path / "accounts.sqlite3"
    )
    secret_values = (
        "not-for-api-password",
        "not-for-api-private-key",
        "not-for-api-session-token",
        "not-for-api-password-hash",
    )
    address = "a" * 64
    chain = Blockchain()
    genesis = chain.chain[0]
    genesis.data = {
        "type": "transaction",
        "operation": "payment",
        "sender": address,
        "receiver": address,
        "amount": "1.00",
        "currency": "EUR",
        "password": secret_values[0],
        "private_key": secret_values[1],
        "session_token": secret_values[2],
        "password_hash": secret_values[3],
        "unrecognized_internal_field": "internal-value",
    }
    genesis.hash = genesis.compute_hash()
    httpd = blockchain_server.BlockchainHTTPServer(("127.0.0.1", 0), chain)
    httpd.mempool = [{
        **signed_faucet_transaction(),
        "password": secret_values[0],
        "session_token": secret_values[2],
    }]
    peer_token = "shared-peer-token"
    httpd.peer_token = peer_token
    httpd.peer_ips.add("127.0.0.1")
    remote_transaction = signed_faucet_transaction()
    remote_state = {
        "chain": [{
            "index": 0,
            "timestamp": 1,
            "data": {
                "type": "node_created",
                "port": 8081,
                "name": "Nœud B",
                "node_id": "http://private-host:8081",
                "host": "private-host",
                "created_at": 1,
                "session_token": secret_values[2],
            },
            "previous_hash": "0" * 64,
            "hash": "b" * 64,
            "nonce": 0,
        }],
        "valid": True,
        "difficulty": 2,
        "difficulty_schedule": [{"from_height": 1, "difficulty": 2}],
        "total_work": 1,
        "mempool": [{
            **remote_transaction,
            "password": secret_values[0],
            "private_key": secret_values[1],
        }],
        "session_token": secret_values[2],
    }

    def fake_urlopen(url: str, timeout: float) -> io.BytesIO:
        assert url == "http://peer.example:8081/api/state"
        assert timeout in {1.0, 3.0}
        return io.BytesIO(json.dumps(remote_state).encode())

    monkeypatch.setattr(
        blockchain_server,
        "urlopen",
        fake_urlopen,
    )
    httpd.peer_urls = ["http://peer.example:8081"]
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    try:
        with urlopen(f"http://127.0.0.1:{httpd.server_port}/api/state") as response:
            local = json.load(response)
        local_data = local["chain"][0]["data"]
        assert local_data == {
            "type": "transaction",
            "operation": "payment",
            "sender": address,
            "receiver": address,
            "amount": "1.00",
            "currency": "EUR",
        }
        assert local["chain"][0]["payload_redacted"] is True

        peer_request = Request(
            f"http://127.0.0.1:{httpd.server_port}/api/state",
            headers={"X-Blockchain-Token": httpd.peer_token},
        )
        with urlopen(peer_request) as response:
            peer_state = json.load(response)
        assert peer_state["chain"][0]["data"]["session_token"] == secret_values[2]
        assert peer_token not in json.dumps(peer_state)

        with urlopen(
            f"http://127.0.0.1:{httpd.server_port}/api/node-state"
            f"?node_id={httpd.peer_urls[0]}"
        ) as response:
            remote = json.load(response)
        remote_data = remote["chain"][0]["data"]
        assert remote_data["type"] == "node_created"
        assert "node_id" not in remote_data
        assert "host" not in remote_data
        assert remote["mempool"][0]["sender"] == remote_transaction["sender"]
        explorer_payloads = []
        for path in (
            "/api/explorer/summary",
            "/api/explorer/blocks",
            "/api/explorer/blocks/0",
            "/api/explorer/transactions",
            "/api/explorer/nodes",
        ):
            with urlopen(f"http://127.0.0.1:{httpd.server_port}{path}") as response:
                explorer_payloads.append(json.load(response))
        public_nodes = explorer_payloads[4]
        assert set(public_nodes) == {"nodes"}
        assert all(
            set(node) == {"name", "status", "block_count", "valid"}
            and not any(character.isdigit() for character in node["name"])
            for node in public_nodes["nodes"]
        )
        txid = explorer_payloads[3]["transactions"][0]["txid"]
        with urlopen(
            f"http://127.0.0.1:{httpd.server_port}/api/explorer/transactions/{txid}"
        ) as response:
            explorer_payloads.append(json.load(response))
        with urlopen(
            f"http://127.0.0.1:{httpd.server_port}/api/explorer/search?q={txid}"
        ) as response:
            explorer_payloads.append(json.load(response))
        api_server = f"http://127.0.0.1:{httpd.server_port}"
        accounts_status, accounts = request_json(api_server, "/api/accounts")
        nodes_status, public_node_map = request_json(api_server, "/api/nodes")
        assert accounts_status == 200
        assert nodes_status == 401
        admin_cookie = register_admin(api_server)
        admin_nodes_status, admin_node_map = request_json(
            api_server, "/api/nodes", cookie=admin_cookie
        )
        assert admin_nodes_status == 200
        for payload in (local, remote, *explorer_payloads):
            serialized = json.dumps(payload)
            for secret in (*secret_values, "internal-value", "private-host"):
                assert secret not in serialized
            assert peer_token not in serialized
        for payload in (accounts, public_node_map, admin_node_map):
            assert peer_token not in json.dumps(payload)

        def fail_peer_request(request: Request, timeout: float) -> io.BytesIO:
            assert request.full_url == "http://peer.example:8081/api/peer/block"
            assert timeout == 3
            raise OSError("simulated peer outage")

        monkeypatch.setattr(blockchain_server, "urlopen", fail_peer_request)
        httpd.broadcast_block({"index": 1})
        assert peer_token not in capsys.readouterr().out
    finally:
        httpd.shutdown()
        httpd.server_close()
        thread.join(timeout=2)


def test_accounts_api_exposes_only_public_ledger_balances(
    api_server: str,
) -> None:
    user, user_cookie = register_user(
        api_server, "private-account@example.test", "correct horse battery"
    )
    private_key, public_key, address = new_test_wallet()
    proof = signed_wallet_proof(private_key, int(user["id"]), address)
    wallet_status, _ = request_json_payload(
        api_server,
        "/api/wallet",
        {"address": address, "public_key": public_key, "proof": proof},
        user_cookie,
    )
    assert wallet_status == 200

    transaction = signed_wallet_transaction(
        private_key, public_key, address, address, "faucet", 100
    )
    transaction_request = Request(
        f"{api_server}/api/transactions",
        data=json.dumps(transaction).encode(),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urlopen(transaction_request) as response:
        assert response.status == 202

    status, result = request_json(api_server, "/api/accounts")
    assert status == 200
    assert result["accounts"] == [{
        "address": address,
        "currency": "EUR",
        "balance": "100.00",
    }]
    serialized = json.dumps(result)
    assert "private-account@example.test" not in serialized
    assert "wallet_address" not in serialized
    assert "user_id" not in serialized


def test_personal_wallet_api_is_bound_to_verified_session_wallet(
    api_server: str,
) -> None:
    status, _ = request_json(api_server, "/api/me/summary")
    assert status == 401
    status, _ = request_json(api_server, "/api/me/transactions")
    assert status == 401

    user_a, cookie_a = register_user(
        api_server, "wallet-a@example.test", "correct horse battery"
    )
    user_b, cookie_b = register_user(
        api_server, "wallet-b@example.test", "correct horse battery"
    )
    status, _ = request_json(api_server, "/api/me/summary", cookie=cookie_a)
    assert status == 409
    key_a, public_a, address_a = new_test_wallet()
    key_b, public_b, address_b = new_test_wallet()
    proof_a = signed_wallet_proof(key_a, int(user_a["id"]), address_a)
    proof_b = signed_wallet_proof(key_b, int(user_b["id"]), address_b)

    invalid_status, _ = request_json_payload(
        api_server,
        "/api/wallet",
        {
            "address": address_a,
            "public_key": public_a,
            "proof": signed_wallet_proof(key_a, int(user_b["id"]), address_a),
        },
        cookie_a,
    )
    assert invalid_status == 400
    for user, cookie, address, public_key, proof in (
        (user_a, cookie_a, address_a, public_a, proof_a),
        (user_b, cookie_b, address_b, public_b, proof_b),
    ):
        status, result = request_json_payload(
            api_server,
            "/api/wallet",
            {"address": address, "public_key": public_key, "proof": proof},
            cookie,
        )
        assert status == 200
        assert result["wallet_verified"] is True
        assert "private_key" not in result
        assert "private_jwk" not in result
        assert int(user["id"]) > 0

    transaction_a = signed_wallet_transaction(
        key_a, public_a, address_a, address_a, "faucet", 100
    )
    transaction_b = signed_wallet_transaction(
        key_b, public_b, address_b, address_b, "faucet", 100
    )
    secret_status, secret_result = request_json_payload(
        api_server,
        "/api/me/transactions",
        {**transaction_a, "private_jwk": {"d": "not-accepted"}},
        cookie_a,
    )
    assert secret_status == 400
    assert "not-accepted" not in json.dumps(secret_result)
    status, _ = request_json_payload(
        api_server, "/api/me/transactions", transaction_a, cookie_a
    )
    assert status == 202
    mismatch_status, _ = request_json_payload(
        api_server, "/api/me/transactions", transaction_b, cookie_a
    )
    assert mismatch_status == 403
    status, _ = request_json_payload(
        api_server, "/api/me/transactions", transaction_b, cookie_b
    )
    assert status == 202

    status, summary_a = request_json(api_server, "/api/me/summary", cookie=cookie_a)
    assert status == 200
    assert summary_a["wallet_address"] == address_a
    assert summary_a["balances"] == {"EUR": "100.00"}
    assert summary_a["transaction_count"] == 1
    assert summary_a["pending_count"] == 1

    status, history_a = request_json(
        api_server,
        f"/api/me/transactions?wallet_address={address_b}",
        cookie=cookie_a,
    )
    assert status == 200
    assert len(history_a["transactions"]) == 1
    record_a = history_a["transactions"][0]
    assert record_a["transaction"]["sender"] == address_a
    assert record_a["status"] == "pending"
    assert address_b not in json.dumps(history_a)
    assert "private_jwk" not in json.dumps(history_a)
    assert "password_hash" not in json.dumps(summary_a)

    status, history_b = request_json(
        api_server, "/api/me/transactions", cookie=cookie_b
    )
    assert status == 200
    record_b = history_b["transactions"][0]
    assert record_b["transaction"]["sender"] == address_b

    status, _ = request_json(
        api_server,
        f"/api/me/transactions/{record_b['txid']}",
        cookie=cookie_a,
    )
    assert status == 404
    status, details = request_json(
        api_server,
        f"/api/me/transactions/{record_a['txid']}",
        cookie=cookie_a,
    )
    assert status == 200
    assert details["transaction"]["status"] == "pending"
    sensitive_fields = (
        "email", "password", "password_hash", "password_salt", "session_token",
        "token_hash", "private_key", "private_jwk", "public_key", "signature",
    )
    for payload in (summary_a, history_a, details):
        serialized = json.dumps(payload).casefold()
        assert not any(field in serialized for field in sensitive_fields)

    admin_cookie = register_admin(api_server)
    status, mined = request_json(api_server, "/api/mine", "POST", admin_cookie)
    assert status == 201
    status, summary_a = request_json(api_server, "/api/me/summary", cookie=cookie_a)
    assert status == 200
    assert summary_a["confirmed_count"] == 1
    assert summary_a["pending_count"] == 0
    status, history_a = request_json(
        api_server, "/api/me/transactions", cookie=cookie_a
    )
    assert status == 200
    assert history_a["transactions"][0]["status"] == "confirmed"
    assert mined["transactions_mined"] == 2


def test_three_node_launcher_requires_an_external_peer_token() -> None:
    launcher = (
        Path(__file__).resolve().parents[1] / "start_three_nodes.ps1"
    ).read_text(encoding="utf-8")
    compact = "".join(launcher.casefold().split())
    assert "isnullorwhitespace($env:blockchain_peer_token)" in compact
    assert "blockchain_peer_token" in compact
    assert "$env:blockchain_peer_token=" not in compact
    assert "`$env:blockchain_peer_token=" not in compact
    assert "$token=" not in compact
