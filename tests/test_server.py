"""Tests for the local dashboard API."""

from __future__ import annotations

import io
import json
import threading
from collections.abc import Iterator
from http.server import ThreadingHTTPServer
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import pytest

from blockchain import Blockchain
from blockchain import server as blockchain_server


@pytest.fixture
def api_server(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[str]:
    chain_file = tmp_path / "blockchain.json"
    monkeypatch.setattr(blockchain_server, "CHAIN_FILE", chain_file)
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


def test_homepage_dashboard_and_api_serve_live_chain(api_server: str) -> None:
    with urlopen(f"{api_server}/") as response:
        assert response.status == 200
        assert response.url.endswith("/dashboard")
        assert b'id="transaction-filter"' in response.read()
    with urlopen(f"{api_server}/index.html") as response:
        assert response.status == 200
        assert response.url.endswith("/dashboard")
        assert b'id="transaction-filter"' in urlopen(f"{api_server}/dashboard").read()
        assert b'id="mine-mempool"' in urlopen(f"{api_server}/dashboard").read()
        assert b"data-theme=\"dark\"" in urlopen(f"{api_server}/home.css").read()
        assert b"strate-theme" in urlopen(f"{api_server}/home.js").read()

    with urlopen(f"{api_server}/dashboard") as response:
        assert response.status == 200
        dashboard = response.read()
        assert b"Carte des n\xc5\x93uds" in dashboard
        assert b"Coin Blockchain" not in dashboard
        assert b'class="home-link" href="/"' in dashboard
        assert b"Retour \xc3\xa0 l\xe2\x80\x99accueil" in dashboard
        assert b'id="theme-toggle"' in dashboard
        assert b'value="payment">Paiement' in dashboard
        assert b'value="genesis">Cr\xc3\xa9ation du registre' in dashboard
        assert b'value="refund">Remboursement' in dashboard
        assert b'value="deposit">D\xc3\xa9p\xc3\xb4t' in dashboard
        assert b'value="withdrawal">Retrait' in dashboard
        assert b'name="operation"' in dashboard
        assert b"Historique des op\xc3\xa9rations" in dashboard
        assert b"Depuis le genesis" not in dashboard
        assert b'id="graph-stage-frame"' in dashboard
        assert b'id="geo-map"' in dashboard
        assert b'id="map-locate"' in dashboard
        assert b'id="map-consent-checkbox"' in dashboard
        assert b"aucune donn\xc3\xa9e de la blockchain" in dashboard.lower()
        assert b"block-node" not in dashboard
        assert b'href="/dashboard?view=graph"' in dashboard
        assert b'new URLSearchParams(location.search).get("view") === "graph"' in dashboard
        assert b'location.pathname === "/map"' in dashboard
        assert b"oscillo-caption" not in dashboard
        assert b"link-proof-copy" not in dashboard
        assert b"integrity-summary" not in dashboard

    with urlopen(f"{api_server}/map") as response:
        assert response.status == 200
        assert response.read() == dashboard

    with urlopen(f"{api_server}/dashboard?view=graph") as response:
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

    with urlopen(f"{api_server}/api/nodes") as response:
        nodes = json.load(response)

    assert nodes["p2p_enabled"] is False
    assert nodes["configured_peer_count"] == 0
    assert len(nodes["nodes"]) == 1
    assert nodes["nodes"][0]["role"] == "local"
    assert nodes["nodes"][0]["status"] == "online"


def test_nodes_api_includes_live_peer_and_connection(monkeypatch: pytest.MonkeyPatch) -> None:
    peer_state = {
        "chain": [{"hash": "a" * 64}],
        "valid": True,
        "difficulty": 2,
        "pending_count": 1,
    }
    monkeypatch.setattr(
        blockchain_server,
        "urlopen",
        lambda _url, timeout: io.BytesIO(json.dumps(peer_state).encode()),
    )
    httpd = blockchain_server.BlockchainHTTPServer(
        ("127.0.0.1", 0), Blockchain()
    )
    httpd.peer_urls = ["http://127.0.0.1:8081"]
    httpd.peer_token = "test-token"
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    try:
        with urlopen(f"http://127.0.0.1:{httpd.server_port}/api/nodes") as response:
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


def test_homepage_file_is_removed_and_routes_redirect_to_dashboard(api_server: str) -> None:
    assert not (blockchain_server.PROJECT_ROOT / "index.html").exists()
    for path in ("/", "/index.html"):
        with urlopen(f"{api_server}{path}") as response:
            assert response.status == 200
            assert response.url.endswith("/dashboard")
            assert b'id="transaction-filter"' in response.read()


def test_transactions_are_batched_into_one_block_when_mined(api_server: str) -> None:
    transactions = [
        {
            "sender": "Alice",
            "receiver": "Bob",
            "amount": 12.5,
            "currency": "EUR",
            "operation": "payment",
        },
        {
            "sender": "Chloé",
            "receiver": "David",
            "amount": 8,
            "currency": "USD",
            "operation": "transfer",
        },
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
    assert len(state["mempool"]) == 2

    request = Request(f"{api_server}/api/mine", method="POST")
    with urlopen(request) as response:
        result = json.load(response)
        assert response.status == 201
        assert result["transactions_mined"] == 2

    with urlopen(f"{api_server}/api/state") as response:
        state = json.load(response)

    assert state["valid"] is True
    assert len(state["chain"]) == 2
    assert state["mempool"] == []
    assert state["chain"][1]["previous_hash"] == state["chain"][0]["hash"]
    assert state["chain"][1]["data"]["type"] == "transaction_batch"
    assert state["chain"][1]["data"]["transactions"] == transactions
    assert blockchain_server.load_blockchain().is_valid()


def test_mining_an_empty_mempool_is_rejected(api_server: str) -> None:
    request = Request(f"{api_server}/api/mine", method="POST")
    with pytest.raises(HTTPError) as error:
        urlopen(request)

    assert error.value.code == 409


def test_transaction_updates_and_persists_chain(api_server: str) -> None:
    request = Request(
        f"{api_server}/api/transactions",
        data=json.dumps(
            {
                "sender": "Alice",
                "receiver": "Bob",
                "amount": 12.5,
                "currency": "EUR",
                "operation": "payment",
            }
        ).encode(),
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
    assert result["transaction"]["sender"] == "Alice"

    with urlopen(Request(f"{api_server}/api/mine", method="POST")) as response:
        mined = json.load(response)

    assert mined["block"]["data"]["transactions"][0]["sender"] == "Alice"
    with urlopen(f"{api_server}/api/state") as response:
        state = json.load(response)
    assert state["valid"] is True
    assert len(state["chain"]) == 2
    assert blockchain_server.load_blockchain().is_valid()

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
