"""Local HTTP API and dashboard for the finance blockchain."""

from __future__ import annotations

import argparse
import copy
import hashlib
import hmac
import ipaddress
import json
import math
import os
import re
import secrets
import sqlite3
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from decimal import Decimal, InvalidOperation
from urllib.parse import parse_qs, unquote, urlencode, urlsplit
from urllib.request import Request, urlopen

from . import Blockchain
from .block import Block
from .blockchain import GENESIS_DATA, TRANSACTION_OPERATIONS
from .consensus import accept_block, is_better_chain, synchronize_from_peers
from .transactions import apply_transaction, normalize_transaction, replay_balances, signing_message, transactions_in_block, verify_transaction, verify_wallet_ownership

PROJECT_ROOT = Path(__file__).resolve().parent.parent
ASSETS_ROOT = PROJECT_ROOT / "assets"
ADMIN_PAGE_FILES = {
    "/admin": "admin.html",
    "/admin.html": "admin.html",
    "/admin/blockchain": "admin-blockchain.html",
    "/admin/transactions": "admin-transactions.html",
    "/admin/mempool": "admin-mempool.html",
    "/admin/validation": "admin-validation.html",
    "/admin/nodes": "admin-nodes.html",
    "/admin/users": "admin-users.html",
}
ADMIN_SCRIPT_FILES = {
    "/admin-shell.js": "admin-shell.js",
    "/admin-common.js": "admin-common.js",
    "/admin.js": "admin.js",
    "/admin-blockchain.js": "admin-blockchain.js",
    "/admin-transactions.js": "admin-transactions.js",
    "/admin-mempool.js": "admin-mempool.js",
    "/admin-validation.js": "admin-validation.js",
    "/admin-nodes.js": "admin-nodes.js",
    "/admin-users.js": "admin-users.js",
}
CHAIN_FILE = Path(
    os.environ.get(
        "BLOCKCHAIN_DATA_FILE",
        str(PROJECT_ROOT / "data" / "blockchain.json"),
    )
).expanduser().resolve()
SIMULATION_MODE = os.environ.get("BLOCKCHAIN_SIMULATION_MODE") == "1"
SIMULATION_DATA_DIR = (
    Path(os.environ["BLOCKCHAIN_SIMULATION_DATA_DIR"]).expanduser().resolve()
    if os.environ.get("BLOCKCHAIN_SIMULATION_DATA_DIR")
    else None
)
MAX_REQUEST_BYTES = 16_384
MAX_MEMPOOL_TRANSACTIONS = 1_000
DEFAULT_MINING_DIFFICULTY = 2
DEFAULT_EXPLORER_PAGE_SIZE = 20
MAX_EXPLORER_PAGE_SIZE = 50
MEMPOOL_FILE = Path(os.environ.get("BLOCKCHAIN_MEMPOOL_FILE", str(CHAIN_FILE.with_name(f"{CHAIN_FILE.stem}.mempool.json")))).expanduser().resolve()
ACCOUNT_DB_FILE = Path(os.environ.get("BLOCKCHAIN_ACCOUNT_DB", str(CHAIN_FILE.with_name("accounts.sqlite3")))).expanduser().resolve()


def _validate_simulation_paths(
    data_dir: Path | None,
    chain_file: Path,
    mempool_file: Path,
    account_db_file: Path,
) -> None:
    if data_dir is None:
        raise ValueError(
            "BLOCKCHAIN_SIMULATION_DATA_DIR est obligatoire en mode simulation."
        )

    data_dir = data_dir.resolve()
    real_data_dir = (PROJECT_ROOT / "data").resolve()
    if (
        data_dir.is_relative_to(real_data_dir)
        or real_data_dir.is_relative_to(data_dir)
    ):
        raise ValueError(
            "Les données de simulation doivent être séparées du répertoire "
            "de données réel."
        )

    paths = [chain_file.resolve(), mempool_file.resolve(), account_db_file.resolve()]
    if len(set(paths)) != len(paths):
        raise ValueError("Les fichiers de simulation doivent être distincts.")
    if any(path == data_dir or not path.is_relative_to(data_dir) for path in paths):
        raise ValueError(
            "La chaîne, la mempool et la base de comptes doivent être dans "
            "le répertoire de simulation."
        )


def _validate_simulation_server_configuration(
    address: tuple[str, int],
) -> None:
    if not SIMULATION_MODE:
        return

    _validate_simulation_paths(
        SIMULATION_DATA_DIR, CHAIN_FILE, MEMPOOL_FILE, ACCOUNT_DB_FILE
    )
    host, port = address
    try:
        is_loopback = ipaddress.ip_address(host).is_loopback
    except ValueError:
        is_loopback = False
    if not is_loopback or port == 8080:
        raise ValueError(
            "Le serveur de simulation doit écouter sur une adresse loopback "
            "et un port autre que 8080."
        )
    if os.environ.get("BLOCKCHAIN_PEERS", "").strip():
        raise ValueError("Les pairs P2P doivent être désactivés en simulation.")
    if os.environ.get("BLOCKCHAIN_PEER_TOKEN", "").strip():
        raise ValueError("Le jeton P2P doit être désactivé en simulation.")


def initialize_account_db() -> None:
    if SIMULATION_MODE:
        _validate_simulation_paths(
            SIMULATION_DATA_DIR, CHAIN_FILE, MEMPOOL_FILE, ACCOUNT_DB_FILE
        )
    ACCOUNT_DB_FILE.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(ACCOUNT_DB_FILE) as db:
        db.execute("PRAGMA foreign_keys = ON")
        db.execute("CREATE TABLE IF NOT EXISTS users (id INTEGER PRIMARY KEY, email TEXT NOT NULL UNIQUE COLLATE NOCASE, password_hash BLOB NOT NULL, password_salt BLOB NOT NULL, wallet_address TEXT UNIQUE, created_at INTEGER NOT NULL, role TEXT NOT NULL DEFAULT 'user' CHECK(role IN ('user', 'admin')), wallet_verified INTEGER NOT NULL DEFAULT 0 CHECK(wallet_verified IN (0, 1)))")
        user_columns = {
            row[1] for row in db.execute("PRAGMA table_info(users)")
        }
        if "role" not in user_columns:
            db.execute(
                "ALTER TABLE users ADD COLUMN role TEXT NOT NULL DEFAULT 'user' "
                "CHECK(role IN ('user', 'admin'))"
            )
        if "wallet_verified" not in user_columns:
            db.execute(
                "ALTER TABLE users ADD COLUMN wallet_verified INTEGER NOT NULL "
                "DEFAULT 0 CHECK(wallet_verified IN (0, 1))"
            )
        db.execute("CREATE TABLE IF NOT EXISTS sessions (token_hash TEXT PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE, expires_at INTEGER NOT NULL)")


def set_user_role(email: str, role: str) -> None:
    normalized_email = email.strip().lower()
    if role not in {"user", "admin"} or not normalized_email:
        raise ValueError("Adresse e-mail ou rôle invalide.")
    with sqlite3.connect(ACCOUNT_DB_FILE) as db:
        db.execute("BEGIN IMMEDIATE")
        user = db.execute(
            "SELECT id, role FROM users WHERE email=?", (normalized_email,)
        ).fetchone()
        if user is None:
            raise ValueError("Aucun compte ne correspond à cette adresse e-mail.")
        if user[1] == "admin" and role == "user":
            admin_count = db.execute(
                "SELECT COUNT(*) FROM users WHERE role='admin'"
            ).fetchone()[0]
            if admin_count <= 1:
                raise ValueError("Impossible de retirer le dernier administrateur.")
        db.execute("UPDATE users SET role=? WHERE id=?", (role, user[0]))


def promote_user_to_admin(email: str) -> None:
    set_user_role(email, "admin")


def password_record(password: str, salt: bytes | None = None) -> tuple[bytes, bytes]:
    salt = salt or secrets.token_bytes(16)
    return salt, hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, 310_000)


def session_hash(token: str) -> str:
    return hashlib.sha256(token.encode("ascii")).hexdigest()


def _is_hex(value: object, length: int) -> bool:
    return (
        isinstance(value, str)
        and len(value) == length
        and all(character in "0123456789abcdefABCDEF" for character in value)
    )


def _finite_number(value: object) -> bool:
    if type(value) not in (int, float):
        return False
    try:
        return math.isfinite(value)
    except OverflowError:
        return False


def _public_timestamp(value: object) -> int | float | None:
    if (
        not isinstance(value, bool)
        and isinstance(value, (int, float))
        and _finite_number(value)
        and 0 <= value <= 1_000_000_000_000
    ):
        return value
    return None


def _public_amount(value: object) -> str | None:
    if isinstance(value, bool):
        return None
    try:
        amount = Decimal(str(value))
        if (
            not amount.is_finite()
            or amount <= 0
            or amount > Decimal("1000000000000")
            or amount.as_tuple().exponent < -2
        ):
            return None
        return format(amount.quantize(Decimal("0.01")), ".2f")
    except (InvalidOperation, TypeError, ValueError):
        return None


