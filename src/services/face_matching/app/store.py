"""The face database: consented people and their face embeddings, encrypted on this computer.

The key is made from a passphrase that is sent with each request and never written down. Without it
the file cannot be read, and there is no way to get it back.
"""
import base64
import hashlib
import json
import os
import threading
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List

from cryptography.fernet import Fernet, InvalidToken

SALT_BYTES = 16
SHORTEST_PASSPHRASE = 8


class WrongPassphrase(Exception):
    """The passphrase does not open the database, or is too short to make one."""


class UnknownPerson(Exception):
    """There is no profile with this ID."""


def _cipher(passphrase: str, salt: bytes) -> Fernet:
    key = hashlib.scrypt(passphrase.encode(), salt=salt, n=2**14, r=8, p=1, dklen=32)
    return Fernet(base64.urlsafe_b64encode(key))


class FaceStore:
    def __init__(self, folder: Path):
        self.folder = Path(folder)
        self.file = self.folder / "people.bin"
        self.log = self.folder / "audit.log"
        self._lock = threading.Lock()

    def people(self, passphrase: str) -> List[Dict[str, Any]]:
        """Every profile, with its embeddings. Raises WrongPassphrase."""
        if len(passphrase) < SHORTEST_PASSPHRASE:
            raise WrongPassphrase(f"The passphrase needs at least {SHORTEST_PASSPHRASE} characters.")
        if not self.file.exists():
            return []
        data = self.file.read_bytes()
        try:
            return json.loads(_cipher(passphrase, data[:SALT_BYTES]).decrypt(data[SALT_BYTES:]))
        except InvalidToken:
            self.record("wrong passphrase")
            raise WrongPassphrase("That is not the passphrase of the face database.") from None

    def add(self, passphrase: str, name: str, embeddings: List[List[float]]) -> Dict[str, Any]:
        """A new profile for a person who has consented."""
        with self._lock:
            people = self.people(passphrase)
            person = {"id": str(uuid.uuid4()), "name": name, "consented_at": datetime.now().isoformat("T", "seconds"),
                      "embeddings": embeddings}
            self._save(passphrase, people + [person])
        self.record("enrolled", profile=person["id"], images=len(embeddings))
        return person

    def remove(self, passphrase: str, profile_id: str) -> None:
        """Delete a profile and its embeddings."""
        with self._lock:
            people = self.people(passphrase)
            kept = [person for person in people if person["id"] != profile_id]
            if len(kept) == len(people):
                raise UnknownPerson("There is no such profile. Refresh the list.")
            self._save(passphrase, kept)
        self.record("deleted", profile=profile_id)

    def record(self, action: str, **details: Any) -> None:
        """Add a line to the audit log. Never give it a name: profile IDs only."""
        self.folder.mkdir(parents=True, exist_ok=True)
        line = {"at": datetime.now().isoformat("T", "seconds"), "action": action, **details}
        with open(self.log, "a", encoding="utf-8") as log:
            log.write(json.dumps(line) + "\n")

    def _save(self, passphrase: str, people: List[Dict[str, Any]]) -> None:
        self.folder.mkdir(parents=True, exist_ok=True)
        salt = os.urandom(SALT_BYTES)
        partial = self.file.with_suffix(".partial")
        with open(partial, "wb", opener=lambda path, flags: os.open(path, flags, 0o600)) as out:
            out.write(salt + _cipher(passphrase, salt).encrypt(json.dumps(people).encode()))
        os.replace(partial, self.file)
