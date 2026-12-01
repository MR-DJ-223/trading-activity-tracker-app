class CustomClientException(Exception):
    """Typed upstream failure. The message never contains credentials."""

    def __init__(self, status_code: int, message: str, source: str = ""):
        super().__init__(message)
        self.status_code = int(status_code or 0)
        self.message = message
        self.source = source

    def __str__(self) -> str:
        return "%s%s" % ("[%s] " % self.source if self.source else "", self.message)