def _public_transaction_fields(transaction: object) -> dict[str, Any]:
    if not isinstance(transaction, dict):
        return {}
    public: dict[str, Any] = {}
    operation = transaction.get("operation")
    if isinstance(operation, str) and (
        operation in TRANSACTION_OPERATIONS or operation == "faucet"
    ):
        public["operation"] = operation
    for field in ("sender", "receiver"):
        address = transaction.get(field)
        if _is_hex(address, 64):
            public[field] = address.lower()
    amount = _public_amount(transaction.get("amount"))
    if amount is not None:
        public["amount"] = amount
    currency = transaction.get("currency")
    if isinstance(currency, str) and re.fullmatch(r"[A-Za-z]{3}", currency):
        public["currency"] = currency.upper()
    public_key = transaction.get("public_key")
    if _is_hex(public_key, 130) and public_key[:2].lower() == "04":
        public["public_key"] = public_key.lower()
    signature = transaction.get("signature")
    if _is_hex(signature, 128):
        public["signature"] = signature.lower()
    return public


def _public_block_data(data: object) -> dict[str, Any]:
    if not isinstance(data, dict):
        return {"type": "unknown"}
    block_type = data.get("type")
    if block_type == "genesis":
        public: dict[str, Any] = {
            "type": "genesis",
            "message": GENESIS_DATA["message"],
        }
        reserve = _public_amount(data.get("reserve"))
        if reserve is not None or data.get("reserve") == "0.00":
            public["reserve"] = reserve or "0.00"
        return public
    if block_type == "transaction":
        return {"type": "transaction", **_public_transaction_fields(data)}
    if block_type == "transaction_batch":
        transactions = data.get("transactions")
        safe_transactions = (
            [_public_transaction_fields(transaction) for transaction in transactions]
            if isinstance(transactions, list)
            else []
        )
        return {"type": "transaction_batch", "transactions": safe_transactions}
    if block_type == "node_created":
        port = data.get("port")
        if type(port) is not int or not 1 <= port <= 65535:
            return {"type": "unknown"}
        node_name = _node_name(port)
        created_at = data.get("created_at")
        public = {
            "type": "node_created",
            "operation": "node_created",
            "name": node_name,
            "port": port,
            "description": f"Création de {node_name} ({port}) dans le réseau P2P.",
        }
        safe_created_at = _public_timestamp(created_at)
        if safe_created_at is not None:
            public["created_at"] = safe_created_at
        return public
    return {"type": "unknown"}


def _explorer_transaction_id(
    block_index: int, transaction_index: int, transaction: dict[str, Any]
) -> str:
    reference = json.dumps(
        {
            "block_index": block_index,
            "transaction_index": transaction_index,
            "transaction": transaction,
        },
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=True,
    )
    return hashlib.sha256(reference.encode("utf-8")).hexdigest()


def _transaction_records(chain: Blockchain) -> list[dict[str, Any]]:
    records: list[dict[str, Any]] = []
    for block in chain.chain:
        try:
            transactions = transactions_in_block(block.data)
        except ValueError:
            continue
        for transaction_index, raw_transaction in enumerate(transactions):
            public = _public_transaction_fields(raw_transaction)
            records.append({
                "txid": _explorer_transaction_id(block.index, transaction_index, public),
                "block_index": block.index,
                "block_hash": block.hash.lower() if _is_hex(block.hash, 64) else None,
                "transaction_index": transaction_index,
                "timestamp": _public_timestamp(block.timestamp),
                "transaction": public,
                "redacted": not isinstance(raw_transaction, dict) or public != raw_transaction,
            })
    return records


def _personal_transaction_fields(transaction: dict[str, Any]) -> dict[str, Any]:
    return {
        field: transaction[field]
        for field in ("operation", "sender", "receiver", "amount", "currency")
        if field in transaction
    }


def _personal_transaction_records(
    chain: Blockchain, mempool: list[dict[str, Any]], address: str
) -> list[dict[str, Any]]:
    confirmed: list[dict[str, Any]] = []
    confirmed_signatures: set[str] = set()
    for record in _transaction_records(chain):
        transaction = record["transaction"]
        sender = transaction.get("sender")
        receiver = transaction.get("receiver")
        if address not in (sender, receiver):
            continue
        signature = transaction.get("signature")
        if isinstance(signature, str):
            confirmed_signatures.add(signature)
        direction = (
            "self" if sender == address and receiver == address
            else "outgoing" if sender == address
            else "incoming"
        )
        confirmed.append({
            "txid": record["txid"],
            "status": "confirmed",
            "direction": direction,
            "counterparty": receiver if sender == address else sender,
            "block_index": record["block_index"],
            "block_hash": record["block_hash"],
            "transaction_index": record["transaction_index"],
            "timestamp": record["timestamp"],
            "transaction": _personal_transaction_fields(transaction),
        })

    pending: list[dict[str, Any]] = []
    for transaction in reversed(mempool):
        public = _public_transaction_fields(transaction)
        sender = public.get("sender")
        receiver = public.get("receiver")
        signature = public.get("signature")
        if address not in (sender, receiver) or signature in confirmed_signatures:
            continue
        direction = (
            "self" if sender == address and receiver == address
            else "outgoing" if sender == address
            else "incoming"
        )
        reference = json.dumps(public, sort_keys=True, separators=(",", ":"))
        pending.append({
            "txid": hashlib.sha256(reference.encode("utf-8")).hexdigest(),
            "status": "pending",
            "direction": direction,
            "counterparty": receiver if sender == address else sender,
            "block_index": None,
            "block_hash": None,
            "transaction_index": None,
            "timestamp": None,
            "transaction": _personal_transaction_fields(public),
        })
    confirmed.sort(
        key=lambda record: (record["block_index"], record["transaction_index"]),
        reverse=True,
    )
    return pending + confirmed


def _public_block_payload(
    chain: Blockchain, position: int
) -> dict[str, Any]:
    block = chain.chain[position]
    data = _public_block_data(block.data)
    difficulty = chain.difficulty_for_height(block.index, block.data)
    previous_link_valid = (
        block.previous_hash == "0" * 64
        if position == 0
        else block.previous_hash == chain.chain[position - 1].hash
    )
    proof_valid = block.meets_difficulty(difficulty)
    try:
        transaction_count = len(transactions_in_block(block.data))
    except ValueError:
        transaction_count = 0
    return {
        "index": block.index,
        "timestamp": _public_timestamp(block.timestamp),
        "data": data,
        "previous_hash": block.previous_hash.lower()
        if _is_hex(block.previous_hash, 64) else None,
        "hash": block.hash.lower() if _is_hex(block.hash, 64) else None,
        "nonce": block.nonce
        if type(block.nonce) is int and 0 <= block.nonce <= 2**64 - 1 else None,
        "difficulty": difficulty if type(difficulty) is int and 0 <= difficulty <= 64 else None,
        "transaction_count": transaction_count,
        "hash_valid": block.is_hash_valid(),
        "previous_link_valid": previous_link_valid,
        "proof_of_work_valid": proof_valid,
        "payload_redacted": data != block.data,
    }


def _public_chain_state(
    chain: Blockchain, mempool: list[dict[str, Any]]
) -> dict[str, Any]:
    valid = chain.is_valid()
    return {
        "chain": [
            _public_block_payload(chain, position)
            for position in range(len(chain.chain))
        ],
        "valid": valid,
        "errors": [] if valid else ["La chaîne contient une incohérence."],
        "difficulty": chain.difficulty,
        "difficulty_schedule": [
            {"from_height": height, "difficulty": difficulty}
            for height, difficulty in chain.difficulty_schedule
        ],
        "total_work": chain.total_work(),
        "mempool": [_public_transaction_fields(transaction) for transaction in mempool],
        "pending_count": len(mempool),
    }


def _safe_remote_state(payload: dict[str, Any]) -> dict[str, Any]:
    raw_chain = payload.get("chain")
    safe_chain: list[dict[str, Any]] = []
    if isinstance(raw_chain, list):
        for block in raw_chain:
            if not isinstance(block, dict):
                continue
            index = block.get("index")
            timestamp = block.get("timestamp")
            nonce = block.get("nonce", 0)
            if type(index) is not int or index < 0:
                continue
            if index > 2**63 - 1:
                continue
            if _public_timestamp(timestamp) is None:
                continue
            if type(nonce) is not int or not 0 <= nonce <= 2**64 - 1:
                continue
            data = _public_block_data(block.get("data"))
            safe_chain.append({
                "index": index,
                "timestamp": _public_timestamp(timestamp),
                "data": data,
                "previous_hash": block.get("previous_hash")
                if _is_hex(block.get("previous_hash"), 64) else None,
                "hash": block.get("hash") if _is_hex(block.get("hash"), 64) else None,
                "nonce": nonce,
                "payload_redacted": data != block.get("data"),
            })
    raw_mempool = payload.get("mempool")
    mempool = [
        _public_transaction_fields(transaction)
        for transaction in raw_mempool
        if isinstance(transaction, dict)
    ] if isinstance(raw_mempool, list) else []
    difficulty = payload.get("difficulty")
    return {
        "chain": safe_chain,
        "valid": payload.get("valid") is True,
        "errors": [] if payload.get("valid") is True else [
            "La validation détaillée n’est pas publiée."
        ],
        "difficulty": difficulty if type(difficulty) is int and 0 <= difficulty <= 64 else 0,
        "difficulty_schedule": [
            {
                "from_height": rule["from_height"],
                "difficulty": rule["difficulty"],
            }
            for rule in payload.get("difficulty_schedule", [])
            if isinstance(rule, dict)
            and type(rule.get("from_height")) is int
            and rule["from_height"] >= 1
            and type(rule.get("difficulty")) is int
            and 0 <= rule["difficulty"] <= 64
        ] if isinstance(payload.get("difficulty_schedule"), list) else [],
        "total_work": payload.get("total_work")
        if type(payload.get("total_work")) is int and payload["total_work"] >= 0 else 0,
        "mempool": mempool,
        "pending_count": len(raw_mempool) if isinstance(raw_mempool, list) else 0,
    }


