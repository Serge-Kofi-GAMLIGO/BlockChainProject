"""Local HTTP API and dashboard for the finance blockchain."""

from __future__ import annotations

import copy
import hashlib
import hmac
import ipaddress
import json
import math
import os
import secrets
import sqlite3
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from decimal import Decimal
from urllib.parse import parse_qs, unquote, urlsplit
from urllib.request import Request, urlopen

from . import Blockchain
from .block import Block
from .blockchain import TRANSACTION_OPERATIONS
from .consensus import accept_block, is_better_chain, synchronize_from_peers
from .transactions import apply_transaction, normalize_transaction, replay_balances, signing_message, transactions_in_block, verify_transaction

PROJECT_ROOT = Path(__file__).resolve().parent.parent
ASSETS_ROOT = PROJECT_ROOT / "assets"
CHAIN_FILE = Path(
    os.environ.get(
        "BLOCKCHAIN_DATA_FILE",
        str(PROJECT_ROOT / "data" / "blockchain.json"),
    )
).expanduser().resolve()
MAX_REQUEST_BYTES = 16_384
MAX_MEMPOOL_TRANSACTIONS = 1_000
DEFAULT_MINING_DIFFICULTY = 2
MEMPOOL_FILE = Path(os.environ.get("BLOCKCHAIN_MEMPOOL_FILE", str(CHAIN_FILE.with_name(f"{CHAIN_FILE.stem}.mempool.json")))).expanduser().resolve()
ACCOUNT_DB_FILE = Path(os.environ.get("BLOCKCHAIN_ACCOUNT_DB", str(CHAIN_FILE.with_name("accounts.sqlite3")))).expanduser().resolve()


def initialize_account_db() -> None:
    ACCOUNT_DB_FILE.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(ACCOUNT_DB_FILE) as db:
        db.execute("PRAGMA foreign_keys = ON")
        db.execute("CREATE TABLE IF NOT EXISTS users (id INTEGER PRIMARY KEY, email TEXT NOT NULL UNIQUE COLLATE NOCASE, password_hash BLOB NOT NULL, password_salt BLOB NOT NULL, wallet_address TEXT UNIQUE, created_at INTEGER NOT NULL)")
        db.execute("CREATE TABLE IF NOT EXISTS sessions (token_hash TEXT PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE, expires_at INTEGER NOT NULL)")


def password_record(password: str, salt: bytes | None = None) -> tuple[bytes, bytes]:
    salt = salt or secrets.token_bytes(16)
    return salt, hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, 310_000)


def session_hash(token: str) -> str:
    return hashlib.sha256(token.encode("ascii")).hexdigest()


