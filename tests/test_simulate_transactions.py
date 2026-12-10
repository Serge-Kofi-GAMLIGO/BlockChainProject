from __future__ import annotations

import argparse
import io
import json
import threading
from decimal import Decimal
from urllib.error import HTTPError
from urllib.parse import urlsplit

import pytest

import simulate_transactions as simulator
from blockchain import Blockchain
from blockchain import server as blockchain_server
from blockchain.transactions import normalize_transaction, signing_message, verify_transaction


class JsonResponse(io.BytesIO):
    def __init__(self, status: int, payload: dict[str, object]) -> None:
        super().__init__(json.dumps(payload).encode("utf-8"))
        self.status = status

    def __enter__(self) -> JsonResponse:
        return self

    def __exit__(self, *_: object) -> None:
        self.close()


def test_wallet_generation_and_signature_match_strate_format() -> None:
    wallet = simulator.Wallet.generate()
    receiver = simulator.Wallet.generate()
    transaction = normalize_transaction({
        "operation": "transfer",
        "sender": wallet.address,
        "receiver": receiver.address,
        "amount": "1.25",
        "currency": "EUR",
    })
    message = signing_message(transaction, wallet.public_key)
    signed = {
        **transaction,
        "public_key": wallet.public_key,
        "signature": wallet.sign(message),
    }

    assert len(wallet.public_key) == 130
    assert wallet.public_key.startswith("04")
    assert len(wallet.address) == 64
    assert len(signed["signature"]) == 128
    assert verify_transaction(signed)
    assert not verify_transaction({**signed, "amount": "1.26"})


def test_base_url_rejects_real_server_and_remote_hosts() -> None:
    with pytest.raises(argparse.ArgumentTypeError):
        simulator.validate_base_url("http://127.0.0.1:8080")
    with pytest.raises(argparse.ArgumentTypeError):
        simulator.validate_base_url("http://192.0.2.10:8085")