def _public_block_summary(chain: Blockchain, position: int) -> dict[str, Any]:
    block = _public_block_payload(chain, position)
    return {
        key: block[key]
        for key in (
            "index",
            "timestamp",
            "previous_hash",
            "hash",
            "nonce",
            "difficulty",
            "transaction_count",
            "hash_valid",
            "previous_link_valid",
            "proof_of_work_valid",
            "payload_redacted",
        )
    }


def _explorer_page_limit(query: dict[str, list[str]]) -> int:
    value = query.get("limit", [str(DEFAULT_EXPLORER_PAGE_SIZE)])[0]
    try:
        limit = int(value)
    except ValueError as error:
        raise ValueError("Le paramètre limit doit être un entier.") from error
    if not 1 <= limit <= MAX_EXPLORER_PAGE_SIZE:
        raise ValueError(f"Le paramètre limit doit être compris entre 1 et {MAX_EXPLORER_PAGE_SIZE}.")
    return limit


def _explorer_nodes(server: "BlockchainHTTPServer") -> dict[str, Any]:
    with server.chain_lock:
        chain = server.chain
        local_id = server.node_id
        local_port = server.peer_port
        local_node = {
            "id": local_id,
            "name": "Nœud local",
            "role": "local",
            "status": "online",
            "valid": chain.is_valid(),
            "block_count": len(chain),
            "port": local_port,
        }
    node_summaries = [local_node]
    for peer_url in server.peer_urls:
        peer = _peer_node_summary(peer_url)
        if peer["id"] != local_id:
            node_summaries.append(peer)

    public_names = {8080: "Nœud A", 8081: "Nœud B", 8082: "Nœud C"}
    nodes = []
    for node in node_summaries:
        block_count = node.get("block_count")
        role = node.get("role")
        port = node.get("port")
        name = public_names.get(
            port,
            "Nœud local" if role == "local" else "Nœud pair",
        )
        nodes.append({
            "name": name,
            "status": "online" if node.get("status") == "online" else "offline",
            "valid": node.get("valid") is True,
            "block_count": block_count if type(block_count) is int and block_count >= 0 else 0,
        })
    return {"nodes": nodes}


def load_mempool() -> list[dict[str, Any]]:
    if SIMULATION_MODE:
        _validate_simulation_paths(
            SIMULATION_DATA_DIR, CHAIN_FILE, MEMPOOL_FILE, ACCOUNT_DB_FILE
        )
    try:
        payload = json.loads(MEMPOOL_FILE.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return []
    except (OSError, json.JSONDecodeError) as error:
        raise RuntimeError(f"Impossible de charger la mempool : {error}") from error
    if not isinstance(payload, list):
        raise RuntimeError("Le fichier de mempool doit contenir une liste.")
    return [tx for tx in payload if isinstance(tx, dict) and verify_transaction(tx)]


def sanitize_mempool(chain: Blockchain, transactions: list[dict[str, Any]]) -> list[dict[str, Any]]:
    balances = replay_balances(chain.chain)
    accepted: list[dict[str, Any]] = []
    for transaction in transactions:
        try:
            apply_transaction(balances, transaction)
        except (ValueError, TypeError):
            continue
        accepted.append(transaction)
    return accepted


def save_mempool(mempool: list[dict[str, Any]]) -> None:
    if SIMULATION_MODE:
        _validate_simulation_paths(
            SIMULATION_DATA_DIR, CHAIN_FILE, MEMPOOL_FILE, ACCOUNT_DB_FILE
        )
    MEMPOOL_FILE.parent.mkdir(parents=True, exist_ok=True)
    temporary_path: str | None = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=MEMPOOL_FILE.parent,
                                         prefix="mempool-", suffix=".tmp", delete=False) as temporary:
            temporary_path = temporary.name
            json.dump(mempool, temporary, ensure_ascii=False, indent=2)
            temporary.write("\n")
        os.replace(temporary_path, MEMPOOL_FILE)
    finally:
        if temporary_path and os.path.exists(temporary_path):
            os.unlink(temporary_path)


def load_blockchain() -> Blockchain:
    if SIMULATION_MODE:
        _validate_simulation_paths(
            SIMULATION_DATA_DIR, CHAIN_FILE, MEMPOOL_FILE, ACCOUNT_DB_FILE
        )
    if not CHAIN_FILE.exists():
        chain = Blockchain(difficulty=DEFAULT_MINING_DIFFICULTY)
        if SIMULATION_MODE:
            save_blockchain(chain)
        return chain
    try:
        serialized = json.loads(CHAIN_FILE.read_text(encoding="utf-8"))
        chain = Blockchain.from_dict(serialized)
    except (OSError, json.JSONDecodeError, KeyError, TypeError, ValueError) as error:
        raise RuntimeError(f"Impossible de charger la chaîne locale : {error}") from error
    problems = chain.validate()
    if problems:
        raise RuntimeError("La chaîne locale est invalide : " + " ".join(problems))
    if "difficulty_schedule" not in serialized:
        target_difficulty = serialized.get("difficulty", DEFAULT_MINING_DIFFICULTY)
        if chain.difficulty != target_difficulty:
            chain.set_difficulty(target_difficulty)
        save_blockchain(chain)
    return chain


def save_blockchain(chain: Blockchain) -> None:
    if SIMULATION_MODE:
        _validate_simulation_paths(
            SIMULATION_DATA_DIR, CHAIN_FILE, MEMPOOL_FILE, ACCOUNT_DB_FILE
        )
    CHAIN_FILE.parent.mkdir(parents=True, exist_ok=True)
    temporary_path: str | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=CHAIN_FILE.parent,
            prefix="blockchain-",
            suffix=".tmp",
            delete=False,
        ) as temporary_file:
            temporary_path = temporary_file.name
            json.dump(chain.to_dict(), temporary_file, ensure_ascii=False, indent=2)
            temporary_file.write("\n")
        os.replace(temporary_path, CHAIN_FILE)
    finally:
        if temporary_path and os.path.exists(temporary_path):
            os.unlink(temporary_path)


def _node_creation_record(chain: Blockchain, port: int, node_id: str | None = None) -> dict[str, Any] | None:
    for block in reversed(chain.chain):
        if (block.data.get("type") == "node_created"
                and (block.data.get("node_id") == node_id if node_id else block.data.get("port") == port)):
            return block.data
    return None


def _node_name(port: int) -> str:
    return {8080: "Nœud A", 8081: "Nœud B", 8082: "Nœud C"}.get(
        port, f"Nœud {port}"
    )


def _peer_node_summary(peer_url: str) -> dict[str, Any]:
    parsed = urlsplit(peer_url)
    host = parsed.hostname or ""
    port = parsed.port
    node = {
        "id": peer_url,
        "name": f"Pair · {port}",
        "address": f"{host}:{port}",
        "host": host,
        "port": port,
        "role": "peer",
        "status": "offline",
        "valid": False,
        "block_count": 0,
        "tip_hash": None,
        "pending_count": 0,
        "difficulty": None,
        "latency_ms": None,
        "error": "API du pair injoignable.",
    }
    request_started_at = time.perf_counter()
    try:
        with urlopen(f"{peer_url}/api/state", timeout=1.0) as response:
            payload = json.load(response)
    except (OSError, ValueError):
        return node

    if not isinstance(payload, dict) or not isinstance(payload.get("chain"), list):
        node["status"] = "unknown"
        node["error"] = "Réponse invalide du pair."
        return node

    chain = payload["chain"]
    tip = chain[-1] if chain else {}
    creation = next(
        (
            item.get("data")
            for item in reversed(chain)
            if isinstance(item, dict)
            and isinstance(item.get("data"), dict)
            and item["data"].get("type") == "node_created"
            and item["data"].get("port") == port
        ),
        None,
    )
    node.update(
        status="online",
        valid=payload.get("valid") is True,
        block_count=len(chain),
        tip_hash=tip.get("hash") if isinstance(tip, dict) else None,
        pending_count=payload.get("pending_count", 0),
        difficulty=payload.get("difficulty"),
        latency_ms=round((time.perf_counter() - request_started_at) * 1000, 2),
        created_at=creation.get("created_at") if isinstance(creation, dict) else None,
        error=None,
    )
    return node


class BlockchainHTTPServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(self, address: tuple[str, int], chain: Blockchain) -> None:
        _validate_simulation_server_configuration(address)
        super().__init__(address, BlockchainRequestHandler)
        initialize_account_db()
        self.chain = chain
        self.chain_lock = threading.RLock()
        self.mempool: list[dict[str, Any]] = sanitize_mempool(chain, load_mempool())
        save_mempool(self.mempool)

        self.peer_token = os.environ.get("BLOCKCHAIN_PEER_TOKEN", "")
        configured_created_at = os.environ.get("BLOCKCHAIN_NODE_CREATED_AT")
        if configured_created_at:
            try:
                self.node_created_at = float(configured_created_at)
            except ValueError as error:
                raise ValueError("BLOCKCHAIN_NODE_CREATED_AT invalide.") from error
            if not math.isfinite(self.node_created_at) or self.node_created_at <= 0:
                raise ValueError("BLOCKCHAIN_NODE_CREATED_AT invalide.")
        else:
            self.node_created_at = Block.new_timestamp()
        self.peer_port = int(
            os.environ.get(
                "BLOCKCHAIN_PEER_PORT",
                os.environ.get("BLOCKCHAIN_PORT", "8080"),
            )
        )
        if not 1 <= self.peer_port <= 65535:
            raise ValueError("BLOCKCHAIN_PEER_PORT invalide.")
        self.node_id = os.environ.get(
            "BLOCKCHAIN_NODE_ID", f"http://127.0.0.1:{self.server_port}"
        ).rstrip("/")
        self.coordinator_url = (
            self.node_id
            if SIMULATION_MODE
            else os.environ.get(
                "BLOCKCHAIN_COORDINATOR_URL", "http://127.0.0.1:8080"
            ).rstrip("/")
        )
        node_identity = urlsplit(self.node_id)
        coordinator = urlsplit(self.coordinator_url)
        if (node_identity.scheme != "http" or not node_identity.hostname
                or node_identity.port != self.server_port or node_identity.path):
            raise ValueError("BLOCKCHAIN_NODE_ID doit être une URL IPv4 HTTP du port de ce nœud.")
        if (coordinator.scheme != "http" or not coordinator.hostname
                or coordinator.path or coordinator.query or coordinator.fragment):
            raise ValueError("BLOCKCHAIN_COORDINATOR_URL doit être une URL HTTP sans chemin.")
        try:
            identity_ip = ipaddress.ip_address(node_identity.hostname)
            coordinator_ip = ipaddress.ip_address(coordinator.hostname)
            if identity_ip.version != 4 or coordinator_ip.version != 4:
                raise ValueError("IPv4 uniquement")
        except ValueError as error:
            raise ValueError("Les identités P2P doivent utiliser des adresses IPv4 littérales.") from error

        self.peer_ips: set[str] = set()
        self.peer_urls: list[str] = []

        for value in os.environ.get("BLOCKCHAIN_PEERS", "").split(","):
            value = value.strip()
            if not value:
                continue

            try:
                if "://" in value:
                    parsed = urlsplit(value)
                    if parsed.scheme != "http" or not parsed.hostname:
                        raise ValueError("URL de pair invalide")
                    if parsed.path not in ("", "/") or parsed.query or parsed.fragment:
                        raise ValueError("URL de pair invalide")
                    address_ip = ipaddress.ip_address(parsed.hostname)
                    peer_port = parsed.port
                    if peer_port is None:
                        raise ValueError("Port de pair manquant")
                else:
                    address_ip = ipaddress.ip_address(value)
                    peer_port = self.peer_port

                if address_ip.version != 4:
                    raise ValueError("IPv4 uniquement")
                if not 1 <= peer_port <= 65535:
                    raise ValueError("Port invalide")

                self.peer_ips.add(str(address_ip))
                self.peer_urls.append(
                    f"http://{address_ip}:{peer_port}"
                )

            except ValueError as error:
                print(f"Adresse de pair ignoree : {value} ({error})")

        self.peer_urls = sorted(set(self.peer_urls))

    def broadcast_block(self, block_data: dict[str, Any]) -> None:
        if not self.peer_token or not self.peer_urls:
            return

        body = json.dumps({"block": block_data}, ensure_ascii=False).encode("utf-8")
        for peer_url in self.peer_urls:
            request = Request(
                f"{peer_url}/api/peer/block",
                data=body,
                headers={
                    "Content-Type": "application/json",
                    "X-Blockchain-Token": self.peer_token,
                },
                method="POST",
            )
            try:
                with urlopen(request, timeout=3) as response:
                    response.read()
            except OSError as error:
                print(f"Diffusion vers {peer_url} impossible : {error}")

    def broadcast_transaction(self, transaction: dict[str, Any]) -> None:
        if not self.peer_token or not self.peer_urls:
            return
        body = json.dumps({"transaction": transaction}, ensure_ascii=False).encode("utf-8")
        for peer_url in self.peer_urls:
            request = Request(
                f"{peer_url}/api/peer/transaction", data=body,
                headers={"Content-Type": "application/json", "X-Blockchain-Token": self.peer_token},
                method="POST",
            )
            try:
                with urlopen(request, timeout=3) as response:
                    response.read()
            except OSError as error:
                print(f"Diffusion de transaction vers {peer_url} impossible : {error}")


def _append_node_creation(
    server: BlockchainHTTPServer, port: int, created_at: float
) -> tuple[Block | None, bool]:
    if server.server_port != 8080:
        raise ValueError("Seul le nœud A peut inscrire une création de nœud.")
    node_id = server.node_id
    host = urlsplit(node_id).hostname or "127.0.0.1"
    name = _node_name(port)
    block_data = {
        "type": "node_created",
        "operation": "node_created",
        "node_id": node_id,
        "name": name,
        "host": host,
        "port": port,
        "address": f"{host}:{port}",
        "created_at": created_at,
        "created_at_source": "server_process_start",
        "description": f"Création de {name} ({port}) dans le réseau P2P.",
    }
    with server.chain_lock:
        if _node_creation_record(server.chain, port, node_id) is not None:
            return None, False
        previous_length = len(server.chain.chain)
        try:
            block = server.chain.add_block(block_data)
            save_blockchain(server.chain)
        except (OSError, ValueError):
            del server.chain.chain[previous_length:]
            raise
    server.broadcast_block(block.to_dict())
    return block, True


