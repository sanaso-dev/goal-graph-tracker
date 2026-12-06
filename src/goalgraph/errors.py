"""CLI が JSON で返すエラー。code の一覧は docs/contract.md の「CLI」節。"""

from typing import Any


class GGError(Exception):
    def __init__(self, code: str, message: str, **details: Any) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.details = details

    def to_json(self) -> dict[str, Any]:
        return {"error": self.code, "message": self.message, **self.details}
