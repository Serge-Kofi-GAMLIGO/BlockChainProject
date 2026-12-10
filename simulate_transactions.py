from __future__ import annotations

import argparse
import hashlib
import json
import math
import secrets
import time
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec, utils

from blockchain.transactions import normalize_transaction, signing_message, verify_transaction

FAUCET_AMOUNT = Decimal("100.00")
DEFAULT_BASE_URL = "http://127.0.0.1:8085"
REQUEST_TIMEOUT_SECONDS = 5.0


class SimulationError(RuntimeError):
    pass


class SubmissionUncertain(SimulationError):
    pass


@dataclass
class Wallet:
    private_key: ec.EllipticCurvePrivateKey
    public_key: str
    address: str

    @classmethod
    def generate(cls) -> Wallet:
        private_key = ec.generate_private_key(ec.SECP256R1())
        public_bytes = private_key.public_key().public_bytes(
            serialization.Encoding.X962,
            serialization.PublicFormat.UncompressedPoint,
        )
        return cls(
            private_key=private_key,
            public_key=public_bytes.hex(),
            address=hashlib.sha256(public_bytes).hexdigest(),
        )

    def sign(self, message: str) -> str:
        der_signature = self.private_key.sign(
            message.encode("utf-8"), ec.ECDSA(hashes.SHA256())
        )
        r, s = utils.decode_dss_signature(der_signature)
        return r.to_bytes(32, "big").hex() + s.to_bytes(32, "big").hex()


@dataclass(frozen=True)
class SubmissionResult:
    created: bool
    accepted: bool
    status: int | None
    reason: str = ""
    pending_count: int | None = None


@dataclass
class SimulationSummary:
    requested: int
    wallets_created: int = 0
    attempted: int = 0
    created: int = 0
    accepted: int = 0
    rejected: int = 0
    credits_accepted: int = 0
    credits_rejected: int = 0
    credits_uncertain: int = 0
    indeterminate: int = 0
    unattempted: int = 0
    funds_unattempted: int = 0
    pending_count: int | None = None
    pending_error: str = ""
    duration_seconds: float = 0.0


def validate_base_url(value: str) -> str:
    try:
        parsed = urlsplit(value)
        port = parsed.port
    except ValueError as error:
        raise argparse.ArgumentTypeError("URL du serveur invalide.") from error

    if (
        parsed.scheme != "http"
        or parsed.hostname != "127.0.0.1"
        or port is None
        or port == 8080
        or parsed.username is not None
        or parsed.password is not None
        or parsed.path not in ("", "/")
        or parsed.query
        or parsed.fragment
    ):
        raise argparse.ArgumentTypeError(
            "Utilisez un serveur HTTP local de simulation (127.0.0.1), "
            "avec un port explicite différent de 8080."
        )
    return f"http://127.0.0.1:{port}"