class BlockchainRequestHandler(BaseHTTPRequestHandler):
    server: BlockchainHTTPServer

    def log_message(self, format_string: str, *args: Any) -> None:
        print(f"{self.address_string()} - {format_string % args}")

    def _send_json(self, status: int, payload: dict[str, Any], headers: dict[str, str] | None = None) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        for name, value in (headers or {}).items():
            self.send_header(name, value)
        self.end_headers()
        self.wfile.write(body)

    def _send_redirect(self, location: str) -> None:
        self.send_response(302)
        self.send_header("Location", location)
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", "0")
        self.end_headers()

    def _session_user(self) -> dict[str, Any] | None:
        cookie = self.headers.get("Cookie", "")
        token = next((part.strip().split("=", 1)[1] for part in cookie.split(";")
                      if part.strip().startswith("strate_session=")), "")
        if not token:
            return None
        with sqlite3.connect(ACCOUNT_DB_FILE) as db:
            db.row_factory = sqlite3.Row
            row = db.execute("SELECT users.id, users.email, users.wallet_address, users.role, users.wallet_verified FROM sessions JOIN users ON users.id=sessions.user_id WHERE sessions.token_hash=? AND sessions.expires_at>?", (session_hash(token), int(time.time()))).fetchone()
        return dict(row) if row else None

    def _require_user(self) -> dict[str, Any] | None:
        user = self._session_user()
        if user is None:
            self._send_json(401, {"error": "Connectez-vous pour continuer."})
        return user

    def _require_admin(self) -> dict[str, Any] | None:
        user = self._require_user()
        if user is not None and user["role"] != "admin":
            self._send_json(403, {"error": "Accès réservé aux administrateurs."})
            return None
        return user

    def _require_verified_wallet(
        self, user: dict[str, Any]
    ) -> dict[str, Any] | None:
        if not user.get("wallet_address") or not user.get("wallet_verified"):
            self._send_json(
                409,
                {"error": "Associez et vérifiez un portefeuille pour continuer."},
            )
            return None
        return user

    def _create_session(self, user_id: int) -> str:
        token = secrets.token_urlsafe(32)
        with sqlite3.connect(ACCOUNT_DB_FILE) as db:
            db.execute("INSERT INTO sessions(token_hash,user_id,expires_at) VALUES(?,?,?)", (session_hash(token), user_id, int(time.time()) + 30 * 24 * 3600))
        return token

    def _read_json_body(self) -> dict[str, Any] | None:
        try:
            size = int(self.headers.get("Content-Length", "-1"))
        except ValueError:
            size = -1
        if size <= 0 or size > MAX_REQUEST_BYTES:
            self._send_json(413, {"error": "Taille de requête invalide."})
            return None
        try:
            payload = json.loads(self.rfile.read(size))
        except (json.JSONDecodeError, UnicodeDecodeError):
            self._send_json(400, {"error": "Le corps doit contenir un objet JSON valide."})
            return None
        if not isinstance(payload, dict):
            self._send_json(400, {"error": "Le corps doit être un objet JSON."})
            return None
        return payload

    def _accept_transaction(self, transaction: dict[str, Any], broadcast: bool) -> None:
        try:
            normalized = normalize_transaction(transaction)
            candidate = {**normalized, "public_key": transaction.get("public_key"),
                         "signature": transaction.get("signature")}
            if not verify_transaction(candidate):
                raise ValueError("La signature du portefeuille est invalide.")
            with self.server.chain_lock:
                balances = replay_balances(self.server.chain.chain)
                known = {json.dumps(tx, sort_keys=True) for tx in self.server.mempool}
                key = json.dumps(candidate, sort_keys=True)
                if key in known:
                    self._send_json(409, {"error": "Cette transaction est déjà en attente."})
                    return
                if len(self.server.mempool) >= MAX_MEMPOOL_TRANSACTIONS:
                    self._send_json(429, {"error": "La mempool a atteint sa capacité maximale."})
                    return
                for pending in self.server.mempool:
                    apply_transaction(balances, pending)
                apply_transaction(balances, candidate)
                self.server.mempool.append(candidate)
                try:
                    save_mempool(self.server.mempool)
                except OSError:
                    self.server.mempool.pop()
                    raise
                self._send_json(202, {"transaction": candidate, "pending_count": len(self.server.mempool)})
        except (ValueError, TypeError, OSError) as error:
            self._send_json(400 if not isinstance(error, OSError) else 500, {"error": str(error)})
            return
        if broadcast:
            self.server.broadcast_transaction(candidate)

    def _send_static_file(self, file_path: Path) -> None:
        try:
            body = file_path.read_bytes()
        except OSError:
            self.send_error(404)
            return
        content_type = "text/javascript" if file_path.suffix == ".js" else None
        if content_type is None:
            import mimetypes

            content_type = mimetypes.guess_type(file_path.name)[0] or "application/octet-stream"
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _is_authorized_peer(self) -> bool:
        if not self.server.peer_token:
            return False
        try:
            remote_ip = str(ipaddress.ip_address(self.client_address[0]))
        except ValueError:
            return False
        return (
            remote_ip in self.server.peer_ips
            and hmac.compare_digest(
                self.headers.get("X-Blockchain-Token", ""),
                self.server.peer_token,
            )
        )

    def _broadcast_block(self, block_data: dict[str, Any]) -> None:
        self.server.broadcast_block(block_data)

    def do_GET(self) -> None:
        request_url = urlsplit(self.path)
        path = unquote(request_url.path)
        if path == "/api/simulation/status":
            if not SIMULATION_MODE:
                self._send_json(404, {"error": "Route inconnue."})
                return
            self._send_json(200, {"simulation": True})
            return
        if path == "/api/auth/me":
            user = self._session_user()
            self._send_json(200, {"user": user})
            return
        if path == "/api/wallet":
            user = self._require_user()
            if not user:
                return
            self._send_json(200, {
                "wallet_address": user["wallet_address"],
                "wallet_verified": bool(user["wallet_verified"]),
            })
            return
        if path == "/api/me/summary":
            user = self._require_user()
            if not user:
                return
            user = self._require_verified_wallet(user)
            if not user:
                return
            with self.server.chain_lock:
                balances = replay_balances(self.server.chain.chain)
                for pending in self.server.mempool:
                    try:
                        apply_transaction(balances, pending)
                    except (ValueError, TypeError):
                        continue
                personal = _personal_transaction_records(
                    self.server.chain, self.server.mempool, user["wallet_address"]
                )
                wallet_balances = {
                    currency: format(amount, ".2f")
                    for (currency, address), amount in sorted(balances.items())
                    if address == user["wallet_address"] and not currency.startswith("__")
                }
            self._send_json(200, {
                "wallet_address": user["wallet_address"],
                "balances": wallet_balances,
                "transaction_count": len(personal),
                "confirmed_count": sum(
                    transaction["status"] == "confirmed" for transaction in personal
                ),
                "pending_count": sum(
                    transaction["status"] == "pending" for transaction in personal
                ),
                "recent_transactions": personal[:5],
            })
            return
        if path == "/api/me/transactions":
            user = self._require_user()
            if not user:
                return
            user = self._require_verified_wallet(user)
            if not user:
                return
            query = parse_qs(request_url.query)
            try:
                limit = _explorer_page_limit(query)
                cursor_value = query.get("cursor", ["0"])[0]
                if not re.fullmatch(r"\d+", cursor_value):
                    raise ValueError("Le paramètre cursor est invalide.")
                offset = int(cursor_value)
            except ValueError as error:
                self._send_json(400, {"error": str(error)})
                return
            with self.server.chain_lock:
                records = _personal_transaction_records(
                    self.server.chain, self.server.mempool, user["wallet_address"]
                )
                transactions = records[offset:offset + limit]
                next_cursor = (
                    str(offset + limit) if offset + limit < len(records) else None
                )
            self._send_json(200, {
                "transactions": transactions,
                "next_cursor": next_cursor,
            })
            return
        if path.startswith("/api/me/transactions/"):
            user = self._require_user()
            if not user:
                return
            user = self._require_verified_wallet(user)
            if not user:
                return
            txid = path.removeprefix("/api/me/transactions/")
            if not _is_hex(txid, 64):
                self._send_json(404, {"error": "Transaction introuvable."})
                return
            with self.server.chain_lock:
                transaction = next(
                    (
                        record for record in _personal_transaction_records(
                            self.server.chain,
                            self.server.mempool,
                            user["wallet_address"],
                        )
                        if record["txid"] == txid.lower()
                    ),
                    None,
                )
            if transaction is None:
                self._send_json(404, {"error": "Transaction introuvable."})
                return
            self._send_json(200, {"transaction": transaction})
            return
        if path == "/api/admin/users":
            if self._require_admin() is None:
                return
            with sqlite3.connect(ACCOUNT_DB_FILE) as db:
                db.row_factory = sqlite3.Row
                users = db.execute(
                    "SELECT id, email, wallet_address, created_at, role "
                    "FROM users ORDER BY id"
                ).fetchall()
            self._send_json(200, {"users": [dict(user) for user in users]})
            return
        if path == "/api/explorer/summary":
            with self.server.chain_lock:
                chain = self.server.chain
                transactions = _transaction_records(chain)
                latest_block = (
                    _public_block_summary(chain, len(chain.chain) - 1)
                    if chain.chain else None
                )
                self._send_json(200, {
                    "block_count": len(chain.chain),
                    "transaction_count": len(transactions),
                    "latest_block": latest_block,
                    "valid": chain.is_valid(),
                    "difficulty": chain.difficulty,
                })
            return
        if path == "/api/explorer/nodes":
            self._send_json(200, _explorer_nodes(self.server))
            return
        if path == "/api/explorer/blocks":
            query = parse_qs(request_url.query)
            try:
                limit = _explorer_page_limit(query)
                before_values = query.get("before")
                before = int(before_values[0]) if before_values else None
                if before is not None and before < 0:
                    raise ValueError("Le paramètre before doit être positif.")
            except ValueError as error:
                self._send_json(400, {"error": str(error)})
                return
            with self.server.chain_lock:
                chain = self.server.chain
                positions = [
                    position
                    for position, block in reversed(list(enumerate(chain.chain)))
                    if before is None or block.index < before
                ]
                has_more = len(positions) > limit
                selected = positions[:limit]
                blocks = [_public_block_summary(chain, position) for position in selected]
                next_before = (
                    chain.chain[selected[-1]].index if has_more and selected else None
                )
            self._send_json(200, {"blocks": blocks, "next_before": next_before})
            return
        if path == "/api/explorer/transactions":
            query = parse_qs(request_url.query)
            try:
                limit = _explorer_page_limit(query)
                cursor_value = query.get("cursor", [None])[0]
                cursor = None
                if cursor_value is not None:
                    if not re.fullmatch(r"\d+:\d+", cursor_value):
                        raise ValueError("Le paramètre cursor est invalide.")
                    cursor = tuple(int(part) for part in cursor_value.split(":"))
            except ValueError as error:
                self._send_json(400, {"error": str(error)})
                return
            with self.server.chain_lock:
                records = _transaction_records(self.server.chain)
                records.sort(
                    key=lambda record: (
                        record["block_index"],
                        record["transaction_index"],
                    ),
                    reverse=True,
                )
                if cursor is not None:
                    records = [
                        record for record in records
                        if (
                            record["block_index"],
                            record["transaction_index"],
                        ) < cursor
                    ]
                has_more = len(records) > limit
                transactions = records[:limit]
                next_cursor = (
                    f"{transactions[-1]['block_index']}:{transactions[-1]['transaction_index']}"
                    if has_more and transactions else None
                )
            self._send_json(200, {
                "transactions": transactions,
                "next_cursor": next_cursor,
            })
            return
        if path == "/api/explorer/search":
            query_value = parse_qs(request_url.query).get("q", [""])[0].strip()
            if not query_value or len(query_value) > 256:
                self._send_json(400, {"error": "La recherche doit contenir entre 1 et 256 caractères."})
                return
            matches: list[dict[str, Any]] = []
            with self.server.chain_lock:
                chain = self.server.chain
                if query_value.isdecimal():
                    index = int(query_value)
                    for position, block in enumerate(chain.chain):
                        if block.index == index:
                            matches.append({
                                "kind": "block",
                                "id": str(block.index),
                                "label": f"Bloc {block.index}",
                                "hash": block.hash,
                            })
                            break
                if _is_hex(query_value, 64):
                    lowered = query_value.lower()
                    for block in chain.chain:
                        if block.hash.lower() == lowered:
                            matches.append({
                                "kind": "block",
                                "id": str(block.index),
                                "label": f"Bloc {block.index}",
                                "hash": block.hash,
                            })
                    for transaction in _transaction_records(chain):
                        if transaction["txid"] == lowered:
                            matches.append({
                                "kind": "transaction",
                                "id": transaction["txid"],
                                "label": f"Transaction · bloc {transaction['block_index']}",
                                "block_index": transaction["block_index"],
                            })
            self._send_json(200, {"matches": matches})
            return
        if path.startswith("/api/explorer/blocks/"):
            identifier = path.removeprefix("/api/explorer/blocks/")
            with self.server.chain_lock:
                chain = self.server.chain
                position = None
                if re.fullmatch(r"\d+", identifier):
                    index = int(identifier)
                    position = next(
                        (i for i, block in enumerate(chain.chain) if block.index == index),
                        None,
                    )
                elif _is_hex(identifier, 64):
                    lowered = identifier.lower()
                    position = next(
                        (
                            i for i, block in enumerate(chain.chain)
                            if block.hash.lower() == lowered
                        ),
                        None,
                    )
                if position is None:
                    self._send_json(404, {"error": "Bloc introuvable."})
                    return
                block = _public_block_payload(chain, position)
                transactions = [
                    record for record in _transaction_records(chain)
                    if record["block_index"] == block["index"]
                ]
                self._send_json(200, {
                    "block": block,
                    "transactions": transactions,
                    "chain_valid": chain.is_valid(),
                })
            return
        if path.startswith("/api/explorer/transactions/"):
            txid = path.removeprefix("/api/explorer/transactions/")
            if not _is_hex(txid, 64):
                self._send_json(404, {"error": "Transaction introuvable."})
                return
            with self.server.chain_lock:
                transaction = next(
                    (
                        record for record in _transaction_records(self.server.chain)
                        if record["txid"] == txid.lower()
                    ),
                    None,
                )
            if transaction is None:
                self._send_json(404, {"error": "Transaction introuvable."})
                return
            self._send_json(200, {"transaction": transaction})
            return
        if path == "/api/state":
            with self.server.chain_lock:
                if self._is_authorized_peer():
                    chain = self.server.chain
                    payload = {
                        **chain.to_dict(),
                        "valid": chain.is_valid(),
                        "errors": chain.validate(),
                        "difficulty": chain.difficulty,
                        "total_work": chain.total_work(),
                        "mempool": list(self.server.mempool),
                        "pending_count": len(self.server.mempool),
                    }
                else:
                    payload = _public_chain_state(
                        self.server.chain, self.server.mempool
                    )
            self._send_json(200, payload)
            return

        if path == "/api/accounts":
            with self.server.chain_lock:
                balances = replay_balances(self.server.chain.chain)
                for pending in self.server.mempool:
                    try:
                        apply_transaction(balances, pending)
                    except (ValueError, TypeError):
                        continue
            self._send_json(200, {
                "accounts": [
                    {"address": address, "currency": currency, "balance": format(amount, ".2f")}
                    for (currency, address), amount in sorted(balances.items())
                    if not currency.startswith("__")
                ]
            })
            return

        if path == "/api/nodes":
            if self._require_admin() is None:
                return
            with self.server.chain_lock:
                chain = self.server.chain
                local_id = self.server.node_id
                local_host = urlsplit(local_id).hostname or "127.0.0.1"
                local_node = {
                    "id": local_id,
                    "name": f"Nœud local · {self.server.server_port}",
                    "address": f"{local_host}:{self.server.server_port}",
                    "host": local_host,
                    "port": self.server.server_port,
                    "role": "local",
                    "status": "online",
                    "valid": chain.is_valid(),
                    "block_count": len(chain),
                    "tip_hash": chain.last_block.hash if chain.chain else None,
                    "pending_count": len(self.server.mempool),
                    "difficulty": chain.difficulty,
                    "created_at": (
                        _node_creation_record(chain, self.server.server_port, local_id) or {}
                    ).get("created_at"),
                    "error": None,
                }

            nodes = [local_node]
            links = []
            for peer_url in self.server.peer_urls:
                peer = _peer_node_summary(peer_url)
                if peer["id"] == local_id:
                    continue
                nodes.append(peer)
                links.append({
                    "source": local_id,
                    "target": peer["id"],
                    "status": peer["status"],
                })

            self._send_json(
                200,
                {
                    "local_id": local_id,
                    "simulation_mode": SIMULATION_MODE,
                    "p2p_enabled": bool(self.server.peer_token and links),
                    "configured_peer_count": len(links),
                    "nodes": nodes,
                    "links": links,
                },
            )
            return

        if path == "/api/node-state":
            node_id = parse_qs(request_url.query).get("node_id", [""])[0].rstrip("/")
            if node_id == self.server.node_id:
                with self.server.chain_lock:
                    payload = _public_chain_state(
                        self.server.chain, self.server.mempool
                    )
                self._send_json(200, payload)
                return

            if node_id not in self.server.peer_urls:
                self._send_json(400, {"error": "Ce nœud n’est pas configuré comme pair."})
                return

            try:
                with urlopen(f"{node_id}/api/state", timeout=3.0) as response:
                    payload = json.load(response)
            except (OSError, ValueError):
                self._send_json(502, {"error": "Impossible de charger la chaîne du pair."})
                return

            if not isinstance(payload, dict) or not isinstance(payload.get("chain"), list):
                self._send_json(502, {"error": "Le pair a renvoyé une chaîne invalide."})
                return
            self._send_json(200, _safe_remote_state(payload))
            return

        if path in {"/", "/index.html"}:
            self._send_redirect("/explorer")
            return
        if path in {"/dashboard", "/dashboard.html", "/map"}:
            user = self._session_user()
            graph_view = parse_qs(request_url.query).get("view") == ["graph"]
            if (
                user is not None
                and user["role"] == "admin"
                and (path == "/map" or graph_view)
            ):
                self._send_redirect("/legacy-dashboard?view=graph")
            elif user is None:
                self._send_redirect("/explorer")
            elif user["role"] == "admin":
                self._send_redirect("/admin")
            else:
                self._send_redirect("/user")
            return
        if path in {"/user", "/user.html"}:
            if self._session_user() is None:
                self._send_redirect("/explorer?login=1&next=/user")
                return
            self._send_static_file(PROJECT_ROOT / "user.html")
            return
        if path in ADMIN_PAGE_FILES:
            user = self._session_user()
            if user is None:
                destination = "/admin" if path == "/admin.html" else path
                query = urlencode({"login": "1", "next": destination})
                self._send_redirect(f"/explorer?{query}")
                return
            if user["role"] != "admin":
                self.send_error(403, "Accès réservé aux administrateurs.")
                return
            self._send_static_file(PROJECT_ROOT / ADMIN_PAGE_FILES[path])
            return
        if path == "/legacy-dashboard":
            user = self._session_user()
            if user is None:
                self._send_redirect("/explorer?login=1&next=/admin")
                return
            if user["role"] != "admin":
                self.send_error(403, "Accès réservé aux administrateurs.")
                return
            self._send_static_file(PROJECT_ROOT / "dashboard.html")
            return
        if path == "/explorer" or path == "/explorer.html" or path.startswith(
            ("/explorer/blocks/", "/explorer/transactions/")
        ):
            self._send_static_file(PROJECT_ROOT / "explorer.html")
            return
        if path == "/home.css":
            self._send_static_file(PROJECT_ROOT / "home.css")
            return
        if path == "/home.js":
            self._send_static_file(PROJECT_ROOT / "home.js")
            return
        if path == "/styles.css":
            self._send_static_file(PROJECT_ROOT / "styles.css")
            return
        if path == "/app.js":
            self._send_static_file(PROJECT_ROOT / "app.js")
            return
        if path == "/explorer.js":
            self._send_static_file(PROJECT_ROOT / "explorer.js")
            return
        if path == "/user.js":
            self._send_static_file(PROJECT_ROOT / "user.js")
            return
        if path in ADMIN_SCRIPT_FILES:
            self._send_static_file(PROJECT_ROOT / ADMIN_SCRIPT_FILES[path])
            return
        if path == "/auth.js":
            self._send_static_file(PROJECT_ROOT / "auth.js")
            return
        if path == "/auth-navigation.js":
            self._send_static_file(PROJECT_ROOT / "auth-navigation.js")
            return
        if path.startswith("/assets/"):
            asset = (ASSETS_ROOT / path.removeprefix("/assets/")).resolve()
            if asset.is_relative_to(ASSETS_ROOT.resolve()) and asset.is_file():
                self._send_static_file(asset)
                return
        if path == "/api/health":
            self._send_json(200, {"status": "ok"})
            return
        self.send_error(404)

    def do_POST(self) -> None:
        path = urlsplit(self.path).path

        if path in {"/api/auth/register", "/api/auth/login"}:
            payload = self._read_json_body()
            if payload is None:
                return
            email = payload.get("email")
            password = payload.get("password")
            if not isinstance(email, str) or len(email.strip()) > 254 or "@" not in email:
                self._send_json(400, {"error": "Saisissez une adresse e-mail valide."})
                return
            if not isinstance(password, str) or len(password) < 10 or len(password) > 256:
                self._send_json(400, {"error": "Le mot de passe doit contenir entre 10 et 256 caractères."})
                return
            normalized_email = email.strip().lower()
            try:
                with sqlite3.connect(ACCOUNT_DB_FILE) as db:
                    db.row_factory = sqlite3.Row
                    user = db.execute("SELECT * FROM users WHERE email=?", (normalized_email,)).fetchone()
                    if path.endswith("/register"):
                        if user:
                            self._send_json(409, {"error": "Cette adresse e-mail possède déjà un compte."})
                            return
                        salt, hashed = password_record(password)
                        cursor = db.execute("INSERT INTO users(email,password_hash,password_salt,created_at) VALUES(?,?,?,?)", (normalized_email, hashed, salt, int(time.time())))
                        user_id = cursor.lastrowid
                        user_email = normalized_email
                        wallet_address = None
                        wallet_verified = 0
                    else:
                        if not user:
                            self._send_json(401, {"error": "Adresse e-mail ou mot de passe incorrect."})
                            return
                        _, expected = password_record(password, user["password_salt"])
                        if not hmac.compare_digest(expected, user["password_hash"]):
                            self._send_json(401, {"error": "Adresse e-mail ou mot de passe incorrect."})
                            return
                        user_id, user_email, wallet_address = user["id"], user["email"], user["wallet_address"]
                        wallet_verified = user["wallet_verified"]
                token = self._create_session(user_id)
                self._send_json(200 if path.endswith("/login") else 201,
                    {"user": {"id": user_id, "email": user_email, "wallet_address": wallet_address, "wallet_verified": bool(wallet_verified), "role": "user" if path.endswith("/register") else user["role"]}},
                    {"Set-Cookie": f"strate_session={token}; Path=/; HttpOnly; SameSite=Strict; Max-Age={30 * 24 * 3600}"})
            except sqlite3.Error:
                self._send_json(500, {"error": "Impossible d’enregistrer le compte dans la base locale."})
            return

        if path == "/api/auth/logout":
            user = self._session_user()
            cookie = self.headers.get("Cookie", "")
            token = next((part.strip().split("=", 1)[1] for part in cookie.split(";") if part.strip().startswith("strate_session=")), "")
            if token:
                with sqlite3.connect(ACCOUNT_DB_FILE) as db:
                    db.execute("DELETE FROM sessions WHERE token_hash=?", (session_hash(token),))
            self._send_json(200, {"logged_out": True}, {"Set-Cookie": "strate_session=; Path=/; HttpOnly; SameSite=Strict; Max-Age=0"})
            return

        if path == "/api/wallet":
            user = self._require_user()
            if not user:
                return
            payload = self._read_json_body()
            if payload is None:
                return
            address = payload.get("address")
            if not isinstance(address, str) or len(address) != 64 or any(ch not in "0123456789abcdef" for ch in address.lower()):
                self._send_json(400, {"error": "Adresse de portefeuille invalide."})
                return
            address = address.lower()
            public_key = payload.get("public_key")
            proof = payload.get("proof")
            if (
                not isinstance(public_key, str)
                or not isinstance(proof, str)
                or not verify_wallet_ownership(
                    user["id"], address, public_key.lower(), proof.lower()
                )
            ):
                self._send_json(400, {"error": "La preuve de possession du portefeuille est invalide."})
                return
            with sqlite3.connect(ACCOUNT_DB_FILE) as db:
                try:
                    db.execute("UPDATE users SET wallet_address=?, wallet_verified=1 WHERE id=? AND (wallet_address IS NULL OR wallet_address=?)", (address, user["id"], address))
                except sqlite3.IntegrityError:
                    self._send_json(409, {"error": "Ce portefeuille est déjà associé à un autre compte."})
                    return
                saved = db.execute(
                    "SELECT wallet_address, wallet_verified FROM users WHERE id=?",
                    (user["id"],),
                ).fetchone()
            if not saved or saved[0] != address or not saved[1]:
                self._send_json(409, {"error": "Un autre portefeuille est déjà associé à ce compte."})
                return
            self._send_json(200, {
                "wallet_address": address,
                "wallet_verified": True,
            })
            return

        if path == "/api/me/transactions":
            user = self._require_user()
            if not user:
                return
            user = self._require_verified_wallet(user)
            if not user:
                return
            payload = self._read_json_body()
            if payload is None:
                return
            if any(
                field in payload
                for field in ("private_key", "private_jwk", "password", "password_hash")
            ):
                self._send_json(400, {"error": "Les données secrètes ne sont pas acceptées."})
                return
            if payload.get("sender") != user["wallet_address"]:
                self._send_json(403, {"error": "L’expéditeur ne correspond pas au portefeuille du compte."})
                return
            self._accept_transaction(payload, broadcast=True)
            return

        if path in {"/api/transactions", "/api/peer/transaction"}:
            peer_request = path == "/api/peer/transaction"
            if peer_request and not self._is_authorized_peer():
                self._send_json(403, {"error": "Pair non autorisé."})
                return
            payload = self._read_json_body()
            if payload is None:
                return
            transaction = payload.get("transaction") if peer_request else payload
            if not isinstance(transaction, dict):
                self._send_json(400, {"error": "Transaction absente."})
                return
            self._accept_transaction(transaction, broadcast=not peer_request)
            return

        if path == "/api/transactions/prepare":
            payload = self._read_json_body()
            if payload is None:
                return
            public_key = payload.get("public_key")
            if not isinstance(public_key, str) or len(public_key) != 130:
                self._send_json(400, {"error": "Clé publique invalide."})
                return
            try:
                transaction = normalize_transaction(payload)
                address = hashlib.sha256(bytes.fromhex(public_key)).hexdigest()
            except (ValueError, TypeError) as error:
                self._send_json(400, {"error": str(error)})
                return
            if address != transaction["sender"]:
                self._send_json(400, {"error": "L'expéditeur ne correspond pas à la clé publique."})
                return
            self._send_json(200, {
                "transaction": transaction,
                "public_key": public_key,
                "message": signing_message(transaction, public_key),
            })
            return

        if path == "/api/nodes/register":
            try:
                is_local = ipaddress.ip_address(
                    self.client_address[0]
                ).is_loopback
            except ValueError:
                is_local = False
            if not is_local and not self._is_authorized_peer():
                self._send_json(403, {
                    "error": "Enregistrement des nœuds réservé au coordinateur local."
                })
                return

            content_length = self.headers.get("Content-Length")
            try:
                size = int(content_length) if content_length is not None else -1
            except ValueError:
                size = -1
            if size <= 0 or size > MAX_REQUEST_BYTES:
                self._send_json(413, {"error": "Taille de requête invalide."})
                return

            try:
                payload = json.loads(self.rfile.read(size))
                if not isinstance(payload, dict):
                    raise ValueError("Objet JSON attendu.")
                port = payload.get("port")
                node_id = payload.get("node_id")
                created_at = payload.get("created_at")
                parsed_node = urlsplit(node_id) if isinstance(node_id, str) else None
                node_host = parsed_node.hostname if parsed_node else None
                if node_host is not None:
                    node_ip = ipaddress.ip_address(node_host)
                    if node_ip.version != 4:
                        raise ValueError("IPv4 uniquement")
                    if not is_local and node_host != self.client_address[0]:
                        raise ValueError("Adresse annoncée différente de l'adresse réseau source.")
                if (
                    type(port) is not int
                    or not 1 <= port <= 65535
                    or not isinstance(node_id, str)
                    or parsed_node is None
                    or parsed_node.scheme != "http"
                    or parsed_node.path not in ("", "/")
                    or parsed_node.port != port
                    or node_host is None
                    or type(created_at) not in (int, float)
                    or not math.isfinite(created_at)
                    or created_at <= 0
                ):
                    raise ValueError("Identité ou horodatage invalide.")
            except (json.JSONDecodeError, UnicodeDecodeError, TypeError, ValueError):
                self._send_json(400, {"error": "Données de création du nœud invalides."})
                return

            with self.server.chain_lock:
                existing = _node_creation_record(self.server.chain, port, node_id)
                if existing is not None:
                    self._send_json(200, {
                        "registered": False,
                        "already_registered": True,
                        "node_id": node_id,
                        "created_at": existing.get("created_at"),
                    })
                    return

                name = _node_name(port)
                block_data = {
                    "type": "node_created",
                    "operation": "node_created",
                    "node_id": node_id,
                    "name": name,
                    "host": node_host,
                    "port": port,
                    "address": f"{node_host}:{port}",
                    "created_at": created_at,
                    "created_at_source": payload.get(
                        "created_at_source", "server_process_start"
                    ),
                    "description": f"Création de {name} ({port}) dans le réseau P2P.",
                }
                previous_length = len(self.server.chain.chain)
                try:
                    block = self.server.chain.add_block(block_data)
                    save_blockchain(self.server.chain)
                except (OSError, ValueError) as error:
                    del self.server.chain.chain[previous_length:]
                    self._send_json(500, {
                        "error": f"Événement de création non enregistré : {error}"
                    })
                    return

            self.server.broadcast_block(block.to_dict())
            self._send_json(201, {
                "registered": True,
                "node_id": node_id,
                "created_at": created_at,
                "block": block.to_dict(),
            })
            return

        if path == "/api/peer/block":
            if not self._is_authorized_peer():
                self._send_json(403, {"error": "Pair non autorise."})
                return

            content_length = self.headers.get("Content-Length")
            try:
                size = int(content_length) if content_length is not None else -1
            except ValueError:
                size = -1

            if size <= 0 or size > MAX_REQUEST_BYTES:
                self._send_json(413, {"error": "Taille du bloc invalide."})
                return

            try:
                payload = json.loads(self.rfile.read(size))
                if not isinstance(payload, dict) or not isinstance(payload.get("block"), dict):
                    raise ValueError("Bloc absent.")
                incoming_block = Block.from_dict(payload["block"])
            except (json.JSONDecodeError, UnicodeDecodeError, KeyError, TypeError, ValueError):
                self._send_json(400, {"error": "Bloc JSON invalide."})
                return

            with self.server.chain_lock:
                if not accept_block(self.server.chain, incoming_block):
                    self._send_json(
                        409,
                        {"accepted": False, "error": "Bloc invalide ou deja connu."},
                    )
                    return

                try:
                    save_blockchain(self.server.chain)
                except OSError as error:
                    self.server.chain.chain.pop()
                    self._send_json(
                        500,
                        {"accepted": False, "error": f"Enregistrement impossible : {error}"},
                    )
                    return

                included = transactions_in_block(incoming_block.data)
                if included:
                    included_messages = {
                        signing_message(normalize_transaction(tx), tx["public_key"])
                        for tx in included if "public_key" in tx and "signature" in tx
                    }
                    remaining_transactions = [
                        tx for tx in self.server.mempool
                        if signing_message(normalize_transaction(tx), tx["public_key"]) not in included_messages
                    ]
                    self.server.mempool = sanitize_mempool(
                        self.server.chain, remaining_transactions
                    )
                    try:
                        save_mempool(self.server.mempool)
                    except OSError as error:
                        print(f"Mempool locale non nettoyée après réception d'un bloc : {error}")

            self._send_json(201, {
                "accepted": True,
                "index": incoming_block.index,
            })
            return

        if path == "/api/sync":
            try:
                is_local = ipaddress.ip_address(
                    self.client_address[0]
                ).is_loopback
            except ValueError:
                is_local = False

            if not is_local:
                self._send_json(403, {
                    "error": "Synchronisation locale uniquement."
                })
                return

            try:
                changed = synchronize_node(self.server)
            except OSError as error:
                self._send_json(500, {
                    "error": f"Synchronisation non enregistree : {error}"
                })
                return

            self._send_json(200, {
                "synchronized": changed,
                "peer_count": len(self.server.peer_urls),
                "block_count": len(self.server.chain),
            })
            return
        if path == "/api/mine":
            if self._require_admin() is None:
                return
            with self.server.chain_lock:
                if not self.server.mempool:
                    self._send_json(409, {"error": "La mempool est vide."})
                    return

                pending = list(self.server.mempool)
                previous_length = len(self.server.chain.chain)
                try:
                    block = self.server.chain.add_block(
                        {"type": "transaction_batch", "transactions": pending}
                    )
                    replay_balances(self.server.chain.chain)
                    save_blockchain(self.server.chain)
                except ValueError as error:
                    del self.server.chain.chain[previous_length:]
                    self._send_json(400, {"error": str(error)})
                    return
                except OSError as error:
                    del self.server.chain.chain[previous_length:]
                    self._send_json(
                        500,
                        {"error": f"Impossible d’enregistrer le bloc miné : {error}"},
                    )
                    return

                self.server.mempool.clear()
                try:
                    save_mempool(self.server.mempool)
                except OSError as error:
                    # The block is durable; preserve the mined result and report
                    # that only the redundant pending-file cleanup failed.
                    print(f"Mempool minée mais non nettoyée : {error}")
                self._send_json(
                    201,
                    {
                        "block": block.to_dict(),
                        "transactions_mined": len(pending),
                    },
                )
            self._broadcast_block(block.to_dict())
            return

        self._send_json(404, {"error": "Route inconnue."})