def load_mempool() -> list[dict[str, Any]]:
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
    if not CHAIN_FILE.exists():
        return Blockchain(difficulty=DEFAULT_MINING_DIFFICULTY)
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
        self.coordinator_url = os.environ.get(
            "BLOCKCHAIN_COORDINATOR_URL", "http://127.0.0.1:8080"
        ).rstrip("/")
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
            row = db.execute("SELECT users.id, users.email, users.wallet_address FROM sessions JOIN users ON users.id=sessions.user_id WHERE sessions.token_hash=? AND sessions.expires_at>?", (session_hash(token), int(time.time()))).fetchone()
        return dict(row) if row else None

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
        if path == "/api/auth/me":
            user = self._session_user()
            self._send_json(200, {"user": user})
            return
        if path == "/api/wallet":
            user = self._session_user()
            if not user:
                self._send_json(401, {"error": "Connectez-vous pour accéder au portefeuille."})
                return
            self._send_json(200, {"wallet_address": user["wallet_address"]})
            return
        if path == "/api/state":
            with self.server.chain_lock:
                chain = self.server.chain
                self._send_json(
                    200,
                    {
                        **chain.to_dict(),
                        "valid": chain.is_valid(),
                        "errors": chain.validate(),
                        "difficulty": chain.difficulty,
                        "total_work": chain.total_work(),
                        "mempool": list(self.server.mempool),
                        "pending_count": len(self.server.mempool),
                    },
                )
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
                self._send_json(200, payload)
                return

            if node_id not in self.server.peer_urls:
                self._send_json(400, {"error": "Ce nœud n’est pas configuré comme pair."})
                return

            try:
                with urlopen(f"{node_id}/api/state", timeout=3.0) as response:
                    payload = json.load(response)
            except (OSError, ValueError) as error:
                self._send_json(502, {"error": f"Impossible de charger la chaîne du pair : {error}"})
                return

            if not isinstance(payload, dict) or not isinstance(payload.get("chain"), list):
                self._send_json(502, {"error": "Le pair a renvoyé une chaîne invalide."})
                return
            self._send_json(200, payload)
            return

        if path in {"/", "/index.html"}:
            self._send_redirect("/dashboard")
            return
        if path in {"/dashboard", "/dashboard.html", "/map"}:
            self._send_static_file(PROJECT_ROOT / "dashboard.html")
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
                    else:
                        if not user:
                            self._send_json(401, {"error": "Adresse e-mail ou mot de passe incorrect."})
                            return
                        _, expected = password_record(password, user["password_salt"])
                        if not hmac.compare_digest(expected, user["password_hash"]):
                            self._send_json(401, {"error": "Adresse e-mail ou mot de passe incorrect."})
                            return
                        user_id, user_email, wallet_address = user["id"], user["email"], user["wallet_address"]
                token = self._create_session(user_id)
                self._send_json(200 if path.endswith("/login") else 201,
                    {"user": {"id": user_id, "email": user_email, "wallet_address": wallet_address}},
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
            user = self._session_user()
            if not user:
                self._send_json(401, {"error": "Connectez-vous pour accéder au portefeuille."})
                return
            payload = self._read_json_body()
            if payload is None:
                return
            address = payload.get("address")
            if not isinstance(address, str) or len(address) != 64 or any(ch not in "0123456789abcdef" for ch in address.lower()):
                self._send_json(400, {"error": "Adresse de portefeuille invalide."})
                return
            with sqlite3.connect(ACCOUNT_DB_FILE) as db:
                try:
                    db.execute("UPDATE users SET wallet_address=? WHERE id=? AND (wallet_address IS NULL OR wallet_address=?)", (address.lower(), user["id"], address.lower()))
                except sqlite3.IntegrityError:
                    self._send_json(409, {"error": "Ce portefeuille est déjà associé à un autre compte."})
                    return
                saved = db.execute("SELECT wallet_address FROM users WHERE id=?", (user["id"],)).fetchone()
            if not saved or saved[0] != address.lower():
                self._send_json(409, {"error": "Un autre portefeuille est déjà associé à ce compte."})
                return
            self._send_json(200, {"wallet_address": address.lower()})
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
                    self.server.mempool = [
                        tx for tx in self.server.mempool
                        if signing_message(normalize_transaction(tx), tx["public_key"]) not in included_messages
                    ]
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

        if path != "/api/transactions":
            self._send_json(404, {"error": "Route inconnue."})
            return

        content_length = self.headers.get("Content-Length")
        try:
            size = int(content_length) if content_length is not None else -1
        except ValueError:
            size = -1
        if size < 0 or size > MAX_REQUEST_BYTES:
            self._send_json(413, {"error": "Taille de requête invalide ou trop importante."})
            return

        try:
            payload = json.loads(self.rfile.read(size))
        except (json.JSONDecodeError, UnicodeDecodeError):
            self._send_json(400, {"error": "Le corps doit contenir un objet JSON valide."})
            return
        if not isinstance(payload, dict):
            self._send_json(400, {"error": "Le corps doit être un objet JSON."})
            return

        sender = payload.get("sender")
        receiver = payload.get("receiver")
        currency = payload.get("currency", "EUR")
        operation = payload.get("operation", "transfer")
        amount_value = payload.get("amount")
        if not isinstance(sender, str) or not sender.strip() or len(sender.strip()) > 200:
            self._send_json(400, {"error": "L’expéditeur est obligatoire (200 caractères maximum)."})
            return
        if not isinstance(receiver, str) or not receiver.strip() or len(receiver.strip()) > 200:
            self._send_json(400, {"error": "Le destinataire est obligatoire (200 caractères maximum)."})
            return
        if not isinstance(currency, str) or not currency.strip() or len(currency.strip()) > 12:
            self._send_json(400, {"error": "La devise est obligatoire (12 caractères maximum)."})
            return
        if not isinstance(operation, str) or operation not in TRANSACTION_OPERATIONS:
            self._send_json(400, {"error": "Le type d'échange sélectionné n'est pas pris en charge."})
            return
        if isinstance(amount_value, bool):
            self._send_json(400, {"error": "Le montant doit être un nombre positif."})
            return
        try:
            amount = float(amount_value)
        except (TypeError, ValueError):
            self._send_json(400, {"error": "Le montant doit être un nombre positif."})
            return
        if not math.isfinite(amount) or amount <= 0:
            self._send_json(400, {"error": "Le montant doit être un nombre positif fini."})
            return

        transaction = {
            "operation": operation,
            "sender": sender.strip(),
            "receiver": receiver.strip(),
            "amount": amount,
            "currency": currency.strip().upper(),
        }
        with self.server.chain_lock:
            self.server.mempool.append(transaction)
            self._send_json(
                202,
                {
                    "transaction": transaction,
                    "pending_count": len(self.server.mempool),
                },
            )



def ensure_node_creation_record(server: BlockchainHTTPServer) -> bool:
    """Inscrit une création une seule fois dans la chaîne coordonnée par A."""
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

    synchronize_from_peers(candidate, server.peer_urls)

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
            with urlopen(f"{peer_url}/api/state", timeout=3) as response:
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
    port = int(os.environ.get("BLOCKCHAIN_PORT", "8080"))
    chain = load_blockchain()
    host = os.environ.get("BLOCKCHAIN_HOST", "127.0.0.1")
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