def test_client_prepares_signs_and_submits_with_canonical_message(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    wallet = simulator.Wallet.generate()
    receiver = simulator.Wallet.generate()
    seen: list[str] = []

    def fake_urlopen(request, timeout: float):
        assert timeout == simulator.REQUEST_TIMEOUT_SECONDS
        path = urlsplit(request.full_url).path
        seen.append(path)
        if path == "/api/simulation/status":
            return JsonResponse(200, {"simulation": True})
        payload = json.loads(request.data)
        if path == "/api/transactions/prepare":
            normalized = normalize_transaction(payload)
            return JsonResponse(200, {
                "transaction": normalized,
                "public_key": wallet.public_key,
                "message": signing_message(normalized, wallet.public_key),
            })
        assert path == "/api/transactions"
        assert verify_transaction(payload)
        return JsonResponse(202, {"pending_count": 1})

    monkeypatch.setattr(simulator, "urlopen", fake_urlopen)
    client = simulator.SimulationClient("http://127.0.0.1:8085")
    client.check_isolated_server()
    result = client.submit(wallet, {
        "operation": "transfer",
        "sender": wallet.address,
        "receiver": receiver.address,
        "amount": "1.00",
        "currency": "EUR",
    })

    assert result.created and result.accepted
    assert result.pending_count == 1
    assert seen == [
        "/api/simulation/status",
        "/api/transactions/prepare",
        "/api/transactions",
    ]


def test_client_refuses_server_without_simulation_marker(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen: list[str] = []

    def fake_urlopen(request, timeout: float):
        assert timeout == simulator.REQUEST_TIMEOUT_SECONDS
        seen.append(urlsplit(request.full_url).path)
        return JsonResponse(200, {"simulation": False})

    monkeypatch.setattr(simulator, "urlopen", fake_urlopen)
    client = simulator.SimulationClient("http://127.0.0.1:8085")
    with pytest.raises(simulator.SimulationError, match="mode simulation isolé"):
        client.check_isolated_server()

    assert seen == ["/api/simulation/status"]


def test_prepare_http_error_is_reported_without_submission(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    wallet = simulator.Wallet.generate()
    receiver = simulator.Wallet.generate()

    def fake_urlopen(request, timeout: float):
        assert timeout == simulator.REQUEST_TIMEOUT_SECONDS
        raise HTTPError(
            request.full_url,
            400,
            "Bad Request",
            None,
            io.BytesIO(b'{"error":"solde invalide"}'),
        )

    monkeypatch.setattr(simulator, "urlopen", fake_urlopen)
    result = simulator.SimulationClient("http://127.0.0.1:8085").submit(
        wallet,
        {
            "operation": "transfer",
            "sender": wallet.address,
            "receiver": receiver.address,
            "amount": "1.00",
            "currency": "EUR",
        },
    )

    assert not result.created
    assert not result.accepted
    assert result.status == 400
    assert result.reason == "solde invalide"


def test_simulation_paths_must_be_separate_from_project_data(
    tmp_path,
) -> None:
    data_dir = tmp_path / "simulation"
    blockchain_server._validate_simulation_paths(
        data_dir,
        data_dir / "chain.json",
        data_dir / "mempool.json",
        data_dir / "accounts.sqlite3",
    )

    with pytest.raises(ValueError, match="dans le répertoire de simulation"):
        blockchain_server._validate_simulation_paths(
            data_dir,
            blockchain_server.CHAIN_FILE,
            data_dir / "mempool.json",
            data_dir / "accounts.sqlite3",
        )


def test_simulation_server_creates_its_own_genesis_file(
    tmp_path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    data_dir = tmp_path / "isolated"
    monkeypatch.setattr(blockchain_server, "SIMULATION_MODE", True)
    monkeypatch.setattr(blockchain_server, "SIMULATION_DATA_DIR", data_dir)
    monkeypatch.setattr(blockchain_server, "CHAIN_FILE", data_dir / "chain.json")
    monkeypatch.setattr(blockchain_server, "MEMPOOL_FILE", data_dir / "mempool.json")
    monkeypatch.setattr(blockchain_server, "ACCOUNT_DB_FILE", data_dir / "accounts.sqlite3")

    chain = blockchain_server.load_blockchain()

    assert len(chain) == 1
    assert blockchain_server.CHAIN_FILE.exists()
    assert blockchain_server.CHAIN_FILE.is_relative_to(tmp_path)


def test_simulation_mode_never_registers_with_coordinator(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(blockchain_server, "SIMULATION_MODE", True)

    def unexpected_request(*args, **kwargs):
        raise AssertionError(
            "Le mode simulation ne doit contacter aucun coordinateur "
            f"(arguments reçus : {args!r}, {kwargs!r})."
        )

    monkeypatch.setattr(blockchain_server, "urlopen", unexpected_request)
    assert blockchain_server.ensure_node_creation_record(None) is False


def test_simulation_server_rejects_production_port_and_peers(
    tmp_path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    data_dir = tmp_path / "isolated"
    monkeypatch.setattr(blockchain_server, "SIMULATION_MODE", True)
    monkeypatch.setattr(blockchain_server, "SIMULATION_DATA_DIR", data_dir)
    monkeypatch.setattr(blockchain_server, "CHAIN_FILE", data_dir / "chain.json")
    monkeypatch.setattr(blockchain_server, "MEMPOOL_FILE", data_dir / "mempool.json")
    monkeypatch.setattr(blockchain_server, "ACCOUNT_DB_FILE", data_dir / "accounts.sqlite3")
    monkeypatch.setenv("BLOCKCHAIN_PEERS", "")
    monkeypatch.setenv("BLOCKCHAIN_PEER_TOKEN", "")

    with pytest.raises(ValueError, match="port autre que 8080"):
        blockchain_server._validate_simulation_server_configuration(
            ("127.0.0.1", 8080)
        )

    monkeypatch.setenv("BLOCKCHAIN_PEERS", "http://127.0.0.1:8081")
    with pytest.raises(ValueError, match="pairs P2P"):
        blockchain_server._validate_simulation_server_configuration(
            ("127.0.0.1", 8085)
        )


def test_run_simulation_counts_accepted_and_rejected_transactions() -> None:
    class FakeClient:
        transfer_number = 0

        def check_isolated_server(self) -> None:
            return None

        def get_pending_count(self) -> int:
            return 5

        def submit(self, _wallet, transaction):
            assert _wallet.address == transaction["sender"]
            if transaction["operation"] == "faucet":
                return simulator.SubmissionResult(True, True, 202)
            self.transfer_number += 1
            accepted = self.transfer_number % 2 == 1
            return simulator.SubmissionResult(
                True,
                accepted,
                202 if accepted else 400,
                "" if accepted else "solde insuffisant",
            )

    summary = simulator.run_simulation(
        FakeClient(),
        count=4,
        interval=0,
        wallet_count=3,
        amount=Decimal("1.00"),
        output=[].append,
    )

    assert summary.requested == 4
    assert summary.attempted == 4
    assert summary.created == 4
    assert summary.accepted == 2
    assert summary.rejected == 2
    assert summary.credits_accepted == 3
    assert summary.unattempted == 0
    assert summary.wallets_created == 3
    assert summary.pending_count == 5


def test_end_to_end_submission_uses_only_temporary_simulation_data(
    tmp_path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    data_dir = tmp_path / "isolated"
    monkeypatch.setattr(blockchain_server, "SIMULATION_MODE", True)
    monkeypatch.setattr(blockchain_server, "SIMULATION_DATA_DIR", data_dir)
    monkeypatch.setattr(blockchain_server, "CHAIN_FILE", data_dir / "chain.json")
    monkeypatch.setattr(blockchain_server, "MEMPOOL_FILE", data_dir / "mempool.json")
    monkeypatch.setattr(blockchain_server, "ACCOUNT_DB_FILE", data_dir / "accounts.sqlite3")
    monkeypatch.setenv("BLOCKCHAIN_PEERS", "")
    monkeypatch.setenv("BLOCKCHAIN_PEER_TOKEN", "")

    httpd = blockchain_server.BlockchainHTTPServer(
        ("127.0.0.1", 0), Blockchain(difficulty=0)
    )
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    try:
        base_url = f"http://127.0.0.1:{httpd.server_address[1]}"
        summary = simulator.run_simulation(
            simulator.SimulationClient(base_url),
            count=4,
            interval=0,
            wallet_count=3,
            amount=Decimal("1.00"),
            output=[].append,
        )

        assert summary.created == 4
        assert summary.accepted == 4
        assert summary.rejected == 0
        assert summary.credits_accepted == 3
        assert summary.pending_count == 7
        assert blockchain_server.MEMPOOL_FILE.is_relative_to(tmp_path)
        assert blockchain_server.ACCOUNT_DB_FILE.is_relative_to(tmp_path)
        assert blockchain_server.ACCOUNT_DB_FILE.exists()
        mempool = json.loads(blockchain_server.MEMPOOL_FILE.read_text(encoding="utf-8"))
        assert len(mempool) == 7
        assert all(verify_transaction(transaction) for transaction in mempool)
    finally:
        httpd.shutdown()
        httpd.server_close()
        thread.join(timeout=2)