def ensure_node_creation_record(server: BlockchainHTTPServer) -> bool:
    """Inscrit une création une seule fois dans la chaîne coordonnée par A."""
    if SIMULATION_MODE:
        return False
    with server.chain_lock:
        if _node_creation_record(server.chain, server.server_port, server.node_id) is not None:
            return True

    if server.node_id == server.coordinator_url:
        try:
            _append_node_creation(server, server.server_port, server.node_created_at)
            return True
        except (OSError, ValueError) as error:
            print(f"Création du nœud A non inscrite : {error}")
            return False

    payload = {
        "node_id": server.node_id,
        "port": server.server_port,
        "created_at": server.node_created_at,
        "created_at_source": "server_process_start",
    }
    request = Request(
        f"{server.coordinator_url}/api/nodes/register",
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "X-Blockchain-Token": server.peer_token,
        },
        method="POST",
    )
    try:
        with urlopen(request, timeout=3) as response:
            result = json.load(response)
        if result.get("registered") or result.get("already_registered"):
            synchronize_node(server)
            return True
    except (OSError, ValueError, TypeError) as error:
        print(f"Inscription du nœud {server.server_port} différée : {error}")
    return False


def synchronize_node(server: BlockchainHTTPServer) -> bool:
    """Recupere et adopte une meilleure chaine valide depuis les pairs."""
    if not server.peer_token or not server.peer_urls:
        return False

    with server.chain_lock:
        candidate = copy.deepcopy(server.chain)

    synchronize_from_peers(
        candidate, server.peer_urls, peer_token=server.peer_token
    )

    with server.chain_lock:
        if not is_better_chain(server.chain, candidate):
            changed = False
        else:
            previous_chain = server.chain
            server.chain = candidate
            try:
                save_blockchain(server.chain)
            except OSError:
                server.chain = previous_chain
                raise
            changed = True
    _synchronize_mempool(server)
    return changed


