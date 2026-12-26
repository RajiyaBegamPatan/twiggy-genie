"""One error type for every rule we enforce.

The REST API turns it into a JSON error and the MCP server into a tool error,
so both explain a refusal in the same words.
"""


class TwiggyError(Exception):
    def __init__(self, code: str, message: str, status: int = 400):
        super().__init__(message)
        self.code = code
        self.message = message
        self.status = status
