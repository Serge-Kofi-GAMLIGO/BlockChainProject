"""Transaction signing and account-ledger validation."""

from __future__ import annotations

import hashlib
import json
import re
from decimal import Decimal, InvalidOperation
from typing import Any, Iterable

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec, utils

from .blockchain import TRANSACTION_OPERATIONS

ADDRESS_PATTERN = re.compile(r"[0-9a-f]{64}\Z")
PUBLIC_KEY_PATTERN = re.compile(r"04[0-9a-f]{128}\Z")
SIGNATURE_PATTERN = re.compile(r"[0-9a-f]{128}\Z")


def normalize_transaction(payload: dict[str, Any]) -> dict[str, Any]:
    """Validate fields shared by signing, mempool admission and block checks."""
    operation = payload.get("operation", "transfer")
    sender = payload.get("sender")
    receiver = payload.get("receiver")
    currency = payload.get("currency", "EUR")
    if operation not in TRANSACTION_OPERATIONS and operation != "faucet":
        raise ValueError("Type d'opération non pris en charge.")
    if not isinstance(sender, str) or not sender.strip() or len(sender.strip()) > 200:
        raise ValueError("L'expéditeur est obligatoire (200 caractères maximum).")
    if not isinstance(receiver, str) or not receiver.strip() or len(receiver.strip()) > 200:
        raise ValueError("Le destinataire est obligatoire (200 caractères maximum).")
    if not ADDRESS_PATTERN.fullmatch(receiver.strip()):
        raise ValueError("Le destinataire doit être une adresse de portefeuille valide.")
    if not isinstance(currency, str) or not re.fullmatch(r"[A-Za-z]{3}", currency.strip()):
        raise ValueError("La devise doit être un code de trois lettres.")
    if isinstance(payload.get("amount"), bool):
        raise ValueError("Le montant doit être strictement positif.")
    try:
        amount = Decimal(str(payload.get("amount")))
    except (InvalidOperation, TypeError, ValueError) as error:
        raise ValueError("Le montant doit être un nombre valide.") from error
    if (not amount.is_finite() or amount <= 0 or amount > Decimal("1000000000000")
            or amount.as_tuple().exponent < -2):
        raise ValueError("Le montant doit être positif et limité à deux décimales.")
    try:
        rounded_amount = amount.quantize(Decimal("0.01"))
    except InvalidOperation as error:
        raise ValueError("Le montant dépasse la précision prise en charge.") from error
    return {
        "operation": operation,
        "sender": sender.strip(),
        "receiver": receiver.strip(),
        "amount": format(rounded_amount, ".2f"),
        "currency": currency.strip().upper(),
    }


def signing_message(transaction: dict[str, Any], public_key: str) -> str:
    return json.dumps(
        {**transaction, "public_key": public_key},
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    )


def wallet_ownership_message(user_id: int, address: str) -> str:
    return f"STRATE wallet ownership v1\nuser_id={user_id}\naddress={address}"


def _verify_ecdsa_message(public_key: str, signature: str, message: bytes) -> bool:
    if not PUBLIC_KEY_PATTERN.fullmatch(public_key) or not SIGNATURE_PATTERN.fullmatch(signature):
        return False
    try:
        raw_signature = bytes.fromhex(signature)
        der_signature = utils.encode_dss_signature(
            int.from_bytes(raw_signature[:32], "big"),
            int.from_bytes(raw_signature[32:], "big"),
        )
        key = ec.EllipticCurvePublicKey.from_encoded_point(
            ec.SECP256R1(), bytes.fromhex(public_key)
        )
        key.verify(der_signature, message, ec.ECDSA(hashes.SHA256()))
    except (ValueError, InvalidSignature, TypeError):
        return False
    return True


def verify_wallet_ownership(
    user_id: int, address: str, public_key: str, signature: str
) -> bool:
    if not ADDRESS_PATTERN.fullmatch(address):
        return False
    try:
        derived_address = hashlib.sha256(bytes.fromhex(public_key)).hexdigest()
    except (ValueError, TypeError):
        return False
    if not hmac_compare(derived_address, address):
        return False
    return _verify_ecdsa_message(
        public_key,
        signature,
        wallet_ownership_message(user_id, address).encode("utf-8"),
    )