def _synchronize_mempool(server: BlockchainHTTPServer) -> None:
    """Merge signed pending transactions from peers after reconnecting."""
    peer_transactions: list[dict[str, Any]] = []
    for peer_url in server.peer_urls:
        try:
            request = Request(
                f"{peer_url}/api/state",
                headers={"X-Blockchain-Token": server.peer_token},
            )
            with urlopen(request, timeout=3) as response:
                payload = json.load(response)
            pending = payload.get("mempool", []) if isinstance(payload, dict) else []
            if isinstance(pending, list):
                peer_transactions.extend(tx for tx in pending if isinstance(tx, dict))
        except (OSError, ValueError, TypeError):
            continue

    with server.chain_lock:
        merged = sanitize_mempool(server.chain, server.mempool)
        balances = replay_balances(server.chain.chain)
        for transaction in merged:
            apply_transaction(balances, transaction)
        known = {json.dumps(tx, sort_keys=True) for tx in merged}
        for transaction in peer_transactions:
            key = json.dumps(transaction, sort_keys=True)
            if key in known:
                continue
            try:
                apply_transaction(balances, transaction)
            except (ValueError, TypeError):
                continue
            merged.append(transaction)
            known.add(key)
        if merged != server.mempool:
            server.mempool = merged
            save_mempool(merged)