class SimulationClient:
    def __init__(
        self, base_url: str, timeout: float = REQUEST_TIMEOUT_SECONDS
    ) -> None:
        self.base_url = validate_base_url(base_url)
        self.timeout = timeout

    def _request_json(
        self, method: str, path: str, payload: dict[str, object] | None = None
    ) -> tuple[int, dict[str, object]]:
        body = (
            json.dumps(payload, ensure_ascii=False).encode("utf-8")
            if payload is not None
            else None
        )
        headers = {"Accept": "application/json"}
        if body is not None:
            headers["Content-Type"] = "application/json"
        request = Request(
            f"{self.base_url}{path}",
            data=body,
            headers=headers,
            method=method,
        )
        try:
            with urlopen(request, timeout=self.timeout) as response:
                status = response.status
                raw_body = response.read()
        except HTTPError as error:
            status = error.code
            raw_body = error.read()
        except (OSError, TimeoutError, URLError) as error:
            raise SimulationError(f"Serveur de simulation injoignable : {error}") from error

        try:
            response_payload = json.loads(raw_body.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as error:
            raise SimulationError(
                f"Réponse JSON invalide du serveur (HTTP {status})."
            ) from error
        if not isinstance(response_payload, dict):
            raise SimulationError(f"Réponse inattendue du serveur (HTTP {status}).")
        return status, response_payload

    def check_isolated_server(self) -> None:
        status, payload = self._request_json("GET", "/api/simulation/status")
        if status != 200 or payload.get("simulation") is not True:
            raise SimulationError(
                "Le serveur ne confirme pas le mode simulation isolé; "
                "aucune transaction n’a été envoyée."
            )

    def get_pending_count(self) -> int:
        status, payload = self._request_json("GET", "/api/state")
        pending_count = payload.get("pending_count")
        if status != 200 or type(pending_count) is not int or pending_count < 0:
            raise SimulationError(
                "Le serveur n’a pas fourni un nombre valide de transactions en attente."
            )
        return pending_count

    def submit(
        self, wallet: Wallet, transaction: dict[str, object]
    ) -> SubmissionResult:
        preparation_payload = {
            **transaction,
            "public_key": wallet.public_key,
        }
        status, prepared = self._request_json(
            "POST", "/api/transactions/prepare", preparation_payload
        )
        if status != 200:
            return SubmissionResult(
                created=False,
                accepted=False,
                status=status,
                reason=str(prepared.get("error", f"HTTP {status}")),
            )

        prepared_transaction = prepared.get("transaction")
        message = prepared.get("message")
        if not isinstance(prepared_transaction, dict) or not isinstance(message, str):
            raise SimulationError("Réponse de préparation incomplète.")
        if prepared.get("public_key") != wallet.public_key:
            raise SimulationError("La clé publique retournée par le serveur diffère.")
        normalized = normalize_transaction(transaction)
        if prepared_transaction != normalized:
            raise SimulationError("Le serveur a retourné une transaction non conforme.")
        if message != signing_message(prepared_transaction, wallet.public_key):
            raise SimulationError("Le message canonique retourné est inattendu.")

        signed_transaction = {
            **prepared_transaction,
            "public_key": wallet.public_key,
            "signature": wallet.sign(message),
        }
        if not verify_transaction(signed_transaction):
            raise SimulationError("La signature locale n’a pas passé la vérification.")

        try:
            status, result = self._request_json(
                "POST", "/api/transactions", signed_transaction
            )
        except SimulationError as error:
            raise SubmissionUncertain(
                "La soumission a été interrompue sans réponse; son acceptation "
                "est indéterminée et aucune nouvelle tentative automatique ne sera faite."
            ) from error

        accepted = status == 202
        pending_count = result.get("pending_count")
        return SubmissionResult(
            created=True,
            accepted=accepted,
            status=status,
            reason="" if accepted else str(result.get("error", f"HTTP {status}")),
            pending_count=pending_count if isinstance(pending_count, int) else None,
        )


def _positive_int(value: str) -> int:
    try:
        parsed = int(value)
    except ValueError as error:
        raise argparse.ArgumentTypeError("Entrez un entier positif.") from error
    if parsed < 1:
        raise argparse.ArgumentTypeError("La valeur doit être au moins 1.")
    return parsed


def _interval(value: str) -> float:
    try:
        parsed = float(value)
    except ValueError as error:
        raise argparse.ArgumentTypeError("Entrez un délai numérique.") from error
    if not math.isfinite(parsed) or parsed < 0:
        raise argparse.ArgumentTypeError("Le délai doit être fini et positif ou nul.")
    return parsed


def _amount(value: str) -> Decimal:
    try:
        parsed = Decimal(value)
    except InvalidOperation as error:
        raise argparse.ArgumentTypeError("Entrez un montant EUR valide.") from error
    if (
        not parsed.is_finite()
        or parsed <= 0
        or parsed > FAUCET_AMOUNT
        or parsed.as_tuple().exponent < -2
    ):
        raise argparse.ArgumentTypeError(
            "Le montant doit être positif, limité à deux décimales et "
            "ne pas dépasser les 100 EUR crédités par portefeuille."
        )
    return parsed.quantize(Decimal("0.01"))


def run_simulation(
    client: SimulationClient,
    count: int,
    interval: float,
    wallet_count: int,
    amount: Decimal,
    *,
    output=print,
    sleep=time.sleep,
) -> SimulationSummary:
    started_at = time.perf_counter()
    summary = SimulationSummary(requested=count)
    client.check_isolated_server()
    wallets = [Wallet.generate() for _ in range(wallet_count)]
    summary.wallets_created = len(wallets)
    output(f"{len(wallets)} portefeuilles de simulation créés en mémoire.")

    def finalize() -> SimulationSummary:
        try:
            summary.pending_count = client.get_pending_count()
            output(
                f"État final de la mempool : {summary.pending_count} "
                "transaction(s) en attente."
            )
        except SimulationError as error:
            summary.pending_error = str(error)
            output(f"État final de la mempool indisponible : {error}")
        summary.duration_seconds = time.perf_counter() - started_at
        return summary

    funded_wallets: list[Wallet] = []
    balances: dict[str, Decimal] = {}
    for wallet in wallets:
        faucet = {
            "operation": "faucet",
            "sender": wallet.address,
            "receiver": wallet.address,
            "amount": format(FAUCET_AMOUNT, ".2f"),
            "currency": "EUR",
        }
        try:
            result = client.submit(wallet, faucet)
        except SubmissionUncertain as error:
            summary.credits_uncertain += 1
            output(f"Crédit initial de {wallet.address} : indéterminé — {error}")
            break
        except SimulationError as error:
            summary.credits_rejected += 1
            output(f"Crédit initial de {wallet.address} : rejeté — {error}")
            break

        if result.accepted:
            summary.credits_accepted += 1
            funded_wallets.append(wallet)
            balances[wallet.address] = FAUCET_AMOUNT
            output(f"Crédit initial accepté : {wallet.address} +100.00 EUR")
        else:
            summary.credits_rejected += 1
            output(
                f"Crédit initial rejeté : {wallet.address} — "
                f"{result.reason or f'HTTP {result.status}'}"
            )

    if len(funded_wallets) < 2:
        summary.unattempted = count
        summary.funds_unattempted = count
        output(
            "Fonds insuffisants : au moins deux portefeuilles doivent recevoir "
            "le crédit faucet avant de générer des transferts."
        )
        return finalize()

    for number in range(1, count + 1):
        if number > 1 and interval:
            sleep(interval)

        eligible_senders = [
            wallet
            for wallet in funded_wallets
            if balances[wallet.address] >= amount
        ]
        if not eligible_senders:
            summary.unattempted = count - number + 1
            summary.funds_unattempted = summary.unattempted
            output(
                f"Fonds insuffisants pour {summary.unattempted} tentative(s) restante(s); "
                "aucun solde n’a été inventé."
            )
            break

        sender = secrets.choice(eligible_senders)
        receiver = secrets.choice(
            [wallet for wallet in funded_wallets if wallet.address != sender.address]
        )
        transaction = {
            "operation": "transfer",
            "sender": sender.address,
            "receiver": receiver.address,
            "amount": format(amount, ".2f"),
            "currency": "EUR",
        }
        summary.attempted += 1
        transaction_details = (
            f"{sender.address} -> {receiver.address} | {amount:.2f} EUR"
        )
        try:
            result = client.submit(sender, transaction)
        except SubmissionUncertain as error:
            summary.created += 1
            summary.indeterminate += 1
            output(
                f"[{number}/{count}] {transaction_details} | "
                f"état indéterminé — {error}"
            )
            summary.unattempted = count - number
            break
        except SimulationError as error:
            summary.rejected += 1
            output(
                f"[{number}/{count}] {transaction_details} | "
                f"rejetée avant soumission — {error}"
            )
            summary.unattempted = count - number
            break

        if result.created:
            summary.created += 1
        if result.accepted:
            summary.accepted += 1
            balances[sender.address] -= amount
            balances[receiver.address] += amount
            output(
                f"[{number}/{count}] {transaction_details} | acceptée"
                + (
                    f" ({result.pending_count} en attente)"
                    if result.pending_count is not None
                    else ""
                )
            )
        else:
            summary.rejected += 1
            output(
                f"[{number}/{count}] {transaction_details} | rejetée — "
                f"{result.reason or f'HTTP {result.status}'}"
            )

    return finalize()


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "Génère et soumet des transactions STRATE signées, uniquement à un "
            "serveur local confirmant son mode de simulation isolé."
        ),
        epilog=(
            "Aucun minage automatique. Minez manuellement depuis l’administration "
            "du serveur isolé si nécessaire."
        ),
    )
    parser.add_argument("--count", type=_positive_int, default=10, help="Nombre de transferts à tenter (défaut : 10).")
    parser.add_argument("--interval", type=_interval, default=1.0, help="Délai en secondes entre transferts (défaut : 1).")
    parser.add_argument("--wallets", type=_positive_int, default=5, help="Nombre de portefeuilles dédiés (minimum : 2).")
    parser.add_argument("--amount", type=_amount, default=Decimal("1.00"), help="Montant fixe de chaque transfert en EUR (défaut : 1.00).")
    parser.add_argument("--base-url", type=validate_base_url, default=DEFAULT_BASE_URL, help="URL locale du serveur isolé (défaut : http://127.0.0.1:8085).")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)
    if args.wallets < 2:
        parser.error("--wallets doit être au moins égal à 2.")

    client = SimulationClient(args.base_url)
    try:
        summary = run_simulation(
            client,
            args.count,
            args.interval,
            args.wallets,
            args.amount,
        )
    except SimulationError as error:
        print(f"Simulation interrompue : {error}")
        return 2

    print("\n--- Bilan ---")
    print(f"Demandées : {summary.requested}")
    print(
        f"Portefeuilles créés en mémoire : {summary.wallets_created} "
        "(clés non conservées)"
    )
    print(f"Tentées : {summary.attempted}")
    print(f"Créées et signées : {summary.created}")
    print(f"Acceptées : {summary.accepted}")
    print(f"Rejetées : {summary.rejected}")
    print(f"Résultats indéterminés : {summary.indeterminate}")
    print(f"Non tentées faute de financement : {summary.funds_unattempted}")
    print(
        f"Non tentées pour une autre raison : "
        f"{summary.unattempted - summary.funds_unattempted}"
    )
    print(
        f"Crédits initiaux acceptés : {summary.credits_accepted} "
        f"({summary.credits_accepted * FAUCET_AMOUNT:.2f} EUR)"
    )
    print(f"Crédits initiaux rejetés : {summary.credits_rejected}")
    print(f"Crédits initiaux indéterminés : {summary.credits_uncertain}")
    if summary.pending_count is None:
        print(f"Mempool finale : indisponible — {summary.pending_error}")
    else:
        print(f"Mempool finale : {summary.pending_count} transaction(s) en attente")
    print(f"Durée : {summary.duration_seconds:.2f} s")
    has_failures = any(
        (
            summary.rejected,
            summary.indeterminate,
            summary.credits_rejected,
            summary.credits_uncertain,
            summary.unattempted,
            bool(summary.pending_error),
        )
    )
    return 1 if has_failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