def verify_transaction(transaction: dict[str, Any]) -> bool:
    public_key = transaction.get("public_key")
    signature = transaction.get("signature")
    if not isinstance(public_key, str) or not PUBLIC_KEY_PATTERN.fullmatch(public_key):
        return False
    if not isinstance(signature, str) or not SIGNATURE_PATTERN.fullmatch(signature):
        return False
    try:
        address = hashlib.sha256(bytes.fromhex(public_key)).hexdigest()
        if not hmac_compare(address, transaction.get("sender")):
            return False
        fields = normalize_transaction(transaction)
        message = signing_message(fields, public_key).encode("utf-8")
    except (ValueError, InvalidSignature, TypeError):
        return False
    return _verify_ecdsa_message(public_key, signature, message)


def hmac_compare(left: str, right: object) -> bool:
    import hmac

    return isinstance(right, str) and hmac.compare_digest(left, right)


def transactions_in_block(data: dict[str, Any]) -> list[dict[str, Any]]:
    if not isinstance(data, dict):
        raise ValueError("Les données du bloc doivent être un objet.")
    if data.get("type") == "transaction_batch":
        values = data.get("transactions")
        if not isinstance(values, list) or any(not isinstance(item, dict) for item in values):
            raise ValueError("Le lot de transactions est invalide.")
        return values
    if data.get("type") == "transaction":
        return [data]
    return []


def replay_balances(blocks: Iterable[Any]) -> dict[tuple[str, str], Decimal]:
    """Validate every signed transfer in ledger order and return account balances."""
    balances: dict[tuple[str, str], Decimal] = {}
    for block in blocks:
        try:
            transactions = transactions_in_block(block.data)
        except ValueError as error:
            raise ValueError(f"Bloc {block.index}: {error}") from error
        for transaction in transactions:
            # Unsigned demo-history remains readable, but never funds an account.
            if "public_key" not in transaction or "signature" not in transaction:
                continue
            try:
                normalized = normalize_transaction(transaction)
            except ValueError as error:
                raise ValueError(f"Bloc {block.index}: {error}") from error
            if not verify_transaction(transaction):
                raise ValueError(f"Bloc {block.index}: signature invalide.")
            tx_marker = ("__transaction__", transaction["signature"])
            if tx_marker in balances:
                raise ValueError(f"Bloc {block.index}: transaction déjà exécutée.")
            balances[tx_marker] = Decimal(1)
            currency = normalized["currency"]
            sender_key = (currency, normalized["sender"])
            receiver_key = (currency, normalized["receiver"])
            amount = Decimal(normalized["amount"])
            if normalized["operation"] == "faucet":
                marker = ("__faucet__", normalized["sender"])
                if (normalized["sender"] != normalized["receiver"] or currency != "EUR"
                        or amount != Decimal("100.00") or marker in balances):
                    raise ValueError(f"Bloc {block.index}: attribution de démonstration invalide ou déjà utilisée.")
                balances[marker] = Decimal(1)
                balances[receiver_key] = balances.get(receiver_key, Decimal(0)) + amount
                continue
            if balances.get(sender_key, Decimal(0)) < amount:
                raise ValueError(f"Bloc {block.index}: solde insuffisant pour {currency}.")
            balances[sender_key] -= amount
            balances[receiver_key] = balances.get(receiver_key, Decimal(0)) + amount
    return balances


def apply_transaction(
    balances: dict[tuple[str, str], Decimal], transaction: dict[str, Any]
) -> None:
    normalized = normalize_transaction(transaction)
    if not verify_transaction(transaction):
        raise ValueError("La signature du portefeuille est invalide.")
    tx_marker = ("__transaction__", transaction["signature"])
    if tx_marker in balances:
        raise ValueError("Cette transaction a déjà été exécutée ou mise en attente.")
    sender_key = (normalized["currency"], normalized["sender"])
    receiver_key = (normalized["currency"], normalized["receiver"])
    amount = Decimal(normalized["amount"])
    if normalized["operation"] == "faucet":
        marker = ("__faucet__", normalized["sender"])
        if (normalized["sender"] != normalized["receiver"] or normalized["currency"] != "EUR"
                or amount != Decimal("100.00") or marker in balances):
            raise ValueError("Une attribution de démonstration unique de 100 EUR par portefeuille est autorisée.")
        balances[tx_marker] = Decimal(1)
        balances[marker] = Decimal(1)
        balances[receiver_key] = balances.get(receiver_key, Decimal(0)) + amount
        return
    if balances.get(sender_key, Decimal(0)) < amount:
        raise ValueError(f"Solde insuffisant en {normalized['currency']}.")
    balances[tx_marker] = Decimal(1)
    balances[sender_key] -= amount
    balances[receiver_key] = balances.get(receiver_key, Decimal(0)) + amount