def _periodic_sync(server: BlockchainHTTPServer, stop_event: threading.Event) -> None:
    """Verifie les pairs toutes les 15 secondes."""
    while not stop_event.wait(15):
        try:
            ensure_node_creation_record(server)
            if synchronize_node(server):
                print(f"Synchronisation P2P effectuee : {len(server.chain)} blocs.")
        except OSError as error:
            print(f"Synchronisation P2P non enregistree : {error}")


def main() -> None:
    parser = argparse.ArgumentParser(description="Serveur de démonstration blockchain.")
    subparsers = parser.add_subparsers(dest="command")
    promote_parser = subparsers.add_parser(
        "promote-admin", help="Promouvoir un compte existant en administrateur."
    )
    promote_parser.add_argument("email", help="Adresse e-mail du compte existant.")
    args = parser.parse_args()
    if args.command == "promote-admin":
        initialize_account_db()
        try:
            promote_user_to_admin(args.email)
        except ValueError as error:
            parser.error(str(error))
        print("Le compte existant a été promu administrateur.")
        return

    port = int(os.environ.get("BLOCKCHAIN_PORT", "8080"))
    host = os.environ.get("BLOCKCHAIN_HOST", "127.0.0.1")
    _validate_simulation_server_configuration((host, port))
    chain = load_blockchain()
    server = BlockchainHTTPServer((host, port), chain)

    print(f"Blockchain locale : http://localhost:{port}/")
    print(f"Chaine chargee : {len(chain)} bloc(s), valide={chain.is_valid()}")
    print(f"Pairs P2P configures : {len(server.peer_urls)}")

    if server.peer_urls and not server.peer_token:
        print("P2P inactif : BLOCKCHAIN_PEER_TOKEN non configure.")

    stop_event = threading.Event()
    ensure_node_creation_record(server)
    if server.server_port != 8080 and server.peer_urls and server.peer_token:
        synchronize_node(server)
    if server.peer_urls and server.peer_token:
        sync_thread = threading.Thread(
            target=_periodic_sync,
            args=(server, stop_event),
            daemon=True,
        )
        sync_thread.start()

    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\\nArret du serveur.")
    finally:
        stop_event.set()
        server.server_close()


if __name__ == "__main__":
    main()
